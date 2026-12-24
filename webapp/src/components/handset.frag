#version 300 es
precision highp float;
uniform mat3 rotation;
uniform sampler2D screen;
uniform float progress;
in vec3 local;
in vec3 world;
in vec3 surface;
flat in int kind;
out vec4 color;

float bell(float x) { return exp2(-x * x); }

// Reflected strip light. Its centre travels along the curved shoulder, then
// crosses the top lip. Evaluate in object space so reverse scroll retraces it.
float softbox(vec3 n, vec3 r) {
  float arc = smoothstep(.1, .49, progress);
  float travel = smoothstep(.44, .68, progress);
  float angle = arc * 1.570796;
  vec2 spot = vec2(-121.5, -345.4) - 79. * pow(max(vec2(cos(angle), sin(angle)), 0.), vec2(.862));
  spot.x += 321. * travel;
  float radius = 14. + 10. * arc + 52. * travel;
  float envelope = smoothstep(.11, .26, progress) * (1. - smoothstep(.56, .71, progress));
  float lobe = bell((n.z - .84) / .175);
  return envelope * bell(length(local.xy - spot) / radius) * lobe * (.87 + .13 * r.z);
}

vec3 alloy(vec3 n, vec3 normal, vec3 r) {
  // Satin blue aluminium. Cool skylight above the device, a darker flag
  // near the glass, and a broad reflection on the back of the shoulder.
  float side = 1. - smoothstep(.02, .88, n.z);
  float sky = .5 - .5 * normal.y;
  float top = bell((local.y + 344.) / 71.);
  float bottom = bell((local.y - 377.) / 54.);
  float key = bell((local.y + 364. + progress * 44.) / 31.)
            * bell((local.z + 32.) / 16.) * (.36 + .64 * max(0., -n.x));
  float facing = 1. - smoothstep(.01,.4,abs(rotation[0].z));
  float crown = smoothstep(.18,.95,-n.y);
  float flag = bell((n.z - .64) / .31);
  float polish = bell((n.z - .92) / .105);
  vec3 blue = vec3(.226,.312,.453) * (.78 + .19 * sky - .135 * local.y / 429.);
  blue *= .98 + .12 * top + .09 * bottom;
  blue *= 1. - .64 * flag - .35 * smoothstep(.83,1.,n.z);
  blue += vec3(.003,.04,.113) * (flag + polish);
  blue += vec3(.11,.18,.27) * polish * (.12 + .72 * sky + .15 * r.y);
  blue += vec3(.27,.34,.45) * key * side;
  blue += vec3(.043,.061,.095) * top * bell((n.z - .37) / .33);
  // A broad overhead softbox is visible in the forward-facing bevel.
  vec3 front = mix(vec3(.145,.245,.391), vec3(.293,.435,.661), crown);
  front *= .83 - .16 * local.y / 429. + .17 * top + .11 * bottom;
  front *= 1. - .61 * smoothstep(.78,.97,n.z);
  front += vec3(.039,.071,.11) * bell((n.z - .52) / .26);
  blue = mix(blue, front, facing * smoothstep(.04,.25,n.z));
  float rim = bell((n.z - .72) / .23);
  float lower = bell((local.x - 103. + 70. * progress) / 56.) * smoothstep(343.,428.,local.y);
  blue += vec3(.092,.123,.16) * lower * rim;
  blue += vec3(.73,.8,.86) * softbox(n, r);
  // Two inset bands in the side wall. Derivative AA keeps the seam stable
  // as the projected width of the wall approaches a single device pixel.
  float band = abs(abs(local.y) - 336.8);
  float aa = clamp(fwidth(band), .18, 1.4);
  float insert = 1. - smoothstep(4.28 - aa, 4.28 + aa, band);
  float seam = 1. - smoothstep(.08, .42 + aa, abs(band - 4.28));
  blue *= 1. - (.24 * insert + .33 * seam) * (1. - smoothstep(.4,.96,n.z));
  return blue;
}

void main() {
  if (kind == 3) {
    // Crop only the old bezel. The original 3x cabinet artwork stays unlit.
    vec2 uv = vec2(.5) + local.xy * vec2(.931 / 380.8, .97 / 828.6);
    color = vec4(texture(screen, uv).rgb, 1.);
    return;
  }
  vec3 n = normalize(surface);
  vec3 normal = rotation * n;
  vec3 eye = normalize(vec3(0., 0., 7488.8) - world);
  vec3 r = reflect(-eye, normal);
  vec3 result;
  if (kind == 0) {
    result = alloy(n, normal, r);
  } else if (kind == 1) {
    result = vec3(.016,.026,.043);
  } else if (kind == 2) {
    float fresnel = pow(1. - clamp(dot(eye, normal), 0., 1.), 3.);
    float lip = bell((n.z - .87) / .11);
    result = vec3(.019,.024,.034) + vec3(.044,.067,.102) * (lip + fresnel);
    result += vec3(.29,.34,.39) * softbox(n,r);
    // Earpiece set into the black border above the camera.
    float slot = length(vec2(max(0.,abs(local.x)-72.),local.y+420.));
    float pixel = clamp(fwidth(slot),.15,1.);
    result = mix(result, vec3(.014,.02,.031), 1. - smoothstep(1.-pixel,1.+pixel,slot));
  } else if (kind == 4) {
    result = vec3(.023,.042,.082) + vec3(.53,.65,.82) * max(0., n.y);
  } else {
    float face = abs(n.x);
    float highlight = bell((face - .8) / .18);
    float falloff = .91 - .13 * n.z - .26 * normal.y;
    result = mix(vec3(.077,.197,.366),vec3(.247,.34,.481),face) * falloff;
    result += vec3(.16,.19,.24) * highlight * max(0., -n.z - n.y);
    result *= .61 + .39 * smoothstep(205.5,207.8,abs(local.x));
    result *= 1. - .71 * pow(abs(n.y), 3.);
    result *= 1. - .27 * bell((face - .87) / .17);
    result += vec3(.025,.076,.143) * bell((face - .02) / .27) * max(0.,n.z);
  }
  color = vec4(result, 1.);
}
