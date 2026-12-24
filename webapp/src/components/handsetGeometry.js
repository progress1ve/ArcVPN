// Model units in the existing 411-wide hero coordinate system.
// +Y is down, +Z faces the viewer. Every contour has the same winding and seam.
const halfWidth = 205.5
const halfHeight = 429.4
const corner = 84
const tau = Math.PI * 2

export const keys = [
  // side, centre Y, overall length
  [-1, -233, 39.6], [-1, -152, 64.2], [-1, -71, 64.2], [1, -111.5, 101.4],
]

export function outline(inset, steps = 40) {
  const ring = []
  const radius = corner - inset
  const power = 2 / 2.32
  const signed = (v, exponent) => Math.sign(v) * Math.abs(v) ** exponent
  for (let q = 0; q < 4; q++) {
    const x = (q === 0 || q === 3 ? 1 : -1) * (halfWidth - corner)
    const y = (q < 2 ? 1 : -1) * (halfHeight - corner)
    for (let j = 0; j <= steps; j++) {
      const t = (q + j / steps) * tau / 4
      const u = Math.cos(t)
      const v = Math.sin(t)
      // Gradient of the implicit superellipse gives the outward surface normal.
      const nx = signed(u, 2 - power)
      const ny = signed(v, 2 - power)
      const length = Math.hypot(nx, ny)
      ring.push([x + radius * signed(u, power), y + radius * signed(v, power), nx / length, ny / length])
    }
  }
  return ring
}

export function makeHandset() {
  const vertices = []
  const triangles = []
  const count = () => vertices.length / 7
  function strip(a, b, size) {
    for (let i = 0; i < size; i++) {
      const j = (i + 1) % size
      triangles.push(a + i, a + j, b + j, a + i, b + j, b + i)
    }
  }
  function disk(start, size) {
    for (let i = 1; i < size - 1; i++) triangles.push(start, start + i, start + i + 1)
  }

  // Sweep a compound shoulder around the perimeter. The gasket and glass
  // have independent normals at the joint. The display is a single flat face.
  function shell(material, profile) {
    let last
    for (const [inset, z, angle] of profile) {
      const t = angle * tau / 360
      const first = count()
      const path = outline(inset)
      for (const [x, y, nx, ny] of path) {
        vertices.push(x, y, z, nx * Math.cos(t), ny * Math.cos(t), Math.sin(t), material)
      }
      if (last !== undefined) strip(last, first, path.length)
      if (material === 3) disk(first, path.length)
      last = first
    }
  }
  shell(0, [
    [8,-48,-90], [4,-47,-60], [1.6,-45,-37], [.4,-42,-14], [0,-38,-2],
    [0,-18,0], [.12,-13,4], [.5,-9,9], [1.1,-7,19], [1.9,-5,27],
    [3.15,-3,36], [4.1,-1.7,47], [4.7,-1.25,63], [5.45,-1.1,82], [6.25,-1.1,90],
  ])
  shell(1, [[6.25,-1.1,90], [6.95,-1.1,90]])
  shell(2, [[6.95,-1.1,28], [7.6,-.52,60], [8.8,-.16,81], [11,0,89], [15.1,0,90]])
  shell(3, [[15.1,0,90]])

  // A socket, recessed black gasket and an extruded, radiused cap on each rail.
  for (const [side, centre, length] of keys) {
    function cap(material, sections) {
      let last
      for (const [height, radius, angle] of sections) {
        const first = count()
        const t = angle * tau / 360
        for (const end of [-1, 1]) {
          for (let j = 0; j <= 18; j++) {
            const a = Math.PI * (j / 18 - .5)
            const y = end * Math.cos(a)
            const z = end * Math.sin(a)
            vertices.push(
              side * (halfWidth + height), centre + end * (length / 2 - 7.6) + radius * y, -22 + radius * z,
              side * Math.sin(t), y * Math.cos(t), z * Math.cos(t), material,
            )
          }
        }
        const size = count() - first
        if (last !== undefined) strip(last, first, size)
        if (material === 5 && angle === 90) disk(first, size)
        last = first
      }
    }
    cap(4, [[-.32,10.65,46], [.13,9.65,18], [.18,8.9,75], [.18,7.25,90]])
    cap(5, [[0,7.6,0], [2.4,7.6,0], [2.96,7.45,25], [3.31,7.05,60], [3.4,6.42,90]])
  }
  return { vertices: new Float32Array(vertices), indices: new Uint16Array(triangles) }
}
