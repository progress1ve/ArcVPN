package main

import (
	"bytes"
	"compress/gzip"
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type sink struct {
	bytes.Buffer
	tick chan bool
}

func (s *sink) Write(p []byte) (int, error) {
	if bytes.Equal(p, emptyBlocks) {
		s.tick <- true
	}
	return s.Buffer.Write(p)
}
func TestStream(t *testing.T) {
	r, w := io.Pipe()
	out := &sink{tick: make(chan bool, 8)}
	done := make(chan error, 1)
	go func() { done <- encode(out, r, 5*time.Millisecond, 5*time.Millisecond) }()
	data := bytes.Repeat([]byte("binary\x00\xff"), 12000)
	if _, err := w.Write(data[:123]); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		select {
		case <-out.tick:
		case <-time.After(time.Second):
			t.Fatal("missing idle flush")
		}
	}
	select {
	case <-out.tick:
		t.Fatal("unbounded idle traffic")
	case <-time.After(35 * time.Millisecond):
	}
	if _, err := w.Write(data[123:]); err != nil {
		t.Fatal(err)
	}
	w.Close()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	gz, err := gzip.NewReader(bytes.NewReader(out.Bytes()))
	if err != nil {
		t.Fatal(err)
	}
	actual, err := io.ReadAll(gz)
	if err != nil || !bytes.Equal(actual, data) {
		t.Fatal("stream changed", err)
	}
}

type transport func(*http.Request) (*http.Response, error)

func (f transport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestFixedUpstream(t *testing.T) {
	for _, enc := range []string{"gzip", "br, gzip", "gzip;q=0", "identity", ""} {
		rt := transport(func(r *http.Request) (*http.Response, error) {
			if r.URL.Host != "127.0.0.1:10013" || r.Host != "cdn-de.arccnet.space" || r.URL.RawQuery != "a=1" {
				t.Fatal("wrong upstream")
			}
			return &http.Response{Request: r, StatusCode: 200, ContentLength: -1, Header: http.Header{"Content-Type": {"text/event-stream"}}, Body: io.NopCloser(bytes.NewBufferString("hello"))}, nil
		})
		req := httptest.NewRequest("GET", "/api-lt-test-24000/test?a=1", nil)
		req.Header.Set("Accept-Encoding", enc)
		rec := httptest.NewRecorder()
		relay(rt, 1).ServeHTTP(rec, req)
		var body io.Reader = rec.Body
		gzipOn := rec.Header().Get("Content-Encoding") == "gzip"
		if gzipOn != (enc == "gzip" || enc == "br, gzip") {
			t.Fatal(enc)
		}
		if gzipOn {
			g, err := gzip.NewReader(body)
			if err != nil {
				t.Fatal(err)
			}
			body = g
		}
		got, err := io.ReadAll(body)
		if err != nil || string(got) != "hello" {
			t.Fatal(err)
		}
	}
}
func TestReject(t *testing.T) {
	for _, p := range []string{"/", "/api-lt-32768-other/", "http://example.org/api-lt-32768/a"} {
		w := httptest.NewRecorder()
		relay(nil, 1).ServeHTTP(w, httptest.NewRequest("GET", p, nil))
		if w.Code != 404 {
			t.Fatal(w.Code)
		}
	}
	w := httptest.NewRecorder()
	relay(nil, 0).ServeHTTP(w, httptest.NewRequest("GET", "/api-lt-32768/a", nil))
	if w.Code != 503 {
		t.Fatal(w.Code)
	}
}

func TestCancelIdle(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	req := httptest.NewRequest("GET", "/", nil).WithContext(ctx)
	req.Header.Set("Accept-Encoding", "gzip")
	r, w := io.Pipe()
	defer w.Close()
	res := &http.Response{Request: req, StatusCode: 200, ContentLength: -1, Header: http.Header{"Content-Type": {"text/event-stream"}}, Body: r}
	if err := transform(res); err != nil {
		t.Fatal(err)
	}
	cancel()
	done := make(chan struct{})
	go func() { io.Copy(io.Discard, res.Body); close(done) }()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("reader stuck")
	}
	if _, err := w.Write([]byte("x")); err == nil {
		t.Fatal("upstream still open")
	}
}
