// Loopback-only test relay. No public listener and no dynamic upstreams.
package main

import (
	"compress/gzip"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

var routes = map[string]string{
	"/api-lt-32768/":      "127.0.0.1:10015",
	"/api-lt-test-24000/": "127.0.0.1:10013",
	"/api-lt-test-4096/":  "127.0.0.1:10012",
}

func acceptsGzip(h http.Header) bool {
	for _, line := range h.Values("Accept-Encoding") {
		for _, v := range strings.Split(line, ",") {
			if strings.EqualFold(strings.TrimSpace(v), "gzip") {
				return true
			}
		}
	}
	return false
}

// Only the stream writer touches gzip. An unbuffered channel bounds read-ahead.
type piece struct {
	data []byte
	err  error
}

func encode(dst io.Writer, src io.ReadCloser, first, second time.Duration) error {
	done := make(chan struct{})
	defer src.Close()
	defer close(done)
	input := make(chan piece)
	go func() {
		var buf [2][32768]byte
		for i := 0; ; i = 1 - i {
			n, err := src.Read(buf[i][:])
			select {
			case input <- piece{buf[i][:n], err}:
			case <-done:
				return
			}
			if err != nil {
				return
			}
		}
	}()
	zw, err := gzip.NewWriterLevel(dst, gzip.NoCompression)
	if err != nil {
		return err
	}
	timer := time.NewTimer(first)
	defer timer.Stop()
	timer.Stop()
	left := 0
	for {
		select {
		case p := <-input:
			if len(p.data) > 0 {
				if _, err = zw.Write(p.data); err != nil {
					return err
				}
				if err = zw.Flush(); err != nil {
					return err
				}
				left = 2
				timer.Reset(first)
			}
			if p.err == io.EOF {
				return zw.Close()
			}
			if p.err != nil {
				return p.err
			}
		case <-timer.C:
			// A flush at byte alignment writes an empty 5-byte stored block.
			// Batch 16 blocks so the proxy receives one small write.
			if left == 0 {
				continue
			}
			if _, err = dst.Write(emptyBlocks); err != nil {
				return err
			}
			left--
			if left > 0 {
				timer.Reset(second)
			}
		}
	}
}

var emptyBlocks = []byte(strings.Repeat("\x00\x00\x00\xff\xff", 16))

func transform(res *http.Response) error {
	h := res.Header
	if res.StatusCode != 200 || res.ContentLength >= 0 || h.Get("Content-Encoding") != "" ||
		!strings.EqualFold(strings.TrimSpace(strings.SplitN(h.Get("Content-Type"), ";", 2)[0]), "text/event-stream") ||
		!acceptsGzip(res.Request.Header) {
		return nil
	}
	source := res.Body
	reader, writer := io.Pipe()
	res.Body = reader
	h.Set("Content-Encoding", "gzip")
	h.Add("Vary", "Accept-Encoding")
	stop := context.AfterFunc(res.Request.Context(), func() { reader.Close(); source.Close() })
	go func() {
		defer stop()
		writer.CloseWithError(encode(writer, source, 60*time.Millisecond, 200*time.Millisecond))
	}()
	return nil
}

func relay(rt http.RoundTripper, limit int) http.Handler {
	slots := make(chan struct{}, limit)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upstream := ""
		for path, addr := range routes {
			if strings.HasPrefix(r.URL.Path, path) {
				upstream = addr
				break
			}
		}
		if upstream == "" || r.Method != "GET" || r.ContentLength != 0 || r.URL.IsAbs() || r.Header.Get("Upgrade") != "" {
			http.NotFound(w, r)
			return
		}
		select {
		case slots <- struct{}{}:
			defer func() { <-slots }()
		default:
			w.WriteHeader(503)
			return
		}
		proxy := httputil.ReverseProxy{Transport: rt, FlushInterval: -1,
			ErrorLog: log.New(io.Discard, "", 0),
			Rewrite: func(req *httputil.ProxyRequest) {
				o := req.Out
				o.URL.Scheme = "http"
				o.URL.Host = upstream
				o.Host = "cdn-de.arccnet.space"

			}, ModifyResponse: transform}
		proxy.ServeHTTP(w, r)
	})
}

func main() {
	port := flag.Int("port", 0, "loopback TCP port, zero selects an ephemeral port")
	flag.Parse()
	l, err := net.Listen("tcp4", fmt.Sprintf("127.0.0.1:%d", *port))
	if err != nil {
		os.Exit(1)
	}
	fmt.Println(l.Addr().(*net.TCPAddr).Port)
	tr := &http.Transport{DisableCompression: true, MaxIdleConnsPerHost: 16, IdleConnTimeout: 30 * time.Second,
		DialContext: (&net.Dialer{Timeout: 2 * time.Second}).DialContext, ResponseHeaderTimeout: 15 * time.Second}
	srv := &http.Server{Handler: relay(tr, 256), MaxHeaderBytes: 262144, ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout: 30 * time.Second, ErrorLog: log.New(io.Discard, "", 0)}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() { <-ctx.Done(); srv.Close() }()
	if err = srv.Serve(l); err != nil && !errors.Is(err, http.ErrServerClosed) {
		os.Exit(1)
	}
}
