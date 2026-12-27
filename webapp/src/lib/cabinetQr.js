// The white .code wrapper supplies the four-module quiet zone around the matrix.
export async function cabinetQr(url) {
  const { default: QRCode } = await import('qrcode')
  const { modules } = QRCode.create(url, { errorCorrectionLevel: 'Q' })
  const { size } = modules
  const canvas = document.createElement('canvas')
  const unit = 24
  canvas.width = canvas.height = size * unit
  const ctx = canvas.getContext('2d')
  ctx.scale(unit, unit)
  const ink = '#10131b'
  const square = (x, y, width, radius, color) => {
    ctx.fillStyle = color
    ctx.beginPath()
    if (ctx.roundRect) ctx.roundRect(x, y, width, width, radius)
    else ctx.rect(x, y, width, width)
    ctx.fill()
  }

  // Exclude the three finders and the logo *before* rounding neighbouring
  // modules. This keeps whole cells and smooth edges around the centre mark.
  const corner = size - 7
  const middle = (size - 1) / 2
  const dark = (x, y) => {
    if (x < 0 || y < 0 || x >= size || y >= size) return false
    if ((x < 7 && (y < 7 || y >= corner)) || (x >= corner && y < 7)) return false
    if (Math.abs(x - middle) <= 3 && Math.abs(y - middle) <= 3) return false
    return modules.get(y, x)
  }
  ctx.fillStyle = 'white'
  ctx.fillRect(0, 0, size, size)
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (!dark(x, y)) continue
      const top = dark(x, y - 1), right = dark(x + 1, y)
      const bottom = dark(x, y + 1), left = dark(x - 1, y)
      square(x, y, 1, [
        top || left ? 0 : .46, top || right ? 0 : .46,
        bottom || right ? 0 : .46, bottom || left ? 0 : .46,
      ], ink)
    }
  }

  // Soften the inside of a turn only when three cells touch. Do not join
  // disconnected diagonals or reduce the finders' one-module white border.
  for (let y = 1; y < size; y++) {
    for (let x = 1; x < size; x++) {
      const turns = [dark(x - 1, y - 1), dark(x, y - 1), dark(x, y), dark(x - 1, y)]
      if (turns.filter(Boolean).length !== 3) continue
      const i = turns.findIndex(value => !value)
      const dx = i === 0 || i === 3 ? -.24 : .24
      const dy = i < 2 ? -.24 : .24
      ctx.fillStyle = ink
      ctx.beginPath()
      ctx.moveTo(x, y)
      ctx.lineTo(x + dx, y)
      ctx.quadraticCurveTo(x, y, x, y + dy)
      ctx.fill()
    }
  }
  // Keep the outside corners nearly square so readers can locate the grid
  // even when a screenshot has been downsampled.
  for (const [x, y] of [[0, 0], [corner, 0], [0, corner]]) {
    square(x, y, 7, .3, ink)
    square(x + 1, y + 1, 5, .57, 'white')
    square(x + 2, y + 2, 3, .82, ink)
  }
  return canvas.toDataURL()
}
