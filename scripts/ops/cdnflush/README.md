# CDN stream experiment

Lab only. Run `go test ./...` and `go vet ./...` here. The binary prints its ephemeral loopback port. Only direct test GET requests under the three listed prefixes to it. Keep uploads, other paths and production clients on the existing upstream. No public listener. At 256 concurrent requests the relay returns 503. Do not retry a partially delivered stream.

For eligible event streams with explicit gzip acceptance the relay flushes uncompressed gzip on data and sends 80 bytes of empty blocks after 60 ms and another 80 after 200 more ms of silence. No recurring timer traffic. This adds framing overhead. Verify end-to-end decoding on the target client because intermediaries may rewrite Accept-Encoding.

Moscow Xray 26.9.9, same test set in parallel. Stock 32768 completed 14/21 GET, 2/2 POST and 5/5 MTProto handshakes. Each experimental path completed 21/21, 2/2 and 5/5. Seven stock GET timed out despite HTTP 200 and partial bodies. Completion checks compare byte counts, not content hashes. Local unit tests compare decoded bytes. Handshakes alone do not measure Telegram app recovery.

Rollback by removing the isolated test location, validating and reloading nginx, draining and stopping the relay. No changes to production routing or failure detection.
