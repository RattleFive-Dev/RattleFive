// The map: one building for each package that we've read, in a city for each language, and lines between the ones that use each other.
//   #/map   #/map/python/NAME   #/map/javascript/NAME   #/map/rust/NAME
// One camera. The flat map looks straight down through a very long lens, 3D tilts it, and walking puts the camera in the street.
// The flat map is drawn here. 3D and Walk are drawn by world.js, which is fetched the first time someone opens either; until it's there, or where
// it can't run, they're drawn here too, more plainly.
function makeMap(kit) {
  const { el, link, num, human, trouble, label, packages } = kit;
  const CITIES = [["rust", "Rust"], ["python", "Python"], ["javascript", "JavaScript"]], TITLE = Object.fromEntries(CITIES);
  const COLORS = { verified: "#74e3a0", passed: "#9fd8c0", turned_down: "#f2c14e", waiting: "#7cc7ff", held: "#6f8078", flagged: "#ff5470", closed: "#74e3a0", leans: "#9fd8c0", reaches: "#7cc7ff", unclear: "#f2c14e" };
  const ORDER = ["verified", "passed", "waiting", "held", "turned_down", "flagged", "closed", "leans", "reaches", "unclear"];
  const UNKNOWN = "#46544d", USES = "#ffffff", USED = "#ff9e64", rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const says = (l, r) => l === "rust" ? label(r) : packages().label(r), pageOf = (b) => b.city.lang === "rust" ? "#/crate/" + encodeURIComponent(b.name) : packages().pageOf(b.city.lang, b.name);
  const mapOf = (b) => `#/map/${b.city.lang}/` + b.name.split("/").map(encodeURIComponent).join("/").replace("%40", "@");
  const book = document.getElementById("book"), calm = matchMedia("(prefers-reduced-motion: reduce)");
  const TAU = Math.PI * 2, HALF = 0.36, LANE = 3.6, BLOCK = 11.6, clamp = (v, a, b) => Math.min(b, Math.max(a, v)), mix = (a, b, t) => a + (b - a) * t;
  let root = null, world = null, loading = null, wanted = "", gl = null, draw = null;
  let deep = null, walker = null, engine = null, fetched = null;      // world.js, once it is here

  // ---------- where everything stands ----------
  // Lots come in rows of two with a street on each side, so that every building has a front door. The lots nearest the middle are taken,
  // cut into a slice for each result, and filled outward from the most downloaded.
  const lotX = (i) => Math.floor(i / 2) * LANE + (((i % 2) + 2) % 2), lotZ = (j) => Math.floor(j / 10) * BLOCK + (((j % 10) + 10) % 10);
  function layCity(lang, d) {
    const n = d.names.length, city = { lang, n, d, lots: new Map(), slices: [], x: 0, z: 0 }, reach = Math.ceil(Math.sqrt(n / Math.PI) * 1.5) + 12, lots = [];
    for (let i = -reach; i <= reach; i++) for (let j = -reach; j <= reach; j++) { const x = lotX(i), z = lotZ(j); lots.push([x * x + z * z, x, z, i, j]); }
    lots.sort((a, b) => a[0] - b[0]); lots.length = n; city.r = n ? Math.sqrt(lots[n - 1][0]) + 1.2 : 0;
    for (const l of lots) l.push((Math.atan2(l[1], -l[2]) + TAU) % TAU);
    lots.sort((a, b) => a[5] - b[5]);
    const by = d.results.map(() => []); for (let i = 0; i < n; i++) by[+d.r[i]].push(i);
    city.buildings = new Array(n); let at = 0;
    for (const [k, some] of d.results.map((name, i) => [name, by[i]]).filter(([, s]) => s.length).sort((a, b) => ORDER.indexOf(a[0]) - ORDER.indexOf(b[0]))) {
      const mine = lots.slice(at, at + some.length).sort((a, b) => a[0] - b[0]);
      city.slices.push({ result: k, n: some.length, from: lots[at][5] }); at += some.length;
      some.forEach((p, i) => { const l = mine[i]; city.buildings[p] = { city, i: p, name: d.names[p], result: k, downloads: d.d[p], lines: d.l[p], x: l[1], z: l[2], lot: l[3], uses: [], used: [], more: d.m ? d.m[p] : 0, proved: false }; city.lots.set(l[3] + "," + l[4], city.buildings[p]); });
    }
    city.slices.forEach((s, i) => { s.to = i + 1 < city.slices.length ? city.slices[i + 1].from : TAU; if (!i) s.from = 0; });
    for (const p of d.p || []) city.buildings[p].proved = true;
    (d.u || []).forEach((some, a) => { for (const b of some) { city.buildings[a].uses.push(city.buildings[b]); city.buildings[b].used.push(city.buildings[a]); } });
    return city;
  }
  function build(data, tall) {
    const cities = CITIES.map(([l]) => layCity(l, data[l])), [a, b, c] = cities, side = Math.max(b.r, c.r);
    if (tall) { b.x = -(b.r + 40); c.x = c.r + 40; b.z = c.z = a.r + side + 30; } else { b.x = c.x = a.r + side + 90; b.z = -(b.r + 13); c.z = c.r + 13; }
    const all = [], roads = [];
    for (const city of cities) for (const p of city.buildings) { p.x += city.x; p.z += city.z; p.id = all.length; all.push(p); }
    for (const p of all) for (const q of p.uses) roads.push([p, q]);
    const byRank = [...all].sort((p, q) => p.i - q.i || p.id - q.id), byUse = all.filter((p) => p.used.length).sort((p, q) => q.used.length - p.used.length || p.i - q.i);
    return { cities, all, roads, byRank, byUse, box: tall ? [-a.r, a.r, -a.r, a.r + 30 + side * 2] : [-a.r, a.r + 90 + side * 2, -a.r, a.r] };
  }
  const STEP = { lines: 0.9, used: 2 }, RISE = { lines: (p) => 0.15 + 0.9 * Math.log10(1 + (p.lines || 0)), used: (p) => 0.15 + p.used.length / 5 };      // a band up the wall is one STEP

  // ---------- the camera: a point it looks at, how much ground it sees there, where it faces, and its lens ----------
  let only = null;                               // what stays lit, when only some kinds are wanted
  const VIEWS = { map: { pitch: Math.PI / 2, fov: 0.05 }, fly: { pitch: 0.6, fov: 0.8 }, walk: { pitch: 0, fov: 1.05, span: 0.01, y: 0.7 } };
  let view = "map", cam = { x: 0, y: 0, z: 0, span: 300, yaw: 0, ...VIEWS.map }, W = 1, H = 1, P = null, moving = null, picked = null, near = new Set(), over = null, height = "lines", roadsOn = true, focus = "";
  function aim() {
    const { yaw, pitch, fov } = cam, dist = cam.span / (2 * Math.tan(fov / 2)), sy = Math.sin(yaw), cy = Math.cos(yaw), sp = Math.sin(pitch), cp = Math.cos(pitch);
    const f = [sy * cp, -sp, -cy * cp], r = [cy, 0, sy], u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
    const e = [cam.x - f[0] * dist, cam.y - f[1] * dist, cam.z - f[2] * dist], k = 1 / Math.tan(fov / 2), a = W / H, n = Math.max(0.03, dist * 0.004, dist - 420), far = dist + 900, dot = (v) => v[0] * e[0] + v[1] * e[1] + v[2] * e[2];
    const A = (far + n) / (n - far), B = 2 * far * n / (n - far);
    P = { f, r, u, e, k, a, dist, fov, near: n, far, m: new Float32Array([r[0] * k / a, u[0] * k, -f[0] * A, f[0], r[1] * k / a, u[1] * k, -f[1] * A, f[1], r[2] * k / a, u[2] * k, -f[2] * A, f[2], -dot(r) * k / a, -dot(u) * k, dot(f) * A + B, -dot(f)]) };
  }
  // where a point lands on the screen: [x, y, pixels for one unit at that distance]
  function project(x, y, z) {
    const { e, f, r, u, k } = P, dx = x - e[0], dy = y - e[1], dz = z - e[2], w = dx * f[0] + dy * f[1] + dz * f[2]; if (w < 0.05) return null;
    const s = k * H / 2 / w; return [W / 2 + (dx * r[0] + dy * r[1] + dz * r[2]) * s, H / 2 - (dx * u[0] + dy * u[1] + dz * u[2]) * s, s, w];
  }
  function ray(px, py) { const { f, r, u, k, a } = P, x = (px / W * 2 - 1) * a / k, y = (1 - py / H * 2) / k; return [0, 1, 2].map((i) => f[i] + r[i] * x + u[i] * y); }
  function ground(px, py) { const d = ray(px, py); if (d[1] > -0.02) return null; const t = -P.e[1] / d[1]; return t > 0 && t < P.dist * 8 + 60 ? [P.e[0] + d[0] * t, P.e[2] + d[2] * t] : null; }
  function hit(px, py) {
    const d = ray(px, py), e = P.e, ix = 1 / (d[0] || 1e-9), iy = 1 / (d[1] || 1e-9), iz = 1 / (d[2] || 1e-9); let best = null, bt = Infinity;
    for (const p of world.all) {
      if (p.gone) continue;
      let a = (p.x - HALF - e[0]) * ix, b = (p.x + HALF - e[0]) * ix, lo = Math.min(a, b), hi = Math.max(a, b);
      a = (p.z - HALF - e[2]) * iz; b = (p.z + HALF - e[2]) * iz; lo = Math.max(lo, Math.min(a, b)); hi = Math.min(hi, Math.max(a, b)); if (hi < lo || hi < 0 || lo > bt) continue;
      a = -e[1] * iy; b = (p.h - e[1]) * iy; lo = Math.max(lo, Math.min(a, b)); hi = Math.min(hi, Math.max(a, b));
      if (hi >= lo && lo > 0 && lo < bt) { bt = lo; best = p; }
    }
    return best;
  }
  function lotAt(x, z) {
    for (const c of world.cities) {
      const px = x - c.x + 0.5, pz = z - c.z + 0.5; if (px * px + pz * pz > (c.r + 3) ** 2) continue;
      const bx = Math.floor(px / LANE), bz = Math.floor(pz / BLOCK), i = Math.floor(px - bx * LANE), j = Math.floor(pz - bz * BLOCK);
      return i < 2 && j < 10 ? c.lots.get((bx * 2 + i) + "," + (bz * 10 + j)) : undefined;
    }
  }
  function around(x, z, r) {
    const some = []; for (const c of world.cities) {
      const px = x - c.x, pz = z - c.z; if (Math.hypot(px, pz) > c.r + r + 1) continue;
      for (let i = Math.floor((px - r) / LANE) * 2; i <= Math.floor((px + r) / LANE) * 2 + 1; i++) for (let j = Math.floor((pz - r) / BLOCK) * 10; j <= Math.floor((pz + r) / BLOCK) * 10 + 9; j++) { const p = c.lots.get(i + "," + j); if (p && Math.abs(p.x - x) <= r && Math.abs(p.z - z) <= r) some.push(p); }
    }
    return some;
  }
  const inside = (x, z, room = 0.08) => { for (const [a, b] of [[0, 0], [room, 0], [-room, 0], [0, room], [0, -room]]) { const p = lotAt(x + a, z + b); if (p && !p.gone && Math.abs(x + a - p.x) < HALF && Math.abs(z + b - p.z) < HALF) return true; } return false; };
  // a name hangs on the wall that faces the street you're in
  const wall = (p) => { const d = P.e[0] - p.x; return view === "walk" && Math.abs(d) > HALF ? p.x + Math.sign(d) * HALF : p.x; };
  function hidden(p, y) { const [ex, ey, ez] = P.e, dx = wall(p) - ex, dy = y - ey, dz = p.z - ez, n = Math.ceil(Math.hypot(dx, dz) / 0.22); for (let i = 1; i < n; i++) { const t = i / n, x = ex + dx * t, z = ez + dz * t, q = lotAt(x, z); if (q === p) return false; if (q && !q.gone && Math.abs(x - q.x) < HALF && Math.abs(z - q.z) < HALF && ey + dy * t < q.h) return true; } return false; }

  // ---------- drawing ----------
  const BOX = `#version 300 es
    layout(location=0) in vec3 p; layout(location=1) in vec3 n; layout(location=2) in vec2 at; layout(location=3) in float h; layout(location=4) in vec4 c; layout(location=5) in float lit;
    uniform mat4 m; uniform float half_; uniform float dim; uniform vec3 eye; out vec3 col; out vec3 spot; out float y; out float top; out float far;
    void main() { vec3 w = vec3(at.x + p.x * half_, p.y * h, at.y + p.z * half_); gl_Position = m * vec4(w, 1.); y = w.y; top = n.y; far = distance(w, eye);
      if (lit > 3.5) gl_Position = vec4(2., 2., 2., 1.); vec3 base = lit > 1.5 ? mix(c.rgb, vec3(1.), .55) : c.rgb; float shade = n.y > .5 ? 1. : abs(n.x) > .5 ? .66 : .5;
      float k = lit < .5 ? dim : lit > 2.5 ? 1. : .9; col = base * shade * k; spot = vec3(p.xz, n.y > .5 && c.a > .5 ? k : 0.); }`;
  const BOX_F = `#version 300 es
    precision highp float; in vec3 col; in vec3 spot; in float y; in float top; in float far; uniform float step_; uniform float fog; out vec4 o;
    void main() { vec3 c = col; if (spot.z > 0. && max(abs(spot.x), abs(spot.y)) < .5) c = vec3(.95) * spot.z; if (top < .5) { float b = (y - .15) / step_, w = fwidth(b) * 1.2, d = abs(b - round(b)); if (b > .3) c *= mix(.45, 1., smoothstep(w * .5, w * .5 + max(w, .012), d) * step(w, .5) + step(.5, w)); c *= .72 + .28 * clamp(y / 1.5, 0., 1.); }
      o = vec4(mix(c, vec3(.027, .035, .039), 1. - exp(-far * fog)), 1.); }`;
  const FLAT = `#version 300 es
    layout(location=0) in vec2 at; layout(location=1) in vec4 c; uniform mat4 m; out vec4 col; void main() { gl_Position = m * vec4(at.x, 0., at.y, 1.); col = c; }`;
  const FLAT_F = `#version 300 es
    precision mediump float; in vec4 col; out vec4 o; void main() { o = col; }`;
  const ROAD = `#version 300 es
    layout(location=0) in vec3 a; layout(location=1) in vec3 b; layout(location=2) in float lit; uniform mat4 m; uniform vec2 px; uniform float lift; uniform float faint; out vec4 col;
    vec4 on(float t) { vec3 q = mix(a, b, t); q.y += lift * distance(a.xz, b.xz) * 4. * t * (1. - t); return m * vec4(q, 1.); }
    void main() { float t = float(gl_VertexID / 2) / 20., s = float(gl_VertexID % 2) * 2. - 1.; vec4 p = on(t), q = on(min(1., t + .02)), r = on(max(0., t - .02));
      vec2 d = (q.xy / max(q.w, .01) - r.xy / max(r.w, .01)) * px; d = length(d) > 0. ? normalize(d) : vec2(1., 0.); float w = lit > .5 ? 1.3 : .6;
      p.xy += vec2(-d.y, d.x) * s * w * 2. / px * p.w; gl_Position = lit > 2.5 ? vec4(2., 2., 2., 1.) : p; col = lit > 1.5 ? vec4(1., .62, .39, .95) : lit > .5 ? vec4(1., 1., 1., .95) : vec4(.62, .78, .72, faint); }`;
  function start(canvas) {
    gl = canvas.getContext("webgl2", { antialias: true, alpha: false, powerPreference: "high-performance" }); if (!gl) return false;
    const made = (type, text) => { const s = gl.createShader(type); gl.shaderSource(s, text); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s)); return s; };
    const program = (v, f) => { const p = gl.createProgram(); gl.attachShader(p, made(gl.VERTEX_SHADER, v)); gl.attachShader(p, made(gl.FRAGMENT_SHADER, f)); gl.linkProgram(p); const at = {}; return { p, u: (n) => at[n] === undefined ? (at[n] = gl.getUniformLocation(p, n)) : at[n] }; };
    const box = program(BOX, BOX_F), flat = program(FLAT, FLAT_F), road = program(ROAD, FLAT_F), n = world.all.length, vao = () => { const v = gl.createVertexArray(); gl.bindVertexArray(v); return v; };
    const put = (data, spec, stride, each, use = gl.STATIC_DRAW) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, use); for (const [at, size, type, norm, off] of spec) { gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, size, type, norm, stride, off); gl.vertexAttribDivisor(at, each); } return b; };
    const sides = [], face = (a, b, c, d, m) => { for (const v of [a, b, c, a, c, d]) sides.push(...v, ...m); };
    face([-1, 1, 1], [1, 1, 1], [1, 1, -1], [-1, 1, -1], [0, 1, 0]); face([-1, 0, 1], [1, 0, 1], [1, 1, 1], [-1, 1, 1], [0, 0, 1]); face([1, 0, -1], [-1, 0, -1], [-1, 1, -1], [1, 1, -1], [0, 0, -1]); face([1, 0, 1], [1, 0, -1], [1, 1, -1], [1, 1, 1], [1, 0, 0]); face([-1, 0, -1], [-1, 0, 1], [-1, 1, 1], [-1, 1, -1], [-1, 0, 0]);
    const F = gl.FLOAT, U = gl.UNSIGNED_BYTE, at = new Float32Array(n * 2), color = new Uint8Array(n * 4); world.all.forEach((p, i) => { at.set([p.x, p.z], i * 2); color.set([...rgb(COLORS[p.result]), p.proved ? 255 : 0], i * 4); });
    const boxes = vao(); put(new Float32Array(sides), [[0, 3, F, false, 0], [1, 3, F, false, 12]], 24, 0); put(at, [[2, 2, F, false, 0]], 0, 1); const tint = put(color, [[4, 4, U, true, 0]], 0, 1, gl.DYNAMIC_DRAW);
    const tall = put(new Float32Array(n), [[3, 1, F, false, 0]], 0, 1, gl.DYNAMIC_DRAW), lit = put(new Uint8Array(n), [[5, 1, U, false, 0]], 0, 1, gl.DYNAMIC_DRAW);
    // the ground of each city, tinted by slice
    const spots = [], tints = []; for (const c of world.cities) for (const s of c.slices) for (let a = s.from; a < s.to - 1e-6;) { const b = Math.min(s.to, a + 0.02), R = c.r + 0.8, t = [...rgb(COLORS[s.result]), 26]; spots.push(c.x, c.z, c.x + Math.sin(a) * R, c.z - Math.cos(a) * R, c.x + Math.sin(b) * R, c.z - Math.cos(b) * R); tints.push(...t, ...t, ...t); a = b; }
    const floor = vao(); put(new Float32Array(spots), [[0, 2, F, false, 0]], 0, 0); put(new Uint8Array(tints), [[1, 4, U, true, 0]], 0, 0);
    const ends = new Float32Array(world.roads.length * 6), lines = vao(), endsAt = put(ends, [[0, 3, F, false, 0], [1, 3, F, false, 12]], 24, 1, gl.DYNAMIC_DRAW), glow = put(new Uint8Array(world.roads.length), [[2, 1, U, false, 0]], 0, 1, gl.DYNAMIC_DRAW); const own = new Float32Array(800 * 6), ownLit = new Uint8Array(800), ownLines = vao(), ownAt = put(own, [[0, 3, F, false, 0], [1, 3, F, false, 12]], 24, 1, gl.DYNAMIC_DRAW), ownGlow = put(ownLit, [[2, 1, U, false, 0]], 0, 1, gl.DYNAMIC_DRAW); let owned = 0; gl.bindVertexArray(null);
    const send = (b, data) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); };
    draw = {
      heights() { send(tall, new Float32Array(world.all.map((p) => p.h))); world.roads.forEach(([a, b], i) => ends.set([a.x, a.h, a.z, b.x, b.h, b.z], i * 6)); send(endsAt, ends); if (deep) deep.heights(world.all, ends); },
      light() { const on = new Uint8Array(world.all.map((p) => p.gone ? 4 : p === picked ? 2 : p === over ? 3 : p.undated || only && !only(p) || picked && !near.has(p) ? 0 : 1)), links = new Uint8Array(world.roads.map(([a, b]) => a.gone || b.gone ? 3 : a === picked ? 1 : b === picked ? 2 : 0)); send(lit, on); send(glow, links); if (deep) deep.light(on, links); },
      colors() { world.all.forEach((p, i) => color.set([...rgb(p.unchecked ? UNKNOWN : COLORS[p.result]), p.proved && !p.unchecked ? 255 : 0], i * 4)); send(tint, color); if (deep) deep.colors(color); },
      lines(some) { owned = Math.min(800, some.length); for (let i = 0; i < owned; i++) { const [a, b, k] = some[i]; own.set([a.x, a.h, a.z, b.x, b.h, b.z], i * 6); ownLit[i] = k; } send(ownAt, own); send(ownGlow, ownLit); if (deep) deep.lines(own, ownLit, owned); },
      again() { deep.heights(world.all, ends); deep.colors(color); draw.light(); deep.lines(own, ownLit, owned); },
      frame() {
        gl.viewport(0, 0, canvas.width, canvas.height); gl.clearColor(0.027, 0.035, 0.039, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.useProgram(flat.p); gl.uniformMatrix4fv(flat.u("m"), false, P.m); gl.bindVertexArray(floor); gl.drawArrays(gl.TRIANGLES, 0, spots.length / 2);
        gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.useProgram(box.p); gl.uniformMatrix4fv(box.u("m"), false, P.m); gl.uniform1f(box.u("half_"), HALF); gl.uniform1f(box.u("dim"), view === "walk" ? 0.5 : 0.2); gl.uniform1f(box.u("step_"), STEP[height]); gl.uniform3fv(box.u("eye"), P.e); gl.uniform1f(box.u("fog"), 0.35 / (P.dist + 14) * clamp((cam.fov - 0.1) / 0.4, 0, 1)); gl.bindVertexArray(boxes); gl.drawArraysInstanced(gl.TRIANGLES, 0, 30, n);
        if ((world.roads.length || owned) && (roadsOn || picked)) { gl.disable(gl.CULL_FACE); gl.depthMask(false); if (cam.fov < 0.3) gl.disable(gl.DEPTH_TEST); gl.useProgram(road.p); gl.uniformMatrix4fv(road.u("m"), false, P.m); gl.uniform2f(road.u("px"), canvas.width, canvas.height); gl.uniform1f(road.u("lift"), 0.16); gl.uniform1f(road.u("faint"), faint()); gl.bindVertexArray(lines); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 42, world.roads.length); if (owned) { gl.bindVertexArray(ownLines); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 42, owned); } gl.depthMask(true); }
        gl.bindVertexArray(null);
      },
    };
    raise(); return true;
  }
  const faint = () => !roadsOn ? 0 : picked ? 0.03 : view === "walk" ? 0.12 : 0.17 * clamp(H / cam.span / 14, 0.12, 1) * (height === "used" ? 0.35 : 1);
  // what the screen on a building's wall says
  function sign(p) {
    const early = time.says(), unknown = early && p.unchecked, lang = p.city.lang;
    return { name: p.name, result: unknown ? "not checked by then" : says(lang, p.result), color: unknown ? UNKNOWN : COLORS[p.result],
             rows: early ? [TITLE[lang]] : [`${human(p.downloads)} downloads${lang === "rust" ? "" : " a month"}`, p.lines == null ? "" : `${num(p.lines)} line${p.lines === 1 ? "" : "s"} of code`, p.used.length ? `used by ${num(p.used.length)} here` : ""].filter(Boolean) };
  }
  // 3D and Walk get a drawing of their own
  function deepen() {
    if (fetched || !root) return; fetched = import("./world.js").then((m) => {
      if (!root || !draw) { fetched = null; return; } const canvas = el("canvas", "deep"); canvas.setAttribute("aria-hidden", "true"); root.canvas.after(canvas); engine = m;
      try {
        deep = m.createWorld({ canvas, count: world.all.length, roads: world.roads.length, own: 800, half: HALF, lane: LANE, block: BLOCK, around, sign, cities: world.cities.map((c) => ({ x: c.x, z: c.z, r: c.r, slices: c.slices.map((q) => ({ from: q.from, to: q.to, tint: rgb(COLORS[q.result]) })) })), lost: plain });
        walker = new m.Walker((x, z) => around(x, z, 1.2).filter((p) => !p.gone), HALF); VIEWS.walk.y = m.EYE; if (view === "walk" && !moving) { cam.y = m.EYE; walker.put(cam.x, cam.z); } deep.resize(root.canvas.width, root.canvas.height); draw.again(); again();
      } catch (e) { console.error(e); plain(); }
    }).catch((e) => { console.error(e); fetched = null; });
  }
  function plain() { const c = root && root.querySelector(".deep"); if (c) c.remove(); deep = walker = null; VIEWS.walk.y = 0.7; if (view === "walk") cam.y = 0.7; again(); }      // back to the plainer drawing
  function raise() { for (const p of world.all) p.h = RISE[height](p); draw.heights(); draw.light(); }

  // names, on a sheet of their own above the drawing
  function names(ctx, dpr) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H); ctx.textAlign = "center"; ctx.textBaseline = "middle"; const taken = [], ui = root.keepOut(), clear = (b) => ![...taken, ...ui].some((t) => b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1]);
    const say = (text, x, y, size, color, force, side = 0) => { ctx.font = `${size}px "Cascadia Code", Consolas, ui-monospace, monospace`; const w = ctx.measureText(text).width / 2 + 5; x += side * w; if (side) x = clamp(x, w + 2, Math.max(w + 2, W - w - 2)); const b = [x - w, y - size * 0.8, x + w, y + size * 0.8]; if (b[2] < 0 || b[0] > W || b[3] < 0 || b[1] > H || !force && !clear(b)) return false; taken.push(b); ctx.lineWidth = 4; ctx.lineJoin = "round"; ctx.strokeStyle = "rgba(7,9,10,.88)"; ctx.strokeText(text, x, y); ctx.fillStyle = color; ctx.fillText(text, x, y); return true; };
    time.draw(ctx, W, H, project);
    const walk = view === "walk", tag = (p, color, force) => { if (walk && deep && (deep.signed(p) || p !== picked && p !== over && hidden(p, Math.min(p.h, 1)))) return; const y = walk ? Math.min(p.h, 1) : p.h, q = project(wall(p), y, p.z); return q && say(p.name.length > 34 ? p.name.slice(0, 33) + "…" : p.name, q[0], q[1] - (walk ? 0 : 11), force ? 14 : walk ? clamp(q[2] * 0.09, 10, 22) : 12, color, force); };
    if (picked && !picked.gone) { tag(picked, "#fff", true); let k = 0; for (const [some, color] of [[picked.uses, USES], [picked.used, USED]]) for (const p of some) if (k < 40 && !p.gone && tag(p, color)) k++; }
    if (over && over !== picked) tag(over, "#fff", true);
    const order = height === "used" && !walk ? world.byUse : world.byRank;
    const { e, f } = P, K = P.k * H / 2, close = (p) => { const w = (p.x - e[0]) * f[0] + (p.h - e[1]) * f[1] + (p.z - e[2]) * f[2], s = K / w; return w > 0.05 && (walk ? w < 15 : s > 15 || (order === world.byUse ? p.used.length > 19 : p.i < 14) && s > (p.city.n > 5000 ? 2.6 : 5)); };
    if (!walk && !picked && order === world.byUse) for (const p of order.slice(0, 24)) if (p.used.length > 40 && close(p)) tag(p, "#eef5f0");
    const top = (c) => project(c.x, 0, c.z - c.r - 3);
    if (!walk) for (const c of world.cities) { const q = top(c); if (q && c.r * q[2] > 24) for (const size of [16, 14, 12]) { const w = size * 0.3 * (TITLE[c.lang].length + 2 + num(c.n).length) + 7; if (say(`${TITLE[c.lang]}  ${num(time.says() ? c.buildings.reduce((k, p) => k + !(p.gone || p.undated), 0) : c.n)}`, q[0] > 0 && q[0] < W ? clamp(q[0], w, Math.max(w, W - w)) : q[0], q[1] - 9, size, "#eef5f0")) break; }          // whole and on the screen, smaller where two would touch
    }
    if (!walk && !time.says()) for (const c of world.cities) {
      const q = top(c);
      if (q && c.r * q[2] > 90) for (const s of c.slices) for (const part of s.to - s.from > 1 ? [0.5, 0.35, 0.65, 0.2, 0.8] : [0.5]) { const a = mix(s.from, s.to, part), R = c.r + 1.5 + 14 / q[2], e = project(c.x + Math.sin(a) * R, 0, c.z - Math.cos(a) * R); if (e && e[0] > 0 && e[0] < W && say(`${says(c.lang, s.result)} ${num(s.n)}`, e[0], e[1], 12, COLORS[s.result] === "#6f8078" ? "#9aaba2" : COLORS[s.result], false, clamp((e[0] - q[0]) / (c.r * q[2]) * 1.4, -1, 1))) break; }
    }
    let shown = 0; const most = W < 600 ? 16 : 44;
    for (const p of order) {
      if (shown >= most) break; if (p.gone || only && !only(p) || picked && !near.has(p) && !walk || !close(p)) continue;
      const q = project(p.x, p.h, p.z); if (!q || q[0] < 0 || q[0] > W || q[1] < -200 || q[1] > H + 200) continue;
      if (walk && !deep && hidden(p, Math.min(p.h, 1))) continue;
      if (tag(p, "#c9d4cc")) shown++;
    }
  }

  // ---------- moving ----------
  let asked = false; const again = () => { if (!asked && root && root.isConnected) { asked = true; requestAnimationFrame(tick); } }; const held = new Set(); let before = 0;
  function tick(now) {
    asked = false; if (!root.isConnected || !draw) return; const dt = Math.min(0.05, (now - before) / 1000 || 0.016); before = now;
    if (moving) { const t = clamp((now - (moving.at ??= now)) / moving.ms, 0, 1), s = t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2, { a, b } = moving; for (const k of ["x", "z", "yaw", "pitch"]) cam[k] = mix(a[k], b[k], s); cam.y = mix(a.y, b.y, s) + Math.sin(Math.PI * s) * moving.hop; for (const k of ["span", "fov"]) cam[k] = Math.exp(mix(Math.log(a[k]), Math.log(b[k]), s)); if (t === 1) { cam = { ...b }; moving = null; if (walker && view === "walk") walker.put(cam.x, cam.z); } again(); }
    else if (walker && view === "walk") onFoot(now, dt);
    else if (held.size) { step(dt); again(); }
    aim(); const rich = deep && view !== "map"; root.classList.toggle("rich", !!rich);
    if (rich) deep.frame(P, { view, aspect: W / H, step: STEP[height], faint: faint(), dim: view === "walk" ? 0.5 : 0.2, still: calm.matches, now, tier10 }); else draw.frame();
    names(root.ctx, root.dpr);
  }
  // walking: the engine's walker moves in even steps, bumps into walls, and can jump
  let tier10 = false, tick10 = 0;
  function onFoot(now, dt) {
    const on = (...k) => k.some((x) => held.has(x)); cam.yaw += ((on("e", "arrowright") ? 1 : 0) - (on("q", "arrowleft") ? 1 : 0)) * dt * 1.7;
    if (Math.hypot(walker.x - cam.x, walker.z - cam.z) > 0.5) { walker.put(cam.x, cam.z); tier10 = true; }
    const w = walker.advance(now, { ahead: (on("w", "arrowup") ? 1 : 0) - (on("s", "arrowdown") ? 1 : 0), aside: (on("d") ? 1 : 0) - (on("a") ? 1 : 0), run: on("shift"), jump: on(" "), yaw: cam.yaw });
    tick10 += dt; tier10 = w.tier10 || tick10 > 0.12; if (tier10) tick10 = 0; cam.x = w.x; cam.z = w.z; cam.y = w.y + engine.EYE + (calm.matches ? 0 : Math.sin(walker.stride * 7) * 0.009); const [a, b, c, d] = world.box; if (cam.x < a - 10 || cam.x > b + 10 || cam.z < c - 10 || cam.z > d + 10) { hold(); walker.put(cam.x, cam.z); }
    if (!calm.matches || held.size || w.moving) again();                  // the street is never quite still
  }
  function step(dt) {
    const on = (...k) => k.some((x) => held.has(x)), turn = (on("e") ? 1 : 0) - (on("q") ? 1 : 0), ahead = (on("w", "arrowup") ? 1 : 0) - (on("s", "arrowdown") ? 1 : 0), aside = (on("d") || on("arrowright") && view !== "walk" ? 1 : 0) - (on("a") || on("arrowleft") && view !== "walk" ? 1 : 0), look = view === "walk" ? (on("arrowright") ? 1 : 0) - (on("arrowleft") ? 1 : 0) : 0;
    if (view !== "map") cam.yaw += (turn + look) * dt * 1.7; const v = (view === "walk" ? 3.4 : cam.span * 0.9) * (on("shift") ? 3 : 1) * dt, s = Math.sin(cam.yaw), c = Math.cos(cam.yaw); walkBy((s * ahead + c * aside) * v, (-c * ahead + s * aside) * v);
  }
  function walkBy(dx, dz) {
    if (view !== "walk") { cam.x += dx; cam.z += dz; return hold(); }
    const n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / 0.1)); for (let i = 0; i < n; i++) { if (!inside(cam.x + dx / n, cam.z)) cam.x += dx / n; if (!inside(cam.x, cam.z + dz / n)) cam.z += dz / n; } hold();
  }
  function hold() { const [a, b, c, d] = world.box; cam.x = clamp(cam.x, a - 10, b + 10); cam.z = clamp(cam.z, c - 10, d + 10); if (view !== "walk") cam.span = clamp(cam.span, 5, root.home * 1.5); }
  function go(to, quick) {
    const a = { ...cam }, b = { ...cam, ...to }; b.yaw = a.yaw + ((b.yaw - a.yaw + Math.PI) % TAU + TAU) % TAU - Math.PI; const far = Math.hypot(b.x - a.x, b.z - a.z);
    if (calm.matches || quick) { cam = b; moving = null; if (walker && view === "walk") walker.put(cam.x, cam.z); } else moving = { a, b, ms: clamp(500 + far * 6, 600, 1700), hop: view === "walk" && a.span < 1 && far > 3 ? Math.min(12, far * 0.22) : 0 }; again();
  }
  // in front of a building, in the street beside it, facing it
  function front(p) { const right = ((p.lot % 2) + 2) % 2, x = p.x + (right ? 1.95 : -1.95), z = p.z + 1.9, yaw = Math.atan2(p.x - x, -(p.z - z)); return { x, z, yaw, y: VIEWS.walk.y, pitch: -clamp(Math.atan2((deep ? Math.min(p.h * 0.55, 1.05) : p.h * 0.55) - VIEWS.walk.y, 2.7), 0, W > 760 ? 0.3 : 0.02), span: 0.01, fov: VIEWS.walk.fov }; }
  const nearest = () => { let best = null, d = Infinity; for (const p of world.all) { const k = (p.x - cam.x) ** 2 + (p.z - cam.z) ** 2; if (k < d) { d = k; best = p; } } return best; };
  function spanFor(w, h) { const pad = W > 900 ? 0.78 : 0.9; return Math.max(h / 0.82, w / (W / H) / pad); }
  function whole(c) {                         // all of it, or one city
    const [x0, x1, z0, z1] = c ? [c.x - c.r - 4, c.x + c.r + 4, c.z - c.r - 6, c.z + c.r + 4] : [world.box[0] - 8, world.box[1] + 8, world.box[2] - 14, world.box[3] + 10], span = spanFor(x1 - x0, z1 - z0);
    return { x: (x0 + x1) / 2 + (W > 900 ? span * W / H * 0.09 : 0), z: (z0 + z1) / 2 - span * 0.035, span: span * (view === "fly" && !c ? 1.12 : 1) };
  }
  function see(next, quick) {
    const from = view; view = next; held.clear(); if (next !== "map") deepen(); for (const b of root.views.children) { b.classList.toggle("on", b.dataset.v === next); b.setAttribute("aria-pressed", b.dataset.v === next); } root.dataset.view = next; root.hint();
    if (moving && next === "walk") cam = { ...moving.b }; const p = picked || nearest(), city = world.cities.find((c) => c.lang === focus); if (next === "walk") root.key.open = false;
    if (!picked && next !== "walk" && (!root.touched || focus)) return go({ ...VIEWS[next], y: 0, yaw: next === "map" ? 0 : 0.35, ...whole(city) }, quick);
    if (next === "walk") go(front(p), quick);
    else go({ ...VIEWS[next], y: 0, yaw: next === "map" ? 0 : from === "map" ? 0.35 : cam.yaw, span: from === "walk" ? (next === "map" ? 40 : 24) : cam.span * (next === "fly" ? 0.82 : 1 / 0.82) }, quick);
  }
  function visit(p, quick) { if (view === "walk") return go(front(p), quick); const kin = [...p.uses, ...p.used].slice(0, 60), r = Math.max(6, ...kin.map((q) => Math.hypot(q.x - p.x, q.z - p.z))); const span = clamp(r * (view === "fly" ? 1.7 : 2.2), 16, 90), low = W > 760 ? 0 : span * 0.13, yaw = view === "fly" ? cam.yaw : 0; go({ x: p.x - Math.sin(yaw) * low, z: p.z + Math.cos(yaw) * low, span }, quick); }

  // ---------- through time (time.js) ----------
  const byName = new Map(), findOne = (lang, name) => { if (!byName.size) for (const p of world.all) byName.set(p.city.lang + "/" + p.name, p); return byName.get(lang + "/" + name); };
  const time = makeTime(kit, {
    world: () => world, focus: () => focus, again, card, light: () => draw && draw.light(), here: () => picked ? mapOf(picked) : "#/map", open: (p) => open(p),
    find: (lang, name) => findOne(lang, name),
    recolor() { if (draw) { draw.colors(); draw.light(); } },
    lines(p, uses, used) { if (p !== picked || !draw) return; near = new Set([p, ...p.uses, ...p.used, ...uses, ...used]); draw.lines([...uses.map((q) => [p, q, 1]), ...used.map((q) => [q, p, 2])].filter(([a, b]) => !a.gone && !b.gone)); draw.light(); again(); },
  });

  // ---------- saved walks (walks.js) ----------
  const walks = makeWalks(kit, { find: (l, n) => findOne(l, n), card, view: () => view, see: (v) => { if (v !== view) see(v, true); }, month: () => new URLSearchParams(time.query()).get("month") || "", land: () => land(),
    open(p, month) { if (!p || month === undefined) return open(p); const to = mapOf(p) + (month ? "?month=" + month : ""); if (location.hash === to) choose(p); else location.hash = to; } });

  // ---------- the page ----------
  function choose(p, to = true) { if (draw) draw.lines([]); picked = p; near = new Set(p ? [p, ...p.uses, ...p.used] : []); if (draw) draw.light(); card(); if (p && to) visit(p); again(); }
  // one building after another: the flagged ones, or the outer tenth of each city
  let rim = false; const EDGE = 0.9, onEdge = (p) => Math.hypot(p.x - p.city.x, p.z - p.city.z) >= p.city.r * EDGE;
  const line = () => world.byRank.filter((p) => !p.gone && (!focus || p.city.lang === focus) && (!only || only(p)) && (!rim || onEdge(p))).sort((a, b) => world.cities.indexOf(a.city) - world.cities.indexOf(b.city) || (Math.atan2(a.x - a.city.x, a.city.z - a.z) + TAU) % TAU - (Math.atan2(b.x - b.city.x, b.city.z - b.z) + TAU) % TAU);
  function next(by) { const some = line(); if (!some.length) return; const i = some.indexOf(picked); open(some[i < 0 ? 0 : (i + by + some.length) % some.length]); }
  function stepper(box, p) {
    if (!only && !rim) return; const some = line(), i = some.indexOf(p), row = el("p", "stepper"), b = (t, by, says_) => { const x = el("button", null, t); x.type = "button"; x.setAttribute("aria-label", says_); x.addEventListener("click", () => next(by)); return x; }, off = el("button", null, "Stop"); off.type = "button";
    off.addEventListener("click", () => { rim = false; only = null; for (const x of root.bar.querySelectorAll(".road")) if (x.textContent === "Flagged only") { x.classList.remove("on"); x.setAttribute("aria-pressed", "false"); } draw.light(); card(); again(); });
    row.append(b("‹", -1, "The one before"), b("›", 1, "The next one"), off, el("span", "small", `${only ? "flagged" : ""}${only && rim ? ", " : ""}${rim ? "outskirts" : ""}${i < 0 ? "" : ` ${num(i + 1)} of ${num(some.length)}`}`)); box.append(row);
  }
  const open = (p) => { const to = (p ? mapOf(p) : "#/map") + time.query(); if (location.hash === to) choose(p); else location.hash = to; };
  function card() {
    const box = root.card, p = picked, key = (c) => { const i = el("i", "swatch"); i.style.background = c; return i; }, name = (q, n) => { const li = el("li"), b = el("button", null, q.name); b.type = "button"; b.addEventListener("click", () => open(q)); li.append(b); if (n) li.append(el("span", null, n)); return li; };
    root.classList.toggle("picked", !!p); box.replaceChildren(); if (walks.card(box, p) || !p && !box.children.length && time.card(box, null)) { root.classList.add("picked"); box.hidden = false; box.scrollTop = 0; return; }
    if (p) {
      const shut = el("button", "shut", "×"); shut.type = "button"; shut.setAttribute("aria-label", "Close"); shut.addEventListener("click", () => open(null));
      const early = time.says() && p.unchecked, res = el("p", "res " + (early ? "held" : p.result), early ? `Not checked by then. Today: ${says(p.city.lang, p.result)}` : says(p.city.lang, p.result)), page = link(pageOf(p), "Open its page"); page.className = "go"; stepper(box, p); box.append(shut, el("h2", null, p.name), res);
      if (p.proved) box.append(el("p", "small", `${p.city.lang === "python" ? "Quixote" : "Hail"} proved that this version can't reach outside itself on its own.`));
      box.append(el("p", "small", [`${human(p.downloads)} downloads${p.city.lang === "rust" ? "" : " a month"}`, p.lines == null ? "" : `${num(p.lines)} line${p.lines === 1 ? "" : "s"}`].filter(Boolean).join(" · ")), page);
      if (time.on) time.card(box, p); if (p.city.lang === "rust") { if (!time.on) box.append(el("p", "small", "We haven't collected which crates use each other yet.")); }
      else if (!time.says()) for (const [some, color, title, none] of [[p.uses, USES, "It uses", p.more ? "" : "It uses no other package."], [p.used, USED, "Used by", "None of the packages here use it."]]) {
        if (some.length) { const h = el("h3"), ul = el("ul"); h.append(key(color), `${title} ${num(some.length)}`); const all = [...some].sort((a, b) => b.used.length - a.used.length || a.i - b.i); ul.append(...all.slice(0, 40).map((q) => name(q))); if (all.length > 40) ul.append(el("li", "small", `and ${num(all.length - 40)} more`)); box.append(h, ul); } else if (none) box.append(el("p", "small", none));
        if (some === p.uses && p.more) box.append(el("p", "small", `It ${some.length ? "also " : ""}uses ${num(p.more)} that we haven't read yet.`));
      }
    } else for (const c of world.cities) {
      if (c.lang === "rust" || focus && focus !== c.lang) continue;
      const ul = el("ul"); ul.append(...[...c.buildings].sort((a, b) => b.used.length - a.used.length || a.i - b.i).slice(0, focus ? 12 : 5).map((q) => name(q, num(q.used.length)))); box.append(el("h3", null, `Most used by the other ${TITLE[c.lang]} packages`), ul);
    }
    box.hidden = !box.children.length; box.scrollTop = 0;
  }
  function frameUp() {
    root = el("div", "atlas"); const canvas = el("canvas", "scene"), sheet = el("canvas", "sheet"), bar = el("div", "a-bar"), views = el("div", "seg"), cities = el("div", "seg"), tip = el("p", "a-hint"), found = el("ul", "a-found"), pad = el("div", "a-pad"), key = el("details", "a-key"), zoom = el("div", "a-zoom");
    canvas.tabIndex = 0; canvas.setAttribute("role", "application"); canvas.setAttribute("aria-label", "Map of packages. Arrow keys move, plus and minus zoom. The Rust, Python and JavaScript tabs have the same packages as tables."); sheet.setAttribute("aria-hidden", "true");
    const press = (parent, text, run, data = {}) => { const b = el("button", null, text); b.type = "button"; Object.assign(b.dataset, data); b.addEventListener("click", () => run(b)); parent.append(b); return b; };
    views.setAttribute("role", "group"); views.setAttribute("aria-label", "View"); for (const [k, t] of [["map", "2D"], ["fly", "3D"], ["walk", "Walk"]]) press(views, t, () => see(k), { v: k });
    cities.setAttribute("role", "group"); cities.setAttribute("aria-label", "City"); for (const [k, t] of [["", "All"], ...CITIES]) press(cities, t, () => toCity(k), { c: k });
    const pick = el("select"), roads = el("button", "road on", "Links"); pick.setAttribute("aria-label", "What height shows"); for (const [k, t] of [["lines", "Height: lines of code"], ["used", "Height: how many use it"]]) { const o = el("option", null, t); o.value = k; pick.append(o); } pick.addEventListener("change", () => { height = pick.value; raise(); root.legend(); again(); });
    const flags = el("button", "road", "Flagged only"), edge = el("button", "road", "Outskirts"); flags.type = edge.type = "button"; flags.setAttribute("aria-pressed", "false"); edge.title = "The least downloaded packages, at the edge of each city. That says nothing about risk.";
    flags.addEventListener("click", () => { only = only ? null : (p) => p.result === "flagged"; flags.classList.toggle("on", !!only); flags.setAttribute("aria-pressed", !!only); draw.light(); again(); if (only) next(1); }); edge.addEventListener("click", () => { rim = true; next(1); });
    roads.type = "button"; roads.setAttribute("aria-pressed", "true"); roads.addEventListener("click", () => { roadsOn = !roadsOn; roads.classList.toggle("on", roadsOn); roads.setAttribute("aria-pressed", roadsOn); again(); });
    bar.append(views, cities, pick, roads, flags, edge); found.hidden = true; root.card = el("aside", "a-card"); root.card.setAttribute("aria-live", "polite"); const inKey = el("div"); key.append(el("summary", null, "How to read it"), inKey); key.open = innerWidth > 900;
    press(zoom, "+", () => zoomBy(0.6)).setAttribute("aria-label", "Zoom in"); press(zoom, "−", () => zoomBy(1.7)).setAttribute("aria-label", "Zoom out");
    for (const [k, t, says_] of [["w", "↑", "Walk forward"], ["q", "↺", "Turn left"], ["s", "↓", "Walk back"], ["e", "↻", "Turn right"]]) { const b = press(pad, t, () => {}); b.setAttribute("aria-label", says_); b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); held.add(k); again(); }); for (const off of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(off, () => held.delete(k)); b.addEventListener("contextmenu", (e) => e.preventDefault()); }
    root.append(canvas, sheet, bar, found, root.card, key, zoom, pad, tip); Object.assign(root, { bar, key, canvas, views, cities, found, ctx: sheet.getContext("2d"), dpr: 1 });
    root.hint = () => { const t = matchMedia("(pointer: coarse)").matches; tip.textContent = view === "walk" ? (t ? "Drag to look around. Use the arrows to walk." : "Drag to look around. Walk with W A S D or the arrow keys, Shift to run, Space to jump.") : t ? "Drag to move, pinch to zoom" + (view === "fly" ? ", twist to turn." : ".") : "Drag to move, scroll to zoom" + (view === "fly" ? ", right-drag to turn." : "."); };
    root.legend = () => { const p = (a, b) => { const e = el("p"); e.append(el("b", null, a), " " + b); return e; }, proved = world.all.some((q) => q.proved); inKey.replaceChildren(p("One building", "is one package, and its color is its result."), p("Nearer the middle", "means more downloads."), height === "lines" ? p("Taller in 3D", "means more lines of code. Each band up a wall is ten times as many.") : p("Taller in 3D", "means more packages here use it. Each band up a wall is ten packages."), p("A line", "joins two packages when one uses the other." + (time.on ? " For Rust, choose a crate to see its lines." : " Rust has none yet.")), ...(time.on ? [p("A white outline", "means people had pull requests merged in the repository behind it. Thicker means more people."), p("In an earlier month", "only what was out by then is drawn, and a color shows only if the check was done by then. Places and heights are today's.")] : []), ...(proved ? [p("A white square on a roof", "means Quixote or Hail proved it can't reach outside itself on its own.")] : [])); };
    root.keepOut = () => { const r = root.getBoundingClientRect(); return [bar, root.card, key, zoom, pad, tip, time.box].filter(Boolean).filter((e) => e.offsetParent).map((e) => { const b = e.getBoundingClientRect(); return [b.left - r.left - 4, b.top - r.top - 4, b.right - r.left + 4, b.bottom - r.top + 4]; }); };
    new ResizeObserver(() => fit()).observe(root); root.fit = () => { root.dpr = Math.min(2, devicePixelRatio || 1); W = Math.max(1, root.clientWidth); H = Math.max(1, root.clientHeight); for (const c of [canvas, sheet]) { c.width = Math.round(W * root.dpr); c.height = Math.round(H * root.dpr); } if (deep) deep.resize(canvas.width, canvas.height); };
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); draw = null; }); canvas.addEventListener("webglcontextrestored", () => { start(canvas); again(); });
    hands(canvas);
  }
  function fit() { if (!root.isConnected || !root.clientWidth || !world) return; const was = W / H; root.fit(); root.home = spanFor(world.box[1] - world.box[0] + 16, world.box[3] - world.box[2] + 24); if (!picked && !focus && view !== "walk" && Math.abs(was - W / H) > 0.02 && !root.touched) cam = { ...cam, ...whole() }; again(); }
  function toCity(k) { focus = k; for (const b of root.cities.children) { b.classList.toggle("on", b.dataset.c === k); b.setAttribute("aria-pressed", b.dataset.c === k); } const c = world.cities.find((x) => x.lang === k); if (picked) { history.pushState(null, "", "#/map" + time.query()); choose(null); } else card(); time.changed(); if (view === "walk") { if (c) return go(front(c.buildings[0])); return see("fly"), go({ ...VIEWS.fly, y: 0, ...whole() }); } go(whole(c)); }
  function zoomBy(k, px = W / 2, py = H / 2) { if (view === "walk") return walkBy(Math.sin(cam.yaw) * (k < 1 ? 1 : -1), -Math.cos(cam.yaw) * (k < 1 ? 1 : -1)), again(); moving = null; root.touched = true; aim(); const a = ground(px, py); cam.span *= k; hold(); aim(); const b = ground(px, py); if (a && b) { cam.x += a[0] - b[0]; cam.z += a[1] - b[1]; } hold(); again(); }

  function hands(canvas) {
    const down = new Map(); let far = 0, pinch = null, hover = 0; const here = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    const turn = (dx, dy, k) => { cam.yaw += dx * k; cam.pitch = view === "walk" ? clamp(cam.pitch + dy * k, -1.3, 1) : clamp(cam.pitch + dy * k, 0.12, 1.45); };
    const pan = (a, b) => { aim(); const p = ground(...a), q = ground(...b); if (p && q) { cam.x += p[0] - q[0]; cam.z += p[1] - q[1]; hold(); } };
    canvas.addEventListener("pointerdown", (e) => { canvas.setPointerCapture(e.pointerId); down.set(e.pointerId, here(e)); if (down.size === 1) far = 0; pinch = null; moving = null; canvas.focus({ preventScroll: true }); root.found.hidden = true; });
    canvas.addEventListener("pointermove", (e) => {
      const at = here(e), was = down.get(e.pointerId);
      if (!was) { if (e.pointerType === "mouse" && !hover) hover = requestAnimationFrame(() => { hover = 0; if (!draw || moving) return; aim(); const p = hit(...at); if (p !== over) { over = p; canvas.style.cursor = p ? "pointer" : ""; draw.light(); again(); } }); return; }
      far += Math.hypot(at[0] - was[0], at[1] - was[1]); root.touched = true;
      if (down.size === 1) { if (view === "walk") turn(was[0] - at[0], was[1] - at[1], -0.004 * -1); else if (e.buttons === 2 || e.ctrlKey || e.shiftKey) { if (view === "fly") turn(at[0] - was[0], at[1] - was[1], 0.006); } else pan(was, at); down.set(e.pointerId, at); }
      else if (down.size === 2) {
        down.set(e.pointerId, at); const [a, b] = [...down.values()], next = { mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], gap: Math.max(20, Math.hypot(a[0] - b[0], a[1] - b[1])), turn: Math.atan2(b[1] - a[1], b[0] - a[0]) };
        if (pinch && view !== "walk") { zoomBy(pinch.gap / next.gap, ...next.mid); pan(pinch.mid, next.mid); if (view === "fly") cam.yaw -= ((next.turn - pinch.turn + Math.PI) % TAU + TAU) % TAU - Math.PI; } pinch = next;
      }
      again();
    });
    const up = (e) => { if (!down.delete(e.pointerId)) return; pinch = null; if (e.type === "pointerup" && far < 6 && !down.size && e.button === 0 && draw) { aim(); const p = hit(...here(e)); if (p) open(p); else if (picked) open(null); } };
    canvas.addEventListener("pointerup", up); canvas.addEventListener("pointercancel", up); canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    canvas.addEventListener("pointerleave", () => { if (over && draw) { over = null; draw.light(); again(); } });
    canvas.addEventListener("wheel", (e) => { e.preventDefault(); zoomBy(Math.exp(clamp(e.deltaY * (e.deltaMode ? 30 : 1), -240, 240) * 0.0022), ...here(e)); }, { passive: false });
    const KEYS = new Set(["w", "a", "s", "d", "q", "e", "shift", "arrowup", "arrowdown", "arrowleft", "arrowright", " "]);
    addEventListener("keydown", (e) => { if (!root.isConnected || !draw || e.ctrlKey || e.metaKey || e.altKey || e.key === " " && (view !== "walk" || e.target.tagName === "BUTTON") || /^(INPUT|SELECT|TEXTAREA|SUMMARY)$/.test(e.target.tagName)) return; const k = e.key.toLowerCase(); if (k === "escape" && picked) return open(null); if (k === "+" || k === "=") return zoomBy(0.7); if (k === "-") return zoomBy(1.45); if (KEYS.has(k)) { if (k !== "shift") { e.preventDefault(); moving = null; root.touched = true; } held.add(k); again(); } });
    addEventListener("keyup", (e) => held.delete(e.key.toLowerCase())); addEventListener("blur", () => held.clear());
  }

  // ---------- the search box ----------
  function match(q) {
    const flat = (s) => s.toLowerCase().replace(/[-_.]+/g, "-"), want = flat(q), first = [], then = [], rest = []; if (!want) return [];
    for (const p of world.byRank) { const n = flat(p.name); if (n === want) first.push(p); else if (n.startsWith(want)) then.length < 9 && then.push(p); else if (rest.length < 9 && n.includes(want)) rest.push(p); }
    return [...first, ...then, ...rest].slice(0, 9);
  }
  function search(q, enter) {
    if (!world || !root) return; const some = match(q), ul = root.found; if (enter && some.length) { ul.hidden = true; return open(some[0]); }
    ul.replaceChildren(...some.map((p) => { const li = el("li"), b = el("button", null, p.name); b.type = "button"; b.append(el("span", "res " + p.result, TITLE[p.city.lang])); b.addEventListener("click", () => { ul.hidden = true; open(p); }); li.append(b); return li; })); if (!some.length && q) ul.append(el("li", "small", "Not on the map.")); ul.hidden = !q;
  }

  function land() {
    const [path, query = ""] = wanted.split("?"), m = path.match(/^(rust|python|javascript)\/(.+)$/), c = m && world.cities.find((x) => x.lang === m[1]); let name = m ? m[2] : ""; try { name = name.split("/").map(decodeURIComponent).join("/"); } catch (e) { name = ""; }
    const p = c && c.buildings.find((b) => b.name === name); if (p !== (picked || undefined)) choose(p || null); time.land(query); walks.land(query); document.title = (p ? p.name + " · Map" : "Map") + " · Rattle 5"; again();
  }
  async function show(rest) {
    wanted = rest; if (book.dataset.view !== "map" || !book.contains(root)) { book.dataset.view = "map"; book.replaceChildren(root || el("div", "b-note", "Drawing the map…")); }
    if (world) { fit(); return land(); }
    try { loading = loading || fetch("api/map").then((r) => { if (!r.ok) throw 0; return r.json(); }); const data = await loading; if (world) return; const tall = innerWidth < innerHeight * 0.9; world = build(data, tall); } catch (e) { loading = null; if (book.dataset.view === "map") book.replaceChildren(trouble()); return; }
    frameUp(); if (book.dataset.view === "map") book.replaceChildren(root);
    let ok = false; try { ok = start(root.canvas); } catch (e) { console.error(e); }
    if (!ok) { world = null; root = null; loading = null; if (book.dataset.view === "map") book.replaceChildren(el("div", "b-note", "Your browser can't draw the map. The Rust, Python and JavaScript tabs have the same packages as tables.")); return; }
    root.fit(); fit(); cam = { ...cam, ...whole() }; see("map", true); root.legend(); root.cities.children[0].classList.add("on"); card(); if (book.dataset.view === "map") land(); time.start(root, root.bar, wanted.split("?")[1] || ""); walks.start(root.bar);
  }
  return { show, search, stop() { held.clear(); time.stop(); walks.stop(); } };
}
