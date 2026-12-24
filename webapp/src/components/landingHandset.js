import { keys } from './handsetGeometry.js'

// The CSS preview uses the same pose as WebGL. It stays available if the GPU
// context is missing or lost, without requiring another texture download.
const halfWidth = 205.5
const halfHeight = 425.5
const depth = 49
const camera = 851 * 8.8
const rad = Math.PI / 180

// Rounded rectangular rails, cut from the same superellipse as the glass.
function outline(inset) {
  const rim = []
  for (let i = 0; i < 4; i++) {
    const cx = (i === 0 || i === 3 ? 1 : -1) * (halfWidth - 68)
    const cy = (i < 2 ? 1 : -1) * (halfHeight - 68)
    const arc = v => Math.sign(v) * Math.pow(Math.abs(v), 2 / 2.32) * (68 - inset)
    for (let j = 0; j <= 32; j++) {
      const t = (i + j / 32) * Math.PI / 2
      rim.push([cx + arc(Math.cos(t)), cy + arc(Math.sin(t))])
    }
  }
  return rim
}
const rim = outline(-2)
const bevel = outline(2.4)

// Convex hull of the projected back, side wall and front lip.
function silhouette(points) {
  const edge = (path, point) => {
    while (path.length > 1) {
      const [x, y] = path[path.length - 2]
      const [u, v] = path[path.length - 1]
      if ((u - x) * (point[1] - y) > (v - y) * (point[0] - x)) break
      path.pop()
    }
    path.push(point)
    return path
  }
  points.sort((a, b) => a[0] - b[0] || a[1] - b[1])
  return [...points.reduce(edge, []).slice(1), ...points.reduceRight(edge, []).slice(1)]
}


