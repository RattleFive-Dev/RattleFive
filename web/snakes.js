// Rattle 5: the rattlesnakes. They cross the loading screen while the page's data arrives, then keep moving
// along the line at the top of the page. Each is a spine drawn as pixels: the curves stay put on the line
// and the body slides through them.
(() => {
  const INK = "#7de3a5";
  const GLYPH = {
    r: ["#####.#####.", "############", "..####...###", "..###....###", "..###", "..###", "..###", "..###", "..###", "#######", "#######"],
    a: [".#########", "###########", "###.....###", "........###", "..#########", "###########", "###.....###", "###.....###", "###....####", "###########", ".######.###"],
    t: ["..###", "..###", "..###", "###########", "###########", "..###", "..###", "..###", "..###", "..###", "..###", "..###", "..#########", "...########"],
    l: ["######", "######", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "#########", "#########"],
    e: [".#########", "###########", "###.....###", "###.....###", "###########", "###########", "###", "###", "###.....###", "###########", ".#########"],
    f: ["....######", "...########", "...###..###", "...###", "#########", "#########", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "########", "########"],
    i: ["...###", "...###", "", "", "######", "######", "...###", "...###", "...###", "...###", "...###", "...###", "...###", "#########", "#########"],
    v: ["###.....###", "###.....###", "###.....###", "###.....###", "###.....###", ".###...###", ".###...###", ".###...###", "..###.###", "...#####", "....###"],
  };
  const WORD = "rattle five", CELL = 13, WORD_W = WORD.length * CELL + 12, WORD_H = 16;

  const LINE = 36, BUF_H = 90, PAD = 14;            // rows above the line, buffer height, side margin
  const STRIDE = 12;                               // cells that the snakes move in one unit of phase
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // the head, facing left; the neck joins it at NECK
  const HEAD = [
    "....#####....",
    "..#########..",
    ".###..#######",
    "####..#######",
    "#############",
    ".############",
    "...#######..."], NECK = [10, 3];

  // a filled circle of a whole number of cells across
  const DISC = {};
  for (let d = 1; d <= 7; d++) {
    DISC[d] = [];
    for (let y = 0; y < d; y++) {
      const v = y + .5 - d / 2, half = Math.sqrt(Math.max(0, d * d / 4 - v * v));
      const a = Math.round(d / 2 - half), b = Math.round(d / 2 + half);
      if (b > a) DISC[d].push([y, a, b - a]);
    }
  }
  function disc(g, x, y, d) {
    const X = Math.round(x - d / 2), Y = Math.round(y - d / 2);
    for (const [r, a, n] of DISC[d]) g.fillRect(X + a, Y + r, n, 1);
  }

  // spine points every half cell, as [x, y, direction toward the head]
  function even(points) {
    const out = [];
    let need = 0;
    for (let i = 1; i < points.length; i++) {
      const [ax, ay] = points[i - 1], [bx, by] = points[i], n = Math.hypot(bx - ax, by - ay);
      if (!n) continue;
      const dir = Math.atan2(ay - by, ax - bx);
      while (need <= n) { out.push([ax + (bx - ax) * need / n, ay + (by - ay) * need / n, dir]); need += .5; }
      need -= n;
    }
    return out;
  }
  // a smooth curve through the given points
  function through(p) {
    const out = [];
    for (let i = 0; i < p.length - 1; i++) {
      const a = p[Math.max(0, i - 1)], b = p[i], c = p[i + 1], d = p[Math.min(p.length - 1, i + 2)];
      for (let t = 0; t < 1; t += .1) {
        const at = (k) => .5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t * t * t);
        out.push([at(0), at(1)]);
      }
    }
    out.push(p[p.length - 1]);
    return out;
  }

  function drawHead(g, x, y, dir, tongue) {
    // the sprite faces left, which is a direction of PI
    const turn = dir - Math.PI, c = Math.cos(turn), k = Math.sin(turn);
    for (let dy = -13; dy <= 13; dy++) for (let dx = -13; dx <= 13; dx++) {
      const u = Math.round(dx * c + dy * k + NECK[0]), v = Math.round(-dx * k + dy * c + NECK[1]);
      if (HEAD[v] && HEAD[v][u] === "#") g.fillRect(Math.round(x) + dx, Math.round(y) + dy, 1, 1);
    }
    if (!tongue) return;
    const put = (f, side) => g.fillRect(Math.round(x + Math.cos(dir) * f - Math.sin(dir) * side), Math.round(y + Math.sin(dir) * f + Math.cos(dir) * side), 1, 1);
    for (let f = 11; f < 11 + tongue; f++) put(f, -1);
    if (tongue > 3) { put(11 + tongue, -2); put(12 + tongue, -3); put(11 + tongue, 0); put(12 + tongue, 1); }
  }

  // points run from the head to the tail, y up from the line
  function drawSnake(g, ox, points, o) {
    const p = even(points), n = p.length, tip = 32, edge = !!o.edge;          // the last 16 cells are the rattle
    const X = (i) => ox + p[i][0], Y = (i) => LINE - p[i][1];
    for (let i = 0; i < n - tip; i++) {
      const fromHead = i / 2, toTail = (n - tip - i) / 2;
      disc(g, X(i), Y(i), Math.max(2, Math.round(Math.min(4 + fromHead / 7, 6, 2 + toTail / 4))));
    }
    // the rattle: beads that get smaller, shaken now and then
    const shake = o.shake ? Math.round(Math.sin(o.time * 70) * 1.3) : 0;
    [5, 5, 4, 3].forEach((d, b) => {
      const i = Math.min(n - 1, n - tip + 3 + [0, 10, 19, 26][b]);
      disc(g, Math.round(X(i)) + shake * (b + 1) / 3, Y(i), d);
    });
    drawHead(g, X(0), Y(0), Math.atan2(-Math.sin(p[2][2]), Math.cos(p[2][2])), o.tongue);
    if (edge) return;
    g.save(); g.fillStyle = "#000";
    // diamonds along the back
    for (let i = 20; i < n - tip - 10; i += 15) {
      const x = Math.round(X(i)), y = Math.round(Y(i));
      g.fillRect(x - 1, y - 1, 2, 2); g.fillRect(x - 2, y, 4, 1); g.fillRect(x, y - 2, 1, 4);
    }
    g.restore();
  }

  // a travelling snake's curves: they stay where they are on the line while the body moves on
  const wave = (x, phase, amp, len) => amp * (1 - Math.cos((x - phase * STRIDE) * 2 * Math.PI / len)) / 2;
  const ease = (v) => { v = Math.max(0, Math.min(1, v)); return v * v * (3 - 2 * v); };
  // from x = a to b along the line, with the head end at height h and the tail end lifted
  function along(a, b, phase, amp, len, h) {
    const out = [];
    for (let x = a; x <= b; x += .5) {
      const inFront = 1 - ease((x - a) / 13), behind = Math.max(0, (x - (b - 9)) / 9);
      out.push([x, 3 + inFront * h + (1 - inFront) * (1 - behind) * wave(x, phase, amp, len) + Math.pow(behind, 1.4) * 17]);
    }
    return out;
  }

  const SNAKES = [
    { x: 0, spine: (f, t) => along(10, 52, f, 9, 20, 3 + Math.sin(t * 1.7)) },
    { x: 68, spine: (f) => along(10, 54, f, 4, 14, .5) },
    { x: 137, spine: (f, t) => {                      // reared up, looking ahead
      const sway = Math.sin(t * 1.9) * 1.6;
      return through([[9 + sway, 25], [15 + sway, 25], [19 + sway * .7, 20], [16 + sway * .3, 13], [13, 7], [17, 3], [23, 3]])
        .concat(along(23, 51, f, 6, 17, 0).slice(1));
    } },
    { x: 204, spine: (f, t) => along(10, 50, f, 17, 23, 9 + Math.sin(t * 1.4) * 1.5), angry: true },
  ];

  // The last one's way up: from its grip on the line, down, round, up, over the line and along to its place.
  const LAST = 266, GRIP = 64, DEPTH = 25, BODY = 76;
  const WAY = (() => {
    const p = [[GRIP + 8, 17], [GRIP + 6, 9], [GRIP + 4, 4], [GRIP + 1, 2], [GRIP - 3, 0], [GRIP - 4, -5]];
    for (let y = -9; y > -DEPTH + 6; y -= 4) p.push([GRIP - 4, y]);
    p.push([GRIP - 6, -DEPTH + 2], [GRIP - 12, -DEPTH], [GRIP - 18, -DEPTH + 2], [GRIP - 20, -DEPTH + 7]);
    for (let y = -DEPTH + 11; y < -3; y += 4) p.push([GRIP - 20, y]);
    p.push([GRIP - 20.5, 0], [GRIP - 23, 5], [GRIP - 28, 6], [GRIP - 33, 3]);
    for (let x = GRIP - 38; x > -30; x -= 5) p.push([x, 3]);
    return even(through(p));
  })();
  const GOAL = WAY.findIndex((q) => q[0] <= 10 && q[1] > 0);

  // climb 0: hanging by its tail. Then it pulls itself up over the line. 1: moving along with the rest.
  function climber(phase, time, climb) {
    if (climb >= 1) return along(10, 52, phase, 9, 20, 4);
    const nose = Math.round(BODY * 2 + (GOAL - BODY * 2) * ease(climb)), out = [];
    const swing = Math.sin(time * 2.6) * 3.2 * (1 - ease(climb * 2));
    // on the way it goes over to the curves of a snake on the line, so there is no jump at the end
    const flat = along(10, 52, phase, 9, 20, 4), settle = ease((climb - .72) / .28);
    for (let i = 0; i <= BODY * 2; i++) {
      const q = WAY[Math.max(0, nose - i)], below = Math.max(0, -q[1]) / DEPTH;
      const ripple = Math.sin(i / 9 - time * 6) * .9 * Math.min(1, below * 2);
      let x = q[0] + swing * below + ripple, y = q[1];
      if (settle) { const r = flat[Math.round(i / (BODY * 2) * (flat.length - 1))]; x += (r[0] - x) * settle; y += (r[1] - y) * settle; }
      out.push([x, y]);
    }
    return out;
  }

  function makeTroupe(gap) {
    const xs = SNAKES.map((s) => Math.round(s.x * gap)), hx = Math.round(LAST * gap);
    const width = hx + GRIP + 8, buf = document.createElement("canvas");
    buf.width = width + PAD * 2; buf.height = BUF_H;
    const g = buf.getContext("2d");
    // each flicks its tongue and shakes its rattle in its own time
    const tongue = (time, i) => { const c = (time * .9 + i * .37) % 1; return c < .3 ? Math.round(Math.sin(c / .3 * Math.PI) * 5) : 0; };
    return {
      width, buf, climb: 0, hangX: hx, painted: 0, scaled: -1,
      paint(phase, moving, time) {
        this.painted++;
        g.clearRect(0, 0, buf.width, BUF_H);
        g.fillStyle = INK;
        SNAKES.forEach((s, i) => drawSnake(g, PAD + xs[i], s.spine(phase + s.x / 31, time),
          { time, tongue: moving ? tongue(time, i) : 0, shake: moving && (s.angry || (time * .3 + i * .21) % 1 < .25) }));
        const body = climber(phase, time, this.climb), last = { time, tongue: moving ? tongue(time, 4) : 0, shake: moving && this.climb < .5 };
        if (this.climb < 1) {                             // a black edge below the line, to read over the banner art
          g.save(); g.beginPath(); g.rect(0, LINE + 3, buf.width, BUF_H); g.clip(); g.fillStyle = "#000";
          for (const [dx, dy] of [[-1, 0], [1, 0], [0, 1], [0, -1]]) { g.save(); g.translate(dx, dy); drawSnake(g, PAD + hx, body, { ...last, edge: true }); g.restore(); }
          g.restore();
        }
        drawSnake(g, PAD + hx, body, last);
      },
    };
  }

  // a canvas that matches its box in device pixels
  function fit(cv) {
    const d = Math.min(3, window.devicePixelRatio || 1), w = cv.clientWidth, h = cv.clientHeight;
    const W = Math.round(w * d), H = Math.round(h * d);
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    const g = cv.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.imageSmoothingEnabled = false;
    return { g, w, h };
  }
  // x, y: where the lead snake's nose and the top of the line go; s: CSS pixels per cell
  function stamp(g, t, x, y, s, w) {
    g.fillStyle = INK; g.fillRect(0, y, w, Math.round(s * 1.3));
    const px = s * g.getTransform().a, dev = g.getTransform().a;
    let from = t.buf;
    if (Math.abs(px - Math.round(px)) > .01) {              // a cell isn't a whole number of pixels: scale down smoothly
      const big = t.big || (t.big = document.createElement("canvas"));
      if (!big.width || big.width !== t.buf.width * 4) { big.width = t.buf.width * 4; big.height = BUF_H * 4; }
      if (t.painted !== t.scaled) {
        const b = big.getContext("2d"); b.imageSmoothingEnabled = false; t.scaled = t.painted;
        b.clearRect(0, 0, big.width, big.height); b.drawImage(t.buf, 0, 0, big.width, big.height);
      }
      from = big;
    }
    if (from === t.buf) x = Math.round(x * dev) / dev;      // sharp cells sit on whole pixels; softened ones can glide between them
    g.imageSmoothingEnabled = from !== t.buf; g.imageSmoothingQuality = "high";
    g.drawImage(from, x - PAD * s, y - LINE * s, t.buf.width * s, BUF_H * s);
  }

  const $ = (id) => document.getElementById(id);
  const gate = $("gate"), strip = $("snakes"), mast = $("mast");
  const narrow = () => innerWidth < 700;
  const headScale = () => narrow() ? 1 : 1.5;
  const gateScale = () => innerWidth >= 1500 ? 4 : narrow() ? 2 : 3;
  const headLine = () => LINE * headScale() + 4;
  const layout = () => mast.style.setProperty("--strip", headLine() + 2 + "px");
  layout();

  const troupe = makeTroupe(1);
  const CLIMB = 1.9;                               // seconds to get up onto the line
  let phase = 0, headX = null, headLast = 0, posed = 0;

  // ---------- the strip at the top of the page ----------
  function drawStrip() {
    const s = headScale(), { g, w, h } = fit(strip);
    g.clearRect(0, 0, w, h);
    stamp(g, troupe, headX, headLine() - 2, s, w);
  }
  function strollFrame(now) {
    requestAnimationFrame(strollFrame);
    const dt = Math.min(.1, (now - headLast) / 1000), s = headScale(); headLast = now;
    const cells = 17 * dt;
    headX -= cells * s; phase += cells * .75 / STRIDE;
    if (headX + (troupe.width + PAD) * s < 0) headX = strip.clientWidth + PAD * s;
    if (now - posed >= 40) { posed = now; troupe.paint(phase, 3, now / 1000); }   // it glides every frame; its pose changes 25 times a second
    drawStrip();
  }
  function startStrip() {
    troupe.climb = 1;                                       // the hanging and climbing belong to the loading screen
    if (headX == null) headX = Math.max(12, (innerWidth - troupe.width * headScale()) / 2);
    if (reduced) { troupe.paint(0, 0, 0); drawStrip(); return; }
    headLast = performance.now(); requestAnimationFrame(strollFrame);
  }
  addEventListener("resize", () => { layout(); if (headX != null) drawStrip(); });

  // ---------- the loading screen ----------
  function drawWord(cv, typed, blink) {
    const s = innerWidth < 700 ? 2 : 3, W = WORD_W, H = WORD_H, now = `${s} ${typed} ${blink}`;
    if (cv.dataset.drawn === now) return;
    cv.dataset.drawn = now;
    if (cv.width !== W * s) { cv.width = W * s; cv.height = H * s; cv.style.width = W * s + "px"; cv.style.height = H * s + "px"; }
    const g = cv.getContext("2d"); g.clearRect(0, 0, cv.width, cv.height); g.fillStyle = "#f1f5f2";
    for (let i = 0; i < typed; i++) {
      const rows = GLYPH[WORD[i]]; if (!rows) continue;
      rows.forEach((r, y) => { for (const m of r.matchAll(/#+/g)) g.fillRect((i * CELL + m.index) * s, (15 - rows.length + y) * s, m[0].length * s, s); });
    }
    if (blink) { g.fillStyle = "#58ea90"; g.fillRect((typed * CELL + 1) * s, 0, 10 * s, 16 * s); }
    g.fillStyle = "rgba(0,0,0,.28)";                        // the banner lettering's scan lines
    for (let y = s - 1; y < cv.height; y += s) g.fillRect(0, y, cv.width, 1);
  }

  const STEPS = 3, loaded = new Set();
  let status = "connecting";
  addEventListener("r5:loaded", (e) => { loaded.add(e.detail.step); if (e.detail.text) status = e.detail.text; });

  function runGate() {
    if (/^#\/(all|crate|repo|check|project)\b/.test(location.hash)) {   // someone followed a link to a crate: show it at once
      gate.hidden = true; document.body.classList.remove("loading"); startStrip(); return;
    }
    const stage = $("gateSnakes"), word = $("gateWord"), note = $("gateStatus");
    let seen = false; try { seen = sessionStorage.getItem("r5-entered") === "1"; } catch (_) {}
    const cross = reduced ? 900 : seen ? 2600 : narrow() ? 4800 : 6000, giveUp = 10000;
    const PACE = 45;                                        // cells a second; a shorter visit starts further along
    const s = gateScale(), W = troupe.width * s;
    const to = Math.min(innerWidth * .08, innerWidth * .94 - W);
    const from = Math.min(innerWidth + PAD * s, to + PACE * s * cross / 1000);
    const lineY = () => Math.round(innerHeight * .46);
    let t0 = performance.now(), last = t0, at = 0, skip = false, opening = 0, wiped = 0, x0 = 0, drift = 0, stood = 0;
    const hurry = () => { skip = true; };
    gate.addEventListener("pointerdown", hurry); addEventListener("keydown", hurry);

    const finish = () => {
      if (gate.hidden) return;
      gate.hidden = true; document.body.classList.remove("loading");
      removeEventListener("keydown", hurry);
      try { sessionStorage.setItem("r5-entered", "1"); } catch (_) {}
      startStrip();
    };
    setTimeout(finish, giveUp + 5000);                      // a hidden tab gets no animation frames

    const frame = (now) => {
      if (gate.hidden) return;
      const dt = Math.min(.1, (now - last) / 1000); last = now;
      const ready = loaded.size >= STEPS || now - t0 > giveUp;
      note.textContent = ready ? "ready" : status;
      const { g, w } = fit(stage), pose = now - posed >= 30;
      g.clearRect(0, wiped - 1, w, BUF_H * s + 3);            // only where the snakes were

      if (!opening) {
        // the snakes cover most of the way on the clock and the rest only once the data is in
        const cap = ready ? 1 : .35 + .5 * loaded.size / STEPS;
        const next = Math.min(cap, at + dt * 1000 / cross), moved = (next - at) * (from - to) / s; at = next;
        // once across, they move on while the last one climbs up
        const amble = !reduced && at >= 1 ? 16 * dt : 0; drift += amble * s;
        phase += reduced ? 0 : moved > 0 ? Math.min(moved / STRIDE, dt * 1.8) : amble / STRIDE || dt * .9;
        const x = reduced ? (innerWidth - W) / 2 : from + (to - from) * at - drift;
        if (!reduced && (troupe.climb > 0 || x + troupe.width * s < innerWidth)) troupe.climb = Math.min(1, troupe.climb + dt / CLIMB);
        if (troupe.climb >= 1) stood += dt;
        if (pose) { posed = now; troupe.paint(phase, reduced ? 0 : moved > 0 ? 5 : 3, now / 1000); }
        wiped = lineY() - LINE * s; stamp(g, troupe, x, lineY(), s, w);
        drawWord(word, Math.min(WORD.length, Math.floor(at * 1.18 * (WORD.length + 1))), Math.floor(now / 420) % 2 === 0 || at < .8);
        if ((at >= 1 && (reduced || stood > .4)) || skip) { opening = now; x0 = x; gate.classList.add("open"); document.body.classList.remove("loading"); }
      } else {
        // the line and the snakes rise and become the top of the page
        const u = Math.min(1, (now - opening) / (reduced ? 1 : 850)), e = 1 - Math.pow(1 - u, 3);
        const sc = s + (headScale() - s) * e, goal = Math.min(Math.max(x0, 12), innerWidth * .5);
        phase += dt * 1.4;
        if (!reduced) troupe.climb = Math.min(1, troupe.climb + dt / .7);  // up in time, even if the loader was skipped
        const x = x0 + (goal - x0) * e, y = lineY() + (headLine() - 2 - lineY()) * e;
        if (pose || u >= 1) { posed = now; troupe.paint(phase, reduced ? 0 : 3, now / 1000); }
        wiped = y - LINE * sc; stamp(g, troupe, x, y, sc, w);
        if (u >= 1) { headX = goal; finish(); return; }
      }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }
  runGate();
})();
