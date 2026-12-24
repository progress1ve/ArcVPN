import { makeHandset } from './handsetGeometry.js'
import vertexSource from './handset.vert?raw'
import fragmentSource from './handset.frag?raw'

const rad = Math.PI / 180

// Same rotateZ · rotateX · rotateY order and perspective as the CSS preview.
function rotation({ x, y, z }) {
  const sx = Math.sin(x * rad), cx = Math.cos(x * rad)
  const sy = Math.sin(y * rad), cy = Math.cos(y * rad)
  const sz = Math.sin(z * rad), cz = Math.cos(z * rad)
  return [
    cy * cz - sy * sx * sz, cy * sz + sy * sx * cz, -sy * cx,
    -cx * sz, cx * cz, sx,
    sy * cz + cy * sx * sz, sy * sz - cy * sx * cz, cy * cx,
  ]
}

// One mesh, one screen texture, one depth-tested draw per change of pose.
// No render loop while the page is at rest.
export function createHandset(canvas, image) {
  const gl = canvas.getContext('webgl2', { alpha: true, antialias: true, depth: true, powerPreference: 'low-power' })
  if (!gl) return null
  const program = gl.createProgram()
  const buffers = []
  const texture = gl.createTexture()
  function dispose() {
    gl.deleteTexture(texture)
    for (const buffer of buffers) gl.deleteBuffer(buffer)
    gl.useProgram(null)
    gl.deleteProgram(program)
  }
  function shader(type, source) {
    const s = gl.createShader(type)
    gl.shaderSource(s, source)
    gl.compileShader(s)
    gl.attachShader(program, s)
    gl.deleteShader(s)
  }
  function upload(target, data) {
    const buffer = gl.createBuffer()
    buffers.push(buffer)
    gl.bindBuffer(target, buffer)
    gl.bufferData(target, data, gl.STATIC_DRAW)
  }

  try {
    shader(gl.VERTEX_SHADER, vertexSource)
    shader(gl.FRAGMENT_SHADER, fragmentSource)
    gl.linkProgram(program)
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(program))
    }
    gl.useProgram(program)
    const { vertices, indices } = makeHandset()
    upload(gl.ARRAY_BUFFER, vertices)
    upload(gl.ELEMENT_ARRAY_BUFFER, indices)
    for (const [location, size, offset] of [[0, 3, 0], [1, 3, 3], [2, 1, 6]]) {
      gl.vertexAttribPointer(location, size, gl.FLOAT, false, 28, offset * 4)
      gl.enableVertexAttribArray(location)
    }
    gl.bindTexture(gl.TEXTURE_2D, texture)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
    gl.generateMipmap(gl.TEXTURE_2D)
    const ext = gl.getExtension('EXT_texture_filter_anisotropic')
    if (ext) {
      const limit = gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT)
      gl.texParameterf(gl.TEXTURE_2D, ext.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(4, limit))
    }
    gl.enable(gl.DEPTH_TEST)
    gl.depthFunc(gl.LEQUAL)
    const turn = gl.getUniformLocation(program, 'rotation')
    const pose = gl.getUniformLocation(program, 'pose')
    const light = gl.getUniformLocation(program, 'progress')
    const samples = gl.getParameter(gl.SAMPLES)
    if (gl.getError() !== gl.NO_ERROR) throw new Error('Handset texture unavailable')

    function draw(angle, progress, height, dpr) {
      // Supersample 1x displays, retain native detail on Retina, bound GPU memory.
      const density = Math.max(2, dpr * (samples ? 1 : 1.5))
      const width = Math.min(1360, Math.round(height * 720 / 851 * density))
      if (canvas.width !== width) {
        canvas.width = width
        canvas.height = Math.round(width * 1196 / 720)
        gl.viewport(0, 0, canvas.width, canvas.height)
      }
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.uniformMatrix3fv(turn, false, rotation(angle))
      gl.uniform2f(pose, angle.scale, angle.offset * 411)
      gl.uniform1f(light, progress)
      gl.drawElements(gl.TRIANGLES, indices.length, gl.UNSIGNED_SHORT, 0)
    }
    return { draw, dispose }
  } catch (error) {
    dispose()
    console.warn('Handset preview fallback', error)
    return null
  }
}
