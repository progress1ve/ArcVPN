// Serve the production entry at the same two paths as Flask. All API traffic
// in the browser tests is handled by local fixtures, never forwarded.
import { createServer } from 'node:http'
import { createReadStream, statSync } from 'node:fs'
import { dirname, extname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(
  dirname(fileURLToPath(import.meta.url)),
  process.env.ARC_CABINET_TEST_ROOT || '../../webapp_dist',
)
const types = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.jpg': 'image/jpeg',
  '.woff2': 'font/woff2',
  '.webmanifest': 'application/manifest+json',
}

createServer((req, res) => {
  const { pathname } = new URL(req.url, 'http://localhost')
  const file = ['/', '/app', '/app/'].includes(pathname) ? 'index.html' : pathname.replace(/^\/app\//, '')
  const path = resolve(root, file)
  if (
    req.method !== 'GET' ||
    !path.startsWith(root + sep) ||
    !statSync(path, { throwIfNoEntry: false })?.isFile()
  ) {
    res.writeHead(404).end()
    return
  }
  res.setHeader('content-type', types[extname(path)] || 'application/octet-stream')
  createReadStream(path).pipe(res)
}).listen(4189, '127.0.0.1')
