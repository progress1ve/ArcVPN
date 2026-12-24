#version 300 es
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 normal;
layout(location = 2) in float material;
uniform mat3 rotation;
uniform vec2 pose;
out vec3 local;
out vec3 world;
out vec3 surface;
flat out int kind;

void main() {
  local = position;
  surface = normal;
  kind = int(material);
  world = (rotation * position) * pose.x + vec3(pose.y, 0., 0.);
  gl_Position = vec4(world.x / 360., -world.y / 598., -world.z / 800., 1. - world.z / 7488.8);
}
