// Render the library's matrix at integer module boundaries, then let the
// browser downsample it. The white card supplies the four-module quiet zone.
export async function cabinetQr(url) {
  const { default: QRCode } = await import('qrcode')
  const { modules } = QRCode.create(url, { errorCorrectionLevel: 'Q' })
  const { size } = modules
  const canvas = document.createElement('canvas')
  const unit = 24
  canvas.width = canvas.height = size * unit
  const ctx = canvas.getContext('2d')
  ctx.scale(unit, unit)
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, size, size)
  ctx.fillStyle = '#000'
  const square = (x, y, width, radius) => {
    ctx.beginPath()
    if (ctx.roundRect) ctx.roundRect(x, y, width, width, radius)
    else ctx.rect(x, y, width, width)
    ctx.fill()
  }

  // Round exposed corners only. Neighbouring dark cells share a full edge.
  const dark = (x, y) => x >= 0 && y >= 0 && x < size && y < size && modules.get(y, x)
  const corner = size - 7
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (!dark(x, y) || (x < 7 && (y < 7 || y >= corner)) || (x >= corner && y < 7)) continue
      const top = dark(x, y - 1), right = dark(x + 1, y)
      const bottom = dark(x, y + 1), left = dark(x - 1, y)
      square(x, y, 1, [
        top || left ? 0 : .28, top || right ? 0 : .28,
        bottom || right ? 0 : .28, bottom || left ? 0 : .28,
      ])
    }
  }

  for (const [x, y] of [[0, 0], [corner, 0], [0, corner]]) {
    // Keep the outside corners easy to locate at small scan sizes.
    square(x, y, 7, .36)
    ctx.fillStyle = '#fff'
    square(x + 1, y + 1, 5, .65)
    ctx.fillStyle = '#000'
    square(x + 2, y + 2, 3, .48)
  }
  // Cut out the logo on the grid so no partial module peeks out at fractional DPR.
  ctx.fillStyle = '#fff'
  square((size - 7) / 2, (size - 7) / 2, 7, 1.35)
  return canvas.toDataURL()
}
