// The map in 3D and on foot. web/map.js lays the cities out, holds the camera and does everything you can press; this draws them and moves the walker.
// It is built into web/world.js (see README.md here), which the page only fetches when someone opens 3D or Walk.
import * as THREE from "three";
import { emptyRecipe, type BuildRecipe } from "./engine/recipe";
import { projectRecipe, merged } from "./engine/projector";
import { resolveMaterial } from "./engine/materials";
import { Snakes, type Streets } from "./snakes";
import { Signs, type Sign } from "./signs";
export { Walker, EYE } from "./walker";

export interface Building { x: number; z: number; h: number; lot: number; gone?: boolean; }
export interface City { x: number; z: number; r: number; slices: { from: number; to: number; tint: [number, number, number] }[]; }
export interface Camera { e: number[]; f: number[]; u: number[]; m: Float32Array; dist: number; fov: number; near: number; far: number; }
export interface Look { view: string; aspect: number; step: number; faint: number; dim: number; still: boolean; now: number; tier10: boolean; }
interface Options { canvas: HTMLCanvasElement; count: number; cities: City[]; roads: number; own: number; half: number; lane: number; block: number; around: (x: number, z: number, r: number) => Building[]; sign: (p: Building) => Sign; tint: (p: Building) => string; lost: () => void; }

const NIGHT = new THREE.Color(0x07090a), STREET = new THREE.Color(0x0b1712);

/** Every building is the same recipe: walls as tall as its height, and a roof that sits on top of them. */
const tower = (half: number): BuildRecipe => emptyRecipe("structure.package", { materialSlots: { wall: { base: "wall" } }, parts: [
  { id: "walls", kind: "box", params: { width: half * 2, height: 1, depth: half * 2 }, position: [0, 0.5, 0], material_slot: "wall" },
  { id: "roof", kind: "box", params: { width: half * 2 + 0.05, height: 0.035, depth: half * 2 + 0.05 }, position: [0, 0.0175, 0], material_slot: "wall" }] });
/** What you only see up close: a step, a door with a lamp over it, and a post at the corner. */
const porch = (half: number): BuildRecipe => emptyRecipe("structure.porch", { materialSlots: { plinth: { base: "plinth" }, door: { base: "door" }, lamp: { base: "lamp" }, post: { base: "post" } }, parts: [
  { id: "plinth", kind: "box", params: { width: half * 2 + 0.06, height: 0.03, depth: half * 2 + 0.06 }, position: [0, 0.015, 0], material_slot: "plinth" },
  { id: "step", kind: "box", params: { width: 0.07, height: 0.02, depth: 0.22 }, position: [half + 0.05, 0.01, 0.2], material_slot: "plinth" },
  { id: "frame", kind: "box", params: { width: 0.02, height: 0.3, depth: 0.19 }, position: [half + 0.004, 0.15, 0.2], material_slot: "post", children: [
    { id: "door", kind: "box", params: { width: 0.012, height: 0.27, depth: 0.15 }, position: [0.007, -0.012, 0], material_slot: "door" }] },
  { id: "lamp", kind: "sphere", params: { radius: 0.014 }, position: [half + 0.035, 0.335, 0.2], material_slot: "lamp" }] });
const lamppost = (): BuildRecipe => emptyRecipe("street.lamp", { materialSlots: { post: { base: "post" }, lamp: { base: "lamp" } }, parts: [
  { id: "post", kind: "cylinder", params: { radius: 0.014, height: 0.86, taper: 0.4, segments: 6 }, position: [0, 0.43, 0], material_slot: "post" },
  { id: "bulb", kind: "sphere", params: { radius: 0.036 }, position: [0, 0.88, 0], material_slot: "lamp" }] });

/** Many copies of one small recipe, for the ones near you: one draw for each of its parts. */
class Copies {
  readonly group = new THREE.Group(); private parts: { mesh: THREE.InstancedMesh; own: THREE.Matrix4 }[] = []; private m = new THREE.Matrix4(); private o = new THREE.Matrix4();
  constructor(recipe: BuildRecipe, private most: number) {
    for (const part of projectRecipe(recipe).partMeshes.values()) { const mesh = new THREE.InstancedMesh(part.geometry, part.material, most); mesh.count = 0; mesh.frustumCulled = false; this.group.add(mesh); this.parts.push({ mesh, own: part.matrixWorld.clone() }); }
  }
  set(spots: { x: number; z: number; turn: number }[]) {
    const n = Math.min(this.most, spots.length);
    for (const { mesh, own } of this.parts) { for (let i = 0; i < n; i++) { this.o.makeRotationY(spots[i].turn).setPosition(spots[i].x, 0, spots[i].z); mesh.setMatrixAt(i, this.m.multiplyMatrices(this.o, own)); } mesh.count = n; mesh.instanceMatrix.needsUpdate = true; }
  }
}