export function pose(progress, compact) {
  const rotation = compact ? progress : Math.min(1, progress * 1.08)
  const turn = 1 - rotation * rotation * (3 - 2 * rotation)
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

export function paintRail(canvas, pose, progress, height, dpr) {
  const size = Math.min(1360, Math.round(height / 851 * Math.max(2, dpr) * 760))
  if (canvas.width !== size) {
    canvas.width = size
    canvas.height = Math.round(canvas.width * 1240 / 760)
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const unit = canvas.width / 760
  ctx.setTransform(unit, 0, 0, unit, canvas.width / 2, canvas.height / 2)
  ctx.clearRect(-380, -620, 760, 1240)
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
  const contour = (ring, z) => ring.map(([x, y]) => project(x, y, z))
  const side = (y, z) => project(-halfWidth - 2, y, z)
  const top = side(-halfHeight, -depth / 2)
  const bottom = side(halfHeight, -depth / 2)
  const front = contour(rim, 0)
  // Draw the far switch first so the case occludes it at grazing angles.
  const switchShape = (x, y, length, radius) => {
    const points = []
    for (const end of [-1, 1]) {
      for (let i = 0; i <= 16; i++) {
        const a = Math.PI * (i / 16 - .5)
        points.push(project(x, y + end * (length / 2 - 7.6 + radius * Math.cos(a)), -22 + end * radius * Math.sin(a)))
      }
    }
    return points
  }
  for (const [sign, y, length] of keys) {
    const base = switchShape(sign * 207, y, length, 8)
    const cap = switchShape(sign * 211, y, length, 7.6)
    face(silhouette([...base, ...cap]), '#102445', '#243c5a')
  }
  const back = contour(bevel, -depth)
  const wall = contour(rim, 5 - depth)
  // Connect the two silhouettes at their common tangents. Use one continuous
  // surface so the rounded shoulder can't split into strips on narrow screens.
  const body = silhouette([...back, ...wall, ...front])
  face(body, gradient(top, bottom, [
    [0, '#3f5473'], [.074, '#657d9e'], [.15, '#40547a'], [.36, '#34466a'],
    [.67, '#273858'], [.89, '#213455'], [.96, '#4e6486'], [1, '#172638'],
  ]))

  const light = (at, radius, stops) => {
    const fill = ctx.createRadialGradient(...at, 0, ...at, radius)
    for (const [stop, color] of stops) fill.addColorStop(stop, color)
    return fill
  }
  ctx.save()
  ctx.clip()
  // Light rolls off across the rounded cross-section, perpendicular to the rail.
  const dx = bottom[0] - top[0]
  const dy = bottom[1] - top[1]
  const rear = side(0, -depth)
  const glass = side(0, 0)
  const width = ((glass[0] - rear[0]) * dy - (glass[1] - rear[1]) * dx) / (dx * dx + dy * dy)
  if (width > 0) {
    ctx.fillStyle = gradient(rear, [rear[0] + dy * width, rear[1] - dx * width], [
      [0, '#1935577a'], [.14, '#7f9abb12'], [.42, '#223a6200'], [.72, '#0717339c'],
      [.84, '#051635d9'], [.96, '#2148789e'], [1, '#0f1b30'],
    ])
    ctx.fillRect(-380, -620, 760, 1240)
  }
  const crown = project(-halfWidth + 26, -halfHeight + 20, -depth * .6)
  ctx.fillStyle = light(crown, 43, [[0, '#b7d9ff77'], [1, '#aacaff00']])
  ctx.fillRect(crown[0] - 43, crown[1] - 43, 86, 86)
  const bounce = side(-halfHeight + 53 - 34 * progress, -depth * .65)
  ctx.fillStyle = light(bounce, 57, [[0, '#d1e6ff87'], [.48, '#a7ccfb50'], [1, '#aacaff00']])
  ctx.fillRect(bounce[0] - 57, bounce[1] - 57, 114, 114)
  for (const y of [-341, 335]) {
    face([side(y,-depth), side(y,-1), side(y+8,-1), side(y+8,-depth)], '#09152f62', '#0a142d77')
  }
  ctx.restore()
  face(front, gradient(top, bottom, [[0,'#42679e'],[.36,'#203c62'],[1,'#13223c']]), '#345278')

  // A softbox catches the polished bevel. Move the reflection along the real
  // projected quarter arc before it travels across the top to the other corner.
  const trace = (centre, radius, strength) => {
    // Keep a faint ambient reflection, even outside the peak. Keeping the
    // translucent material throughout avoids changing GPU paint modes mid-turn.
    ctx.save()
    ctx.globalAlpha = .035 + .955 * strength
    ctx.lineWidth = 3.2
    ctx.strokeStyle = light(centre, radius, [
      [0, '#f3faff'], [.24, '#dfedffdf'], [.62, '#bddcff65'], [1, '#b8d7ff00'],
    ])
    ctx.stroke()
    ctx.restore()
  }
  const arc = Math.max(0, Math.min(1, (progress - .15) / .34))
  const sweep = Math.max(0, (progress - .49) / .16)
  const t = arc * Math.PI / 2
  const glint = project(-halfWidth + 68 - 70 * Math.cos(t) ** (2 / 2.32) + 188 * sweep,
    -halfHeight + 68 - 70 * Math.sin(t) ** (2 / 2.32), 0)
  trace(glint, 13 + arc * 16 + sweep * 58, Math.max(0, Math.min(1, (progress - .14) * 8, (.65 - progress) * 9)))
  trace(project(halfWidth - 108 + (progress - .55) * 310, -halfHeight - 2, 0), 55,
    Math.max(0, 1 - Math.abs(progress - .55) / .105))
  // The key silhouette remains present even when its face is edge-on.
  ctx.save()
  ctx.globalAlpha = Math.min(1, pose.y / 5)
  for (const [sign, y, length] of keys) {
    if (sign > 0) continue
    const base = switchShape(-207, y, length, 9.5)
    const cap = switchShape(-211, y, length, 7.6)
    face(silhouette([...base, ...cap]), '#0c1a31', '#172943')
    face(cap, gradient(side(y-length/2,-22),side(y+length/2,-22),[
      [0,'#4a6182'],[.18,'#394e6e'],[.96,'#2e4666'],[1,'#0c182b'],
    ]), '#142747')
  }
  ctx.restore()
}
