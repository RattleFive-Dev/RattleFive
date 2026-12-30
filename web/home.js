// The front page: one long rattlesnake, from its head under the menu to its rattle at the bottom. Every scale is one real
// package, written in its own name. Scrolling moves the scan line down the body; the scan's log lights the scale it's at.
(() => {
  const $ = (id) => document.getElementById(id), still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // ---------- the snake's outline: z runs down the body, t is how far behind the snout ----------
  const shape = (() => {
    const TAU = Math.PI * 2, NOSE = 4.4, W = [[0, 0], [.03, .16], [.09, .28], [.2, .375], [.45, .46], [.75, .585], [1.1, .80], [1.5, 1.04], [1.8, 1.12], [2.05, 1.05], [2.4, .78], [2.75, .60], [3.1, .59], [3.45, .735], [3.85, .872], [4.4, .875], [5, .875]];
    const sway = (z) => .4 * Math.sin(z * TAU / 5.25), slope = (z) => .4 * TAU / 5.25 * Math.cos(z * TAU / 5.25), x2 = sway(-2), s2 = slope(-2);
    // half as wide as the head is at t: a smooth curve through the points
    const wide = (t) => {
      if (t <= 0) return 0; if (t >= 4.4) return .875; let i = 0; while (t > W[i + 1][0]) i++;
      const m = (k) => k <= 0 ? 6 : (W[k + 1][1] - W[k - 1][1]) / (W[k + 1][0] - W[k - 1][0]), [a, p] = W[i], [b, q] = W[i + 1], h = b - a, u = (t - a) / h;
      return (2 * u ** 3 - 3 * u * u + 1) * p + (u ** 3 - 2 * u * u + u) * h * m(i) + (3 * u * u - 2 * u ** 3) * q + (u ** 3 - u * u) * h * m(i + 1);
    };
    // z is counted from where the head's drawing ends and the body's begins
    const mid = (z) => z > -2 ? sway(z) : x2 + s2 * (z + 2), lean = (z) => z > -2 ? slope(z) : s2;
    const seg = (a, t, a0, t0, a1, t1) => { const u = Math.max(0, Math.min(1, ((a - a0) * (a1 - a0) + (t - t0) * (t1 - t0)) / ((a1 - a0) ** 2 + (t1 - t0) ** 2))); return Math.hypot(a - a0 - u * (a1 - a0), t - t0 - u * (t1 - t0)); };
    // the head's markings: 0 on the pale lines, more the darker it gets; a is the angle round the body, 0 on the back
    const mark = (a, t) => { a = Math.abs(a); return Math.min(seg(a, t, .45, .45, .55, 1.0), seg(a, t, .55, 1.0, .85, 2.0), seg(a, t, .85, 2.0, .35, 2.7), t < .36 ? .06 : 9); };
    const EYE = { t: .84, u: .455, r: .15 };
    return { TAU, NOSE, wide, mid, lean, mark, EYE };
  })();

  // ---------- the scales ----------
  const KINDS = ["verified", "passed", "waiting", "turned_down", "held", "flagged"], LEVELS = 12;
  const RGB = { verified: [125, 240, 172], passed: [66, 190, 128], waiting: [44, 142, 100], turned_down: [190, 226, 96], held: [48, 112, 80], flagged: [255, 92, 118] };
  const FILL = { verified: .50, passed: .40, waiting: .40, turned_down: .40, held: .17, flagged: .56 };
  const SAY = { verified: "verified", passed: "passed, not counted", waiting: "waiting for Rattle", turned_down: "turned down", held: "not ready for Rattle", flagged: "flagged by our scan" };
  const num = (n) => n == null ? "–" : Number(n).toLocaleString("en-US"), big = (n) => n >= 1e9 ? (n / 1e9).toFixed(2) + " billion" : n >= 1e6 ? (n / 1e6).toFixed(1) + " million" : num(n);
  const home = $("home"), serpent = $("serpent"), ground = $("ground"), cv = $("glyphs"), scan = $("scan"), readout = $("readout"), open = $("readopen"), idle = readout.textContent, AROUND = 26, P = .105;
  let data = null, W = 0, H = 0, dpr = 1, cw, ch, cols, rows, cells = null, of, light, at, shade, pw, ph, shown, head, speed, atlas, clock = 0, only = null, over = null, asleep;

  function layout(w, h) {                                    // the body's drawing repeats, so it's stretched a little to fit a whole number of times
    const k = w / 2.9, top = 5.25 * k, n = Math.max(1, Math.round((h - top) / top)), sy = (h - top) / (n * top), odd = n % 2;
    return { k, top, sy, odd, start: 10.5 - 5.25 * n };
  }
  // a point on the page -> which scale it is on, how near its edge, and how much light it gets
  function where(L, m, x, y, q) {
    const u = x / L.k - 1.45, zr = y < L.top ? (y - L.top) / L.k : (y - L.top) / (L.k * L.sy); let z = zr, sa = 0;
    if (zr < -shape.NOSE - .4) return false;
    for (let i = 0; i < 8; i++) {
      const d = shape.lean(z), n = Math.hypot(1, d), R = shape.wide(z + shape.NOSE); if (!R) { sa = 9; z += .05; continue; }
      sa = (shape.mid(z) - u) * n / R; if (Math.abs(sa) > 1.6 && i > 3) return false; z = zr - d / n * Math.max(-1, Math.min(1, sa)) * R;
    }
    if (sa <= -.985 || sa >= .985 || z + shape.NOSE < .015) return false;
    if (z < -2.5) for (const side of [-1, 1]) { const E = shape.EYE, ez = E.t - shape.NOSE, d = shape.lean(ez), n = Math.hypot(1, d); if (Math.hypot(u - shape.mid(ez) - side * E.u / n, zr - ez + side * E.u * d / n) < E.r * 1.1) return false; }
    const a = Math.asin(sa), X = a / shape.TAU * AROUND / m, Y = (z + L.start) / P / 2 / m, A = (X + Y) / 2, B = (X - Y) / 2, i = Math.floor(A), j = Math.floor(B), fa = A - i, fb = B - j;
    q.i = i; q.j = j; q.edge = Math.min(fa, 1 - fa, fb, 1 - fb); q.lit = Math.max(.25, Math.cos(a - .35)); return true;
  }
  // how far a scale is from the bright lines of the pattern: the verified ones go there
  function dark(L, i, j, m) {
    const a = (i + j + 1) * m / AROUND * shape.TAU, Y = (i - j) * m, t = Y * 2 * P - L.start + shape.NOSE;
    if (t < 2.9) return Math.min(.5, shape.mark(a, t) * .7);
    const d = Math.abs(a - .12) / 1.45 + Math.abs((((Y * P / 1.75) % 1) + 1) % 1 * 2 - 1); return Math.abs(d - .82) + (d < .5 ? .3 : 0);
  }

  function build() {
    W = serpent.clientWidth; H = serpent.clientHeight; if (!data || !W || !H) return;
    const L = layout(W, H), small = W < 200, m = small ? 2 : 1, q = {}, ids = new Map(), px = small ? 1 : 2;
    serpent.style.setProperty("--top", L.top + "px"); serpent.style.setProperty("--tile", 2 * L.top * L.sy + "px"); serpent.dataset.odd = L.odd;
    dpr = Math.min(2, devicePixelRatio || 1); cw = small ? 5 : 7; ch = small ? 8 : 11; cols = Math.ceil(W / cw); rows = Math.ceil(H / ch);
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cells = [];
    const cell = (i, j) => { const k = i * 4096 + j; let c = ids.get(k); if (c === undefined) { c = cells.length; ids.set(k, c); cells.push({ dark: dark(L, i, j, m), x0: 1e9, y0: 1e9, y1: 0, n: 0, hot: 0, run: Math.random() * 40 }); } return c; };
    pw = Math.ceil(W / px); ph = Math.ceil(H / px); at = new Int32Array(pw * ph).fill(-1); shade = new Float32Array(pw * ph);
    for (let r = 0; r < ph; r++) for (let c = 0; c < pw; c++) if (where(L, m, (c + .5) * px, (r + .5) * px, q)) { const p = r * pw + c, id = cell(q.i, q.j); cells[id].n++; at[p] = q.edge < (small ? .072 : .055) ? -2 - id : id;       // the thin gap round a scale is below zero, and still says whose it is
      shade[p] = q.lit * (.82 + .5 * Math.min(.36, q.edge)); }
    of = new Int32Array(cols * rows).fill(-1); light = new Float32Array(cols * rows); shown = new Int32Array(cols * rows).fill(-1);
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) if (where(L, m, (c + .5) * cw, (r + .5) * ch, q) && q.edge > (small ? .05 : .085)) { const id = cell(q.i, q.j), e = cells[id]; of[r * cols + c] = id; light[r * cols + c] = q.lit; e.x0 = Math.min(e.x0, c); e.y0 = Math.min(e.y0, r); e.y1 = Math.max(e.y1, r); }
    // hand out the packages: the same mix as the whole registry, verified ones along the bright lines, no package twice
    const N = cells.length, total = KINDS.reduce((s, k) => s + data.counts[k], 0) || 1, list = []; let given = 0;
    const flagged = data.scales.flagged.slice(0, Math.ceil(N * data.counts.flagged / total));
    for (const k of KINDS.slice(0, 5)) for (const s of data.scales[k].slice(0, k === "held" ? Math.max(0, N - list.length - flagged.length) : Math.round(N * data.counts[k] / total))) list.push([k, s]);
    flagged.forEach((s, i) => list.splice(Math.floor(list.length * (.32 + .6 * i / flagged.length)), 0, ["flagged", s]));
    cells.slice().sort((a, b) => a.dark - b.dark).forEach((c, i) => { if (list[i]) { c.k = list[i][0]; [c.name, c.lines, c.downloads] = list[i][1]; given++; } else { c.k = "held"; c.name = ""; } });
    $("mix").textContent = `The snake shows ${num(given)} of the ${num(total)} packages we've read: the most downloaded of each result, in the same mix as all of them.`;
    atlas = document.createElement("canvas"); atlas.width = Math.ceil(95 * cw * dpr); atlas.height = Math.ceil(KINDS.length * LEVELS * ch * dpr);
    const g = atlas.getContext("2d"); g.scale(dpr, dpr); g.font = `600 ${small ? 7.5 : 11}px "Cascadia Code", Consolas, monospace`; g.textAlign = "center"; g.textBaseline = "middle";
    KINDS.forEach((k, a) => { for (let l = 0; l < LEVELS; l++) { const t = (l + 1) / LEVELS, w = l === LEVELS - 1 ? .75 : 0; g.fillStyle = `rgb(${RGB[k].map((v, i) => Math.round((5 + (v - 5) * t) * (1 - w) + [225, 255, 235][i] * w)).join()})`; for (let i = 0; i < 95; i++) g.fillText(String.fromCharCode(33 + i), (i + .5) * cw, (a * LEVELS + l + .55) * ch); } });
    head = Array.from({ length: cols }, () => Math.random() * 70); speed = Array.from({ length: cols }, () => 8 + Math.random() * 14); over = null; paint(); draw(0); move();
  }

  function paint() {
    ground.width = pw; ground.height = ph; const g = ground.getContext("2d"), im = g.createImageData(pw, ph), d = im.data;
    for (let p = 0; p < at.length; p++) { const id = at[p]; if (id === -1) continue; const q = p * 4; d[q + 3] = 255; if (id < -1) { d[q] = 5; d[q + 1] = 8; d[q + 2] = 7; continue; } const c = cells[id], f = only && only !== c.k ? .045 : FILL[c.k] * shade[p]; for (let i = 0; i < 3; i++) d[q + i] = 4 + RGB[c.k][i] * f; }
    g.putImageData(im, 0, 0);
  }

  function draw(dt) {
    const top = cv.getBoundingClientRect().top, r0 = Math.max(0, Math.floor(-top / ch) - 2), r1 = Math.min(rows, Math.ceil((innerHeight - top) / ch) + 2); if (r1 <= r0) return;
    const g = cv.getContext("2d"), w = cw * dpr, h = ch * dpr, SPAN = 70; clock += dt;
    for (let c = 0; c < cols; c++) {
      if (!still) head[c] = (head[c] + speed[c] * dt) % SPAN;
      for (let r = r0; r < r1; r++) {
        const p = r * cols + c, id = of[p]; if (id < 0) continue; const e = cells[id], back = ((head[c] - r) % SPAN + SPAN) % SPAN, name = e.now || e.name; let v = e.k === "held" ? .48 : .86;
        if (back < 13) v += back < 1 ? .55 : .3 * (1 - back / 13); v *= .35 + .65 * light[p]; if (e.hot > 0) v = 1.1; if (only && only !== e.k) v *= .3; if (id === over) v = 1.1;
        const s = e.k === "held" ? 0 : Math.floor(clock * 1.6 + e.run), k = name ? name.charCodeAt((c - e.x0 + (r - e.y0) * 6 + s) % name.length) - 33 : -1;
        const row = KINDS.indexOf(e.k) * LEVELS + Math.max(0, Math.min(LEVELS - 1, Math.round(v * (LEVELS - 1)))), key = k < 0 || k > 94 ? -2 : row * 95 + k; if (shown[p] === key) continue;   // only what changed
        const x = Math.round(c * w), y = Math.round(r * h), ww = Math.round((c + 1) * w) - x, hh = Math.round((r + 1) * h) - y; if (shown[p] !== -1) g.clearRect(x, y, ww, hh); shown[p] = key; if (key >= 0) g.drawImage(atlas, k * w, row * h, w, h, x, y, ww, hh);
      }
    }
  }

  // ---------- picking a scale ----------
  const page = (c) => "#/crate/" + encodeURIComponent(c.name);
  function tell(c, say) {
    const real = c && c.name && !say; readout.textContent = !c ? idle : say ? `${c.now}: ${say}` : c.name ? `${c.name}: ${SAY[c.k]}` + (c.lines != null ? `. ${num(c.lines)} line${c.lines === 1 ? "" : "s"}, ${big(c.downloads ?? 0)} downloads` : "") : idle;
    readout.parentNode.style.setProperty("--k", `rgb(${RGB[c ? c.k : "verified"]})`); open.hidden = !real; if (real) open.href = page(c);
  }
  const find = (x, y) => { if (!cells) return null; const id = at[Math.floor(y * ph / H) * pw + Math.floor(x * pw / W)]; return id >= 0 ? id : id < -1 ? -2 - id : null; };
  const point = (e) => { const r = cv.getBoundingClientRect(), id = find(e.clientX - r.left, e.clientY - r.top); cv.style.cursor = id === null ? "" : "pointer"; if (id === null) return null; over = id; tell(cells[id]); if (still) draw(0); clearTimeout(asleep); if (e.pointerType === "touch") asleep = setTimeout(leave, 8000); return cells[id]; };
  const leave = () => { over = null; tell(null); };
  cv.addEventListener("pointermove", point); cv.addEventListener("pointerdown", point); cv.addEventListener("pointerleave", (e) => { if (e.pointerType !== "touch") leave(); });
  cv.addEventListener("click", (e) => { const c = point(e); if (c && c.name && e.pointerType !== "touch") location.hash = page(c); });          // a finger picks first; the link beside the name opens it
  const buttons = [...document.querySelectorAll("[data-only]")]; buttons.forEach((b) => b.addEventListener("click", () => { only = only === b.dataset.only ? null : b.dataset.only; buttons.forEach((o) => o.setAttribute("aria-pressed", o.dataset.only === only)); if (cells) { paint(); draw(0); } }));
  // the package that the scan is at borrows a scale in view for a moment, and lights it
  addEventListener("r5:reading", (e) => {
    if (!cells || home.hidden || only && only !== "held") return; const top = cv.getBoundingClientRect().top, low = Math.max(0, -top) / ch, end = (Math.min(innerHeight, scan.getBoundingClientRect().top) - top) / ch;
    const some = cells.filter((c) => c.k === "held" && !c.now && c.n > 60 && c.y0 > low + 2 && c.y1 < end - 2); if (!some.length) return; const c = some[Math.floor(Math.random() * some.length)]; c.now = e.detail.name; c.hot = 2.4; if (over === null) tell(c, e.detail.say); if (still) draw(0);
  });

  // ---------- the scan line, and the rattle ----------
  const STEPS = ["We read the source for signs of malware. Nothing in it is ever run.", "A quick estimate of whether Rattle can check it at all, and what stands in the way.", "Packages line up for the night. Holders vote for the ones that go first.", "Anthropic's compiler tries to prove the package has no undefined behavior, whatever the input.", "The answer goes on the site and into the public repository, whether it passed or not."];
  const steps = [...document.querySelectorAll("[data-step]")], segment = $("segment"), tail = $("tail"), tailLit = $("tailLit"); let ran = false, chosen = false, stay = 0;
  const step = (i) => { segment.style.backgroundPositionY = i * 25 + "%"; steps.forEach((b) => { if (b.className === "step") b.setAttribute("aria-pressed", +b.dataset.step === i); }); $("say").textContent = STEPS[i]; };
  steps.forEach((b) => b.addEventListener("click", () => { chosen = true; step(+b.dataset.step); })); step(4);
  function move() {
    if (home.hidden) return; stay = scrollY; const doc = document.documentElement, top = serpent.getBoundingClientRect().top, p = Math.min(1, scrollY / Math.max(1, doc.scrollHeight - innerHeight)), h = serpent.clientHeight, y = innerHeight * (.78 + .34 * p) - top;
    $("lit").style.clipPath = `inset(0 0 ${Math.max(0, h - y)}px 0)`; scan.style.transform = `translateY(${Math.min(h - 3, Math.max(0, y))}px)`; scan.style.opacity = y >= h ? 0 : 1;
    const seen = tail.getBoundingClientRect().top < innerHeight * .78; tailLit.style.opacity = seen ? 1 : .34;
    if (seen && !ran) { ran = true; if (!still) STEPS.forEach((_, i) => setTimeout(() => { if (!chosen) step(i); }, 350 + i * 900)); }
    if (cells && over === null && !cells.some((c) => c.hot > 0)) { const id = find(W * .5, y - 6); if (id !== null && scrollY > 4) tell(cells[id]); }
  }
  addEventListener("scroll", move, { passive: true }); addEventListener("resize", move);
  // back on the front page, it's where it was left; every other view starts at its top
  let was = home.hidden; const views = () => { if (home.hidden !== was) { was = home.hidden; scrollTo(0, was ? 0 : keep); } }; let keep = 0;
  new MutationObserver(() => { if (home.hidden && !was) keep = stay; views(); if (!home.hidden) { if (!cells) build(); move(); } }).observe(home, { attributes: true, attributeFilter: ["hidden"] });

  // ---------- the numbers ----------
  function count() {
    const c = data.counts, total = KINDS.reduce((s, k) => s + c[k], 0), all = { ...c, total, left: total - c.verified };
    document.querySelectorAll("[data-n]").forEach((e) => { e.textContent = num(all[e.dataset.n]); });
    const top = data.scales.verified.slice(0, 5); $("known").hidden = !top.length;
    $("knownRows").replaceChildren(...top.map(([name, lines, downloads]) => { const tr = document.createElement("tr"), th = document.createElement("th"), a = document.createElement("a"); th.scope = "row"; a.textContent = name; a.href = page({ name }); th.append(a); tr.append(th, ...[big(downloads ?? 0), num(lines)].map((t) => { const td = document.createElement("td"); td.textContent = t; return td; })); return tr; }));
  }
  async function load() {
    try { const r = await fetch("api/skin"); if (!r.ok) throw r; const first = !data; data = await r.json(); count(); if (first) build(); } catch (e) { if (!data) setTimeout(load, 15000); }
  }
  setInterval(() => { if (data && !document.hidden) load(); }, 120000);
  $("look").addEventListener("submit", (e) => { e.preventDefault(); const text = e.target.querySelector("input").value.trim(); if (!text) return; $("q").value = text; $("find").requestSubmit(); });

  let last = 0, wait; const frame = (now) => {
    requestAnimationFrame(frame); if (now - last < 48 || !cells || home.hidden) return; const dt = Math.min(.1, (now - last) / 1000); last = now;
    for (const c of cells) if (c.hot > 0) { c.hot -= dt; if (c.hot <= 0) { c.now = null; if (over === null) tell(null); } } draw(dt);
  };
  new ResizeObserver(() => { if (!home.hidden && (serpent.clientWidth !== W || serpent.clientHeight !== H)) { clearTimeout(wait); wait = setTimeout(build, 140); } }).observe(serpent);
  document.fonts && document.fonts.load('600 11px "Cascadia Code"').then(() => { if (cells) build(); }).catch(() => {});
  move(); load(); requestAnimationFrame(frame);
})();
