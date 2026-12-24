// Model coordinates match the 411 × 851 face. +Z points towards the viewer.
// The glass is a DOM plane so the browser can sample the original screen directly.
const halfWidth = 205.5
const halfHeight = 425.5
const depth = 46
const camera = 851 * 8.8
const rad = Math.PI / 180

// Rounded rectangular rails, cut from the same superellipse as the glass.
function outline(inset) {
  const rim = []
  for (let i = 0; i < 4; i++) {
    const cx = (i === 0 || i === 3 ? 1 : -1) * (halfWidth - 68)
    const cy = (i < 2 ? 1 : -1) * (halfHeight - 68)
    const arc = v => Math.sign(v) * Math.pow(Math.abs(v), 2 / 2.32) * (68 - inset)
    for (let j = 0; j <= 16; j++) {
      const t = (i + j / 16) * Math.PI / 2
      rim.push([cx + arc(Math.cos(t)), cy + arc(Math.sin(t))])
    }
  }
  return rim
}
const rim = outline(0)
const bevel = outline(2.4)

export function pose(progress, compact) {
  const turn = 1 - progress * progress * (3 - 2 * progress)
  const scale = 1 + (compact ? .13 : .25) * (1 - progress)
  const x = turn * 12
  const y = turn * (compact ? 29 : 30)
  const z = -turn * (compact ? 7 : 8)
  const offset = (compact ? .03 : .053) * turn
  return {
    x, y, z, offset, scale,
    transform: `translate(-50%, -25%) translateX(${offset * 50}%) rotateZ(${z}deg) rotateX(${x}deg) rotateY(${y}deg) scale(${scale / 2})`,
  }
}

function projection({ x, y, z, offset, scale }) {
  const [sx, sy, sz] = [x, y, z].map(v => Math.sin(v * rad))
  const [cx, cy, cz] = [x, y, z].map(v => Math.cos(v * rad))
  // Match CSS rotation order and the perspective origin at the centre of the pin.
  return (u, v, w) => {
    const a = u * cy + w * sy
    const b = w * cy - u * sy
    const c = v * cx - b * sx
    const k = camera / (camera - (v * sx + b * cx) * scale)
    return [(scale * (a * cz - c * sz) + offset * 411) * k, scale * (a * sz + c * cz) * k]
  }
}

export function paintRail(canvas, pose, progress, resolution) {
  if (canvas.width !== resolution * 20) {
    canvas.width = resolution * 20
    canvas.height = Math.round(canvas.width * 1240 / 760)
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const unit = canvas.width / 760
  ctx.setTransform(unit, 0, 0, unit, canvas.width / 2, canvas.height / 2)
  ctx.clearRect(-380, -620, 760, 1240)
  if (progress === 1) return
  const project = projection(pose)
  const gradient = (a, b, colors) => {
    const light = ctx.createLinearGradient(...a, ...b)
    for (const [stop, color] of colors) light.addColorStop(stop, color)
    return light
  }
  const face = (points, color, stroke) => {
    ctx.beginPath()
    for (const [x, y] of points) ctx.lineTo(x, y)
    ctx.closePath()
    ctx.fillStyle = color
    ctx.fill()
    if (stroke) {
      ctx.strokeStyle = stroke
      ctx.lineWidth = .85
      ctx.stroke()
    }
  }
  const top = project(-halfWidth, -halfHeight, -depth / 2)
  const bottom = project(-halfWidth, halfHeight, -depth / 2)
  const metal = gradient(top, bottom, [
    [0, '#1c2332'], [.022, '#556784'], [.05, '#8a9ebc'], [.087, '#364761'],
    [.25, '#627696'], [.48, '#25334a'], [.72, '#11192b'], [.87, '#33435e'],
    [.94, '#7285a5'], [.98, '#bbc9da'], [1, '#344259'],
  ])
  const contour = (ring, z) => ring.map(([x, y]) => project(x, y, z))
  const rear = contour(bevel, -depth)
  const rail = contour(rim, 2.5 - depth)
  const front = contour(rim, -2)
  face(rear, '#1b2433', '#8494ae')
  face(rail, metal, '#b7c8e3')
  // Only the left, top and rounded corners can face the camera in this motion.
  // Continuous strips avoid cracks between facets at fractional pixel ratios.
  const strip = [...rail.slice(17), ...front.slice(17).reverse()]
  face(strip, metal)
  face(front, metal, '#8294b1')
  const side = (y, z) => project(-halfWidth, y, z)
  for (const y of [-341, 335]) {
    face([side(y,-44),side(y,-2),side(y+6,-2),side(y+6,-44)], '#131d30')
  }

  // A softbox passes across the machined edge as the phone turns.
  const shine = .095 + progress * .81
  const light = gradient(top, bottom, [
    [0, '#c6e4ff00'], [shine - .09, '#c6e4ff00'], [shine - .024, '#abcdff63'],
    [shine, '#f8fcffdc'], [shine + .018, '#d5ebff7a'], [shine + .09, '#d6e8ff00'],
  ])
  face(strip, light)
  // Trace the lip using the same projected contour. Only the metal reflects.
  const gleam = gradient(project(-halfWidth, -halfHeight, 0), project(halfWidth, halfHeight, 0), [
    [shine - .09, '#a2cbff00'], [shine - .022, '#aad1ff80'], [shine, '#fff'],
    [shine + .032, '#c6e5ff66'], [shine + .09, '#c6e5ff00'],
  ])
  ctx.beginPath()
  for (const [x, y] of contour(rim, 0)) ctx.lineTo(x, y)
  ctx.closePath()
  ctx.strokeStyle = gleam
  ctx.lineWidth = 3 * Math.sin(progress * Math.PI) + .1
  ctx.stroke()
  if (pose.y < 2) return
  ctx.save()
  ctx.globalAlpha = Math.min(1, (pose.y - 2) / 5)
  // Extruded capsule switches on the left rail.
  for (const [middle, length] of [[-262,36],[-180,62],[-100,62]]) {
    const cap = (x, r) => {
      const points = []
      for (let j = 0; j <= 1; j++) {
        for (let i = 0; i <= 8; i++) {
          const t = Math.PI * (j + i / 8)
          points.push(project(x, middle + (1 - j * 2) * (length / 2 - r) + r * Math.sin(t), -23 + r * Math.cos(t)))
        }
      }
      return points
    }
    const finish = gradient(side(middle,-32),side(middle,-14),[
      [0,'#1c2432'],[.16,'#8190ab'],[.35,'#52627c'],[.8,'#243249'],[1,'#bccfea'],
    ])
    face(cap(-205.5, 10), '#030610', '#98aac5')
    face(cap(-208, 8.5), '#172135')
    face(cap(-209, 8), finish, '#9caecc')
  }
  ctx.restore()
}
