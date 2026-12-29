// A faint light on the edge of a surface that turns away from you, added in the material's own shader, before fog and tone.
import * as THREE from "three";

const RIM = { color: new THREE.Color(0x74e3a0), strength: 0.1, power: 3.2 };
const done = new WeakSet<THREE.Material>();

export function applyClayRim(material: THREE.Material, rim = RIM): void {
  if (done.has(material)) return;
  done.add(material);
  const before = material.onBeforeCompile, key = material.customProgramCacheKey;
  material.onBeforeCompile = (shader, renderer) => {
    before.call(material, shader, renderer);
    const anchor = "#include <opaque_fragment>";
    if (!shader.fragmentShader.includes(anchor)) return;
    shader.uniforms.uRimColor = { value: rim.color };
    shader.uniforms.uRim = { value: new THREE.Vector2(rim.strength, rim.power) };
    shader.fragmentShader = shader.fragmentShader
      .replace("void main() {", "uniform vec3 uRimColor; uniform vec2 uRim;\nvoid main() {")
      .replace(anchor, `{ float nv = clamp(dot(normalize(normal), normalize(vViewPosition)), 0.0, 1.0); outgoingLight += uRimColor * (uRim.x * pow(1.0 - nv, uRim.y)); }\n${anchor}`);
  };
  material.customProgramCacheKey = () => key.call(material) + "|rim";
  material.needsUpdate = true;
}
