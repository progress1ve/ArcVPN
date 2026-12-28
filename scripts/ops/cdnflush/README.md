# CDN streaming relay

Use `go test ./...` and `go vet ./...`. Cross-compile for linux/amd64 with CGO disabled. The systemd unit binds 127.0.0.1:19368. No public listener. Limit 256 simultaneous GETs. Unavailable or at capacity before response headers, nginx tries the same original 32768 inbound directly. Never replay a partial response. All non-GET traffic uses the original destination. Keep the legacy locations intact.

The NL site maps only /api-lt-flush-32768/ to /api-lt-32768/ and proxies to the loopback upstream. Preserve the existing Host, no-store, body settings and streaming headers. The other routes in the binary are for isolated probes only. If merging a newer site, compare to the saved pre-change site on NL before editing. Check nginx -t and reload gracefully.

Two empty marker files under the control plane .secrets directory control the renderer. cdn-flush.enabled adds the manual route and a measured member if the original route was already available. cdn-flush.preferred additionally places that member first, using a loopback to reach the original group if unavailable. Neither marker changes the NL-first preference. The 12 s observer change is independent of both markers.

Rollback in reverse order. Disable preferred, then enabled. Check a fresh subscription. Leave the NL location available to old client configs during drain. To bypass only the relay, stop the service and keep the path rewrite and original upstream backup. For a permanent removal compare current site to deployment hash before restoring, then validate, reload, and disable the service. Revert the observer separately in monitoring/cdn_priority.py and restart only the subscription service if necessary.

For eligible event streams with explicit gzip acceptance the relay flushes uncompressed gzip on data and sends 80 bytes of empty blocks after 60 ms and another 80 after 200 more ms of silence. No recurring timer traffic. This adds framing overhead. Verify end-to-end decoding on the target client because intermediaries may rewrite Accept-Encoding.

Moscow Xray 26.9.9, same test set in parallel. Stock 32768 completed 14/21 GET, 2/2 POST and 5/5 MTProto handshakes. Each experimental path completed 21/21, 2/2 and 5/5. Seven stock GET timed out despite HTTP 200 and partial bodies. Completion checks compare byte counts, not content hashes. Local unit tests compare decoded bytes. Handshakes alone do not measure Telegram app recovery.