export function createWorld(o: Options) {
  const renderer = new THREE.WebGLRenderer({ canvas: o.canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
  o.canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); o.lost(); });
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(), fog = new THREE.FogExp2(NIGHT.getHex(), 0.02); scene.fog = fog; scene.background = fog.color;
  const sky = new THREE.HemisphereLight(0xcfeee0, 0x0c1a14, 1.5), moon = new THREE.DirectionalLight(0xe8fff4, 1.9), hand = new THREE.PointLight(0xbfffdc, 0, 5, 0); moon.position.set(-0.55, 1, 0.75); scene.add(sky, moon, moon.target, hand);

  // the ground: a dark plain, and each city's circle on it tinted by result, with the streets' markings and the pools of light under the lamps
  const plain = new THREE.Mesh(new THREE.PlaneGeometry(9000, 9000).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: 0x080c0a, depthWrite: false })); plain.renderOrder = -2; scene.add(plain);
  const spots: number[] = [], tints: number[] = [], mids: number[] = [];
  for (const c of o.cities) for (const s of c.slices) for (let a = s.from; a < s.to - 1e-6;) { const b = Math.min(s.to, a + 0.02), R = c.r + 0.8; spots.push(c.x, 0, c.z, c.x + Math.sin(a) * R, 0, c.z - Math.cos(a) * R, c.x + Math.sin(b) * R, 0, c.z - Math.cos(b) * R); for (let i = 0; i < 3; i++) { tints.push(...s.tint.map((v) => v / 255)); mids.push(c.x, c.z); } a = b; }
  const floorShape = new THREE.BufferGeometry(); floorShape.setAttribute("position", new THREE.Float32BufferAttribute(spots, 3)); floorShape.setAttribute("tint", new THREE.Float32BufferAttribute(tints, 3)); floorShape.setAttribute("mid", new THREE.Float32BufferAttribute(mids, 2));
  const floorLook = { fogColor: { value: fog.color }, density: { value: 0 }, close: { value: 0 }, eye: { value: new THREE.Vector3() } };
  const floor = new THREE.Mesh(floorShape, new THREE.ShaderMaterial({ side: THREE.DoubleSide, depthWrite: false, uniforms: floorLook, defines: { LANE: o.lane.toFixed(2), BLOCK: o.block.toFixed(2) },
    vertexShader: "attribute vec3 tint; attribute vec2 mid; varying vec3 vT; varying vec2 vP; varying vec3 vW; void main() { vT = tint; vP = position.xz - mid; vW = position; gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.); }",
    fragmentShader: `uniform vec3 fogColor; uniform float density; uniform float close; uniform vec3 eye; varying vec3 vT; varying vec2 vP; varying vec3 vW;
      float edge(float d, float w) { return 1. - smoothstep(w * .5, w * .5 + max(w, .004), d); }
      void main() {
        vec3 base = pow(mix(vec3(.027, .035, .039), vT, .1), vec3(2.2)); vec2 px = fwidth(vP);
        vec2 s = vec2(mod(vP.x - 2.3 + LANE * .5, LANE) - LANE * .5, mod(vP.y - 10.3 + BLOCK * .5, BLOCK) - BLOCK * .5);       // from the middle of the nearest street each way
        float up = step(abs(s.x), .9), across = step(abs(s.y), .9), road = max(up, across), fine = 1. - smoothstep(.05, .3, max(px.x, px.y));
        vec3 c = mix(base, base * .55 + vec3(.0012, .0035, .0022), road * fine);
        // a rattlesnake's diamonds down the middle of every street
        float along = across > .5 && up < .5 ? vP.x : vP.y, side = across > .5 && up < .5 ? s.y : s.x, d = abs(abs(mod(along, .58) - .29) + abs(side) * 1.5 - .2);
        float thin = 1. - smoothstep(.012, .05, max(px.x, px.y)); c += vec3(.03, .19, .09) * edge(d, .012) * road * (1. - up * across) * thin;
        c += vec3(.02, .1, .05) * edge(abs(max(abs(s.x) * up, abs(s.y) * across) - .86), .01) * road * (1. - up * across) * fine;
        vec2 l = vec2(abs(s.x) - .8, abs(s.y) - .8); float pool = exp(-dot(l, l) * 1.6); c += vec3(.045, .16, .09) * pool * close;
        float far = distance(vW, eye), f = 1. - exp(-far * far * density * density); gl_FragColor = vec4(mix(c, fogColor, f), 1.);
        #include <colorspace_fragment>
      }` })); floor.renderOrder = -1; floor.frustumCulled = false; scene.add(floor);
  // the sky, seen from the street
  const dome = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 16), new THREE.ShaderMaterial({ side: THREE.BackSide, depthWrite: false, depthTest: false, transparent: false, uniforms: { fogColor: floorLook.fogColor, close: floorLook.close },
    vertexShader: "varying vec3 d; void main() { d = position; vec4 p = projectionMatrix * vec4(mat3(viewMatrix) * position, 1.); gl_Position = p.xyww; }",
    fragmentShader: `uniform vec3 fogColor; uniform float close; varying vec3 d; void main() { vec3 n = normalize(d); vec3 top = vec3(.0012, .0022, .0022); vec3 c = mix(fogColor, top, smoothstep(0., .55, n.y));
      vec2 g = vec2(atan(n.x, n.z) * 60., n.y * 60.), id = floor(g), q = abs(fract(g) - .5); float r = fract(sin(dot(id, vec2(12.9898, 78.233))) * 43758.5453); c += vec3(.35, .75, .5) * step(.985, r) * step(max(q.x, q.y), .07) * smoothstep(.12, .4, n.y);
      gl_FragColor = vec4(mix(fogColor, c, close), 1.);
      #include <colorspace_fragment>
    }` })); dome.renderOrder = -3; dome.frustumCulled = false; scene.add(dome);

  // every building, in one draw
  const shape = merged(projectRecipe(tower(o.half)), { walls: 0, roof: 1 }), towers = new THREE.InstancedBufferGeometry(); towers.index = shape.index; for (const k of Object.keys(shape.attributes)) towers.setAttribute(k, shape.attributes[k]); towers.instanceCount = o.count;
  const place = new THREE.InstancedBufferAttribute(new Float32Array(o.count * 3), 3), tint = new THREE.InstancedBufferAttribute(new Uint8Array(o.count * 4), 4, true), lit = new THREE.InstancedBufferAttribute(new Uint8Array(o.count), 1); place.setUsage(THREE.DynamicDrawUsage); lit.setUsage(THREE.DynamicDrawUsage);
  towers.setAttribute("place", place); towers.setAttribute("tint", tint); towers.setAttribute("lit", lit);
  const wall = resolveMaterial({ base: "wall" }).clone(), look = { uStep: { value: 1 }, uDim: { value: 0.2 }, uHalf: { value: o.half } };
  const rim = resolveMaterial({ base: "wall" }).onBeforeCompile; wall.customProgramCacheKey = () => "tower|rim";
  wall.onBeforeCompile = (s, r) => {
    rim.call(wall, s, r); Object.assign(s.uniforms, look);
    s.vertexShader = s.vertexShader.replace("void main() {", `attribute vec3 place; attribute vec4 tint; attribute float lit; attribute float code; uniform float uDim; varying vec4 vTint; varying vec3 vSpot; varying float vTall; varying float vRoof; varying float vLit;\nvoid main() {`)
      .replace("#include <begin_vertex>", `vec3 transformed = vec3(position.x + place.x, code < .5 ? position.y * place.z : position.y + place.z, position.z + place.y); if (lit > 3.5) transformed = vec3(0., -9., 0.);
        vSpot = vec3(position.x, transformed.y, position.z); vTall = place.z; vRoof = normal.y > .5 ? 1. : code > .5 ? .5 : 0.; vLit = lit < .5 ? uDim : lit > 2.5 ? 1.35 : 1.;
        vec3 t = lit > 1.5 && lit < 2.5 ? mix(tint.rgb, vec3(1.), .55) : tint.rgb; vTint = vec4(pow(t, vec3(2.2)), tint.a);`);
    s.fragmentShader = s.fragmentShader.replace("void main() {", `uniform float uStep; uniform float uHalf; varying vec4 vTint; varying vec3 vSpot; varying float vTall; varying float vRoof; varying float vLit;\nvoid main() {`)
      .replace("#include <color_fragment>", `float k = vRoof > .75 ? 1. : vRoof > .25 ? .8 : .4 + .4 * clamp(vSpot.y / 1.5, 0., 1.); diffuseColor.rgb *= vTint.rgb * k * vLit;`)
      .replace("#include <emissivemap_fragment>", `totalEmissiveRadiance += vTint.rgb * vLit * (vRoof > .25 ? .3 : .1);
        if (vRoof < .25) { float b = (vSpot.y - .15) / uStep, w = fwidth(b), d = abs(b - floor(b + .5)); if (b > .3) totalEmissiveRadiance += vTint.rgb * vLit * 1.1 * (1. - smoothstep(max(w * .6, .012), max(w * 1.6, .024), d)) * (1. - smoothstep(.2, .5, w)); }
        if (vRoof > .75 && vTint.a > .5 && max(abs(vSpot.x), abs(vSpot.z)) < uHalf * .5) { diffuseColor.rgb = vec3(0.); totalEmissiveRadiance = vec3(.9) * vLit; }`);
  };
  const all = new THREE.Mesh(towers, wall); all.frustumCulled = false; scene.add(all);

  // the links between packages, as low arcs
  const arcs = (n: number) => {
    const g = new THREE.InstancedBufferGeometry(), index: number[] = []; for (let i = 0; i < 20; i++) index.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 2, i * 2 + 1, i * 2 + 3); g.setIndex(index); g.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(42 * 3), 3));
    const ends = new THREE.InstancedInterleavedBuffer(new Float32Array(Math.max(1, n) * 6), 6), on = new THREE.InstancedBufferAttribute(new Uint8Array(Math.max(1, n)), 1); g.setAttribute("a", new THREE.InterleavedBufferAttribute(ends, 3, 0)); g.setAttribute("b", new THREE.InterleavedBufferAttribute(ends, 3, 3)); g.setAttribute("lit", on); g.instanceCount = n;
    const mesh = new THREE.Mesh(g, arcLook); mesh.frustumCulled = false; mesh.renderOrder = 5; scene.add(mesh); return { g, ends, on, mesh };
  };
  const arcSet = { m: { value: new THREE.Matrix4() }, px: { value: new THREE.Vector2() }, faint: { value: 0 } };
  const arcLook = new THREE.RawShaderMaterial({ glslVersion: THREE.GLSL3, transparent: true, depthWrite: false, side: THREE.DoubleSide, uniforms: arcSet,
    vertexShader: `in vec3 a; in vec3 b; in float lit; uniform mat4 m; uniform vec2 px; uniform float faint; out vec4 col;
      vec4 on(float t) { vec3 q = mix(a, b, t); q.y += .16 * distance(a.xz, b.xz) * 4. * t * (1. - t); return m * vec4(q, 1.); }
      void main() { float t = float(gl_VertexID / 2) / 20., s = float(gl_VertexID % 2) * 2. - 1.; vec4 p = on(t), q = on(min(1., t + .02)), r = on(max(0., t - .02));
        vec2 d = (q.xy / max(q.w, .01) - r.xy / max(r.w, .01)) * px; d = length(d) > 0. ? normalize(d) : vec2(1., 0.); float w = lit > .5 ? 1.3 : .6; p.xy += vec2(-d.y, d.x) * s * w * 2. / px * p.w;
        gl_Position = lit > 2.5 ? vec4(2., 2., 2., 1.) : p; col = lit > 1.5 ? vec4(1., .62, .39, .95) : lit > .5 ? vec4(1., 1., 1., .95) : vec4(.62, .78, .72, faint); }`,
    fragmentShader: "precision mediump float; in vec4 col; out vec4 o; void main() { o = col; }" });
  const roads = arcs(o.roads), own = arcs(o.own); own.g.instanceCount = 0;

  // what is only there on foot
  const porches = new Copies(porch(o.half), 260), lamps = new Copies(lamppost(), 120), snakes = new Snakes(9), signs = new Signs(o.half), foot = new THREE.Group(); foot.add(porches.group, lamps.group, snakes.mesh, signs.mesh); snakes.mesh.visible = true; scene.add(foot);
  let W = 1, H = 1, scale = 1, slow = 0, before = 0, spot = "", stale = true;
  const cityAt = (x: number, z: number) => o.cities.reduce((a, b) => Math.hypot(x - a.x, z - a.z) - a.r < Math.hypot(x - b.x, z - b.z) - b.r ? a : b);
  const streets = (c: City): Streets => ({ x: (i) => c.x + i * o.lane + 2.3, z: (j) => c.z + j * o.block + 10.3, cell: (x, z) => [Math.round((x - c.x - 2.3) / o.lane), Math.round((z - c.z - 10.3) / o.block)], on: (x, z) => Math.hypot(x - c.x, z - c.z) < c.r + 1 });
  function surround(x: number, z: number) {
    const some = o.around(x, z, 11).filter((p) => !p.gone), at = streets(cityAt(x, z)), [ci, cj] = at.cell(x, z), posts = [];
    porches.set(some.filter((p) => p.h > 0.42).map((p) => ({ x: p.x, z: p.z, turn: Math.abs(p.lot % 2) ? 0 : Math.PI })));
    for (let i = ci - 4; i <= ci + 4; i++) for (let j = cj - 1; j <= cj + 1; j++) if (at.on(at.x(i), at.z(j))) for (const a of [-0.8, 0.8]) posts.push({ x: at.x(i) + a, z: at.z(j) + a, turn: 0 });
    lamps.set(posts); signs.show(some.filter((p) => p.h > 0.98).sort((p, q) => Math.hypot(p.x - x, p.z - z) - Math.hypot(q.x - x, q.z - z)), o.sign);
  }
  const size = () => { renderer.setSize(Math.max(1, Math.round(W * scale)), Math.max(1, Math.round(H * scale)), false); arcSet.px.value.set(W, H); };

  return {
    resize(w: number, h: number) { W = w; H = h; size(); },
    heights(some: Building[], ends: Float32Array) { some.forEach((p, i) => place.setXYZ(i, p.x, p.z, p.h)); place.needsUpdate = true; (roads.ends.array as Float32Array).set(ends); roads.ends.needsUpdate = true; stale = true; },
    light(now: Uint8Array, links: Uint8Array) { (lit.array as Uint8Array).set(now); lit.needsUpdate = true; (roads.on.array as Uint8Array).set(links); roads.on.needsUpdate = true; stale = true; },
    colors(rgba: Uint8Array) { (tint.array as Uint8Array).set(rgba); tint.needsUpdate = true; signs.forget(); stale = true; },
    lines(ends: Float32Array, on: Uint8Array, n: number) { (own.ends.array as Float32Array).set(ends); own.ends.needsUpdate = true; (own.on.array as Uint8Array).set(on); own.on.needsUpdate = true; own.g.instanceCount = n; },
    /** Whether a building's name is on a sign you could be looking at, so that it needn't be written again. */
    signed: (p: Building) => foot.visible && signs.has(p),
    frame(p: Camera, look_: Look) {
      const walk = look_.view === "walk" && p.dist < 2, open = Math.min(1, Math.max(0, (p.fov - 0.1) / 0.4)), [x, y, z] = p.e;
      camera.fov = p.fov * 180 / Math.PI; camera.aspect = look_.aspect; camera.near = p.near; camera.far = p.far; camera.updateProjectionMatrix(); camera.position.set(x, y, z); camera.up.set(p.u[0], p.u[1], p.u[2]); camera.lookAt(x + p.f[0], y + p.f[1], z + p.f[2]);
      const near = Math.min(1, Math.max(0, 1 - (p.dist - 0.5) / 12)); fog.density = Math.min(0.05, 0.3 / p.dist) * open; fog.color.copy(NIGHT).lerp(STREET, near); floorLook.density.value = fog.density; floorLook.close.value = near; floorLook.eye.value.copy(camera.position);
      hand.position.set(x, y + 0.15, z); hand.intensity = 0.55 * near; sky.intensity = 1.5 - 0.95 * near; moon.intensity = 1.9 - 1.25 * near; look.uStep.value = look_.step; look.uDim.value = look_.dim; arcSet.m.value.fromArray(p.m); arcSet.faint.value = look_.faint; roads.mesh.visible = look_.faint > 0 && o.roads > 0; own.mesh.visible = own.g.instanceCount > 0;
      foot.visible = walk;
      if (walk) { const here = Math.round(x) + "," + Math.round(z); if (stale || here !== spot && (look_.tier10 || look_.still)) { spot = here; stale = false; surround(x, z); } snakes.step(Math.min(0.05, (look_.now - before) / 1000), look_.now, streets(cityAt(x, z)), x, z, look_.still); }
      renderer.render(scene, camera);
      const took = look_.now - before; before = look_.now; if (took > 0 && took < 200) { slow = slow * 0.95 + took * 0.05; if (slow > 30 && scale > 0.55) { scale *= 0.8; slow = 16; size(); } }          // a slower computer draws fewer pixels
    },
    stats: () => ({ calls: renderer.info.render.calls, triangles: renderer.info.render.triangles, scale }),
    dispose() { renderer.dispose(); },
  };
}
