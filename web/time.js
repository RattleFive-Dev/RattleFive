// The map through time, and the people in it. A dock with a month on it, rings on the buildings whose repository had merged pull requests,
// and an index of the accounts behind them. Everything here comes from the dated record (history/), and the address after # holds the whole view:
//   #/map/rust/adler2?layer=people&month=2025-12&window=365&account=123&compare=2024-12&rev=abc
// Placement, height and downloads are today's. What wasn't out yet in a month isn't drawn, and nothing is colored by a check that came later.
function makeTime(kit, map) {
  const { el, link, num } = kit, LAYERS = [["software", "Packages"], ["people", "People"], ["proofs", "Checks"]], LANG = { rust: "Rust", python: "Python", javascript: "JavaScript" };
  const START = { layer: "software", month: "", window: "365", account: "", compare: "", rev: "", least: "1" }, calm = matchMedia("(prefers-reduced-motion: reduce)");
  const SORTS = [["repos", "Repositories"], ["co", "People they share one with"], ["reach", "Languages"], ["bridges", "Bridges"], ["merges", "Merged pull requests"]];
  let on = false, manifest = null, births = null, at = { ...START }, shown = null, frame = null, gen = 0, timer = 0, playing = 0, speed = 1, dock = null, stop = null, sort = "repos", q = "", index = null, account = null, rings = new Map();
  const kept = new Map(), idx = (m) => (+m.slice(0, 4) - 2000) * 12 + +m.slice(5) - 1, month = (i) => `${2000 + Math.floor(i / 12)}-${String(((i % 12) + 12) % 12 + 1).padStart(2, "0")}`;
  const words = (m) => new Date(m + "-15T00:00:00Z").toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }), day = (t) => new Date(t * 1000).toISOString().slice(0, 10);
  const last = () => idx(manifest.now_month), first = () => idx(manifest.layers.software.first_month || manifest.now_month);

  /** An answer from the record. The same question about the same copy is asked once. A newer copy of the record is taken up by itself. */
  async function get(path, more = {}, signal) {
    const p = new URLSearchParams(Object.entries({ ...more, rev: manifest ? manifest.rev : "" }).filter(([, v]) => v !== "" && v != null)), url = "api/" + path + "?" + p;
    if (kept.has(url)) return kept.get(url);
    const r = await fetch(url, { signal }), body = await r.json().catch(() => ({})); if (r.status === 410) { kept.clear(); manifest = null; await ready(); return get(path, more, signal); }
    const out = { ok: r.ok, code: r.status, body }; if (r.ok) { kept.set(url, out); while (kept.size > 40) kept.delete(kept.keys().next().value); } return out;
  }
  const which = (m = at.month) => ({ month: m, window: at.window, least: at.least === "2" ? 2 : "", language: map.focus() });

  async function ready() {
    const r = await fetch("api/history/manifest"); if (!r.ok) return false; manifest = await r.json();
    const b = await get("history/births"); if (!b.ok) return false; births = b.body;
    for (const c of map.world().cities) { const d = births[c.lang], where = new Map(d.names.map((n, i) => [n, i])); for (const p of c.buildings) { const i = where.get(p.name); p.first = i == null ? null : d.first[i]; p.checkedAt = i == null ? null : d.checked[i]; } }
    return true;
  }

  // ---------- the address ----------
  function query(change = {}) { const s = { ...at, ...change }, p = new URLSearchParams(); if (!on) return ""; for (const k of ["layer", "month", "window", "account", "compare", "least"]) if (s[k] && s[k] !== START[k]) p.set(k, s[k]); if ((s.month || s.compare) && manifest) p.set("rev", manifest.rev); const t = p.toString(); return t && "?" + t; }
  function read(text) {
    const p = new URLSearchParams(text), s = { ...START }, good = { layer: /^(software|people|proofs)$/, month: /^(19|20)\d\d-(0[1-9]|1[0-2])$/, window: /^(90|365|all)$/, account: /^\d{1,12}$/, compare: /^(19|20)\d\d-(0[1-9]|1[0-2])$/, rev: /^[0-9a-f]{12}$/, least: /^[12]$/ };
    for (const k in good) if (good[k].test(p.get(k) || "")) s[k] = p.get(k);
    if (manifest) { if (s.month && (idx(s.month) > last() || idx(s.month) < first())) s.month = ""; if (s.month === manifest.now_month) s.month = ""; if (s.compare && idx(s.compare) > last()) s.compare = ""; }
    return s;
  }
  const set = (change, commit = true) => { at = { ...at, ...change }; const to = map.here() + query(); if (to !== location.hash) history[commit ? "pushState" : "replaceState"](null, "", to); show(!commit); };

  // ---------- one moment ----------
  function show(moving) {
    if (!on) return; const mine = ++gen, now = at.month ? idx(at.month) : Infinity; clearTimeout(timer); if (stop) stop.abort(); stop = new AbortController(); const signal = stop.signal;
    paint(now); label(at.layer === "people" && !kept.has(at.month) ? "reading" : "");
    if (at.layer !== "people") { frame = null; rings = new Map(); shown = at.month; label(""); if (!moving) map.card(); map.again(); return; }
    timer = setTimeout(async () => {
      try {
        const [f, a] = await Promise.all([get("history/frame", which(), signal), at.account ? get("people/account/" + at.account, which(), signal) : null]); if (mine !== gen) return;
        if (!f.ok) { frame = null; rings = new Map(); label(f.body.error || "The record didn't answer. Try again in a moment."); map.card(); return map.again(); }
        frame = f.body; account = a; shown = at.month; rings = new Map();
        const some = a && a.ok ? a.body.repos : a ? [] : frame.repos;
        for (const r of some) for (const [lang, name] of r.packages) { const p = map.find(lang, name); if (p) rings.set(p, a ? r.merges : r.accounts); }
        label(""); map.card(); map.light(); map.again();
        const i = at.month ? idx(at.month) : last(); for (const n of [i - 1, i + 1]) if (n >= first() && n < last() && !document.hidden) get("history/frame", which(month(n)), signal).catch(() => {});
      } catch (e) { if (mine === gen && e.name !== "AbortError") { label("The record didn't answer. Try again in a moment."); playing = 0; buttons(); } }
    }, moving ? 160 : 0);
  }
  function paint(now) {                          // what's out by then, and which checks had an answer by then
    let out = 0, unknown = 0; for (const p of map.world().all) { p.gone = now !== Infinity && p.first != null && p.first > now; p.undated = now !== Infinity && p.first == null; p.unchecked = now !== Infinity && !(p.checkedAt != null && p.checkedAt <= now); if (p.undated) unknown++; else if (!p.gone) out++; }
    dock.count.textContent = now === Infinity ? "" : `${num(out)} packages out by then` + (unknown ? `, ${num(unknown)} with no date yet` : ""); map.recolor();
  }

  // ---------- the dock ----------
  function label(state) {
    const m = at.month, say = m ? words(m) : "Now"; dock.when.textContent = say; dock.range.value = m ? idx(m) : last(); dock.range.setAttribute("aria-valuetext", say); dock.pick.value = m || manifest.now_month; dock.live.classList.toggle("on", !m); dock.live.setAttribute("aria-pressed", !m);
    dock.state.textContent = state === "reading" ? (shown === at.month ? "" : `Reading. The map still shows ${shown ? words(shown) : "now"}.`) : state || (m ? "" : `As of ${day(manifest.until)}`);
    for (const b of dock.layers.children) { b.classList.toggle("on", b.dataset.k === at.layer); b.setAttribute("aria-pressed", b.dataset.k === at.layer); } dock.window.hidden = at.layer !== "people"; dock.box.parentNode.dataset.layer = at.layer; dock.window.value = at.window; dock.compare.classList.toggle("on", !!at.compare); dock.compare.setAttribute("aria-pressed", !!at.compare);
  }
  const buttons = () => { dock.play.textContent = playing ? "Pause" : "Play"; dock.play.setAttribute("aria-pressed", !!playing); };
  function step(n) { const i = Math.min(last(), Math.max(first(), (at.month ? idx(at.month) : last()) + n)); set({ month: i >= last() ? "" : month(i) }); }
  function play() {
    if (playing) { playing = 0; return buttons(); } playing = 1; if (!at.month) set({ month: month(Math.max(first(), last() - 60)) }, false); buttons();
    let since = performance.now(); const tick = () => {
      if (!playing || !dock.box.isConnected) { playing = 0; return; } if (document.hidden) { playing = 0; return buttons(); }
      if (performance.now() - since > 1100 / speed && (at.layer !== "people" || shown === at.month)) {
        since = performance.now(); const i = idx(at.month || manifest.now_month) + 1; if (i >= last()) { playing = 0; buttons(); return set({ month: "" }); }
        if (at.layer === "people" && !(manifest.people_months || {})[month(i)]) { playing = 0; buttons(); dock.state.textContent = `Nothing has been read for ${words(month(i))}. `; const next = Object.keys(manifest.people_months || {}).sort().find((m) => idx(m) > i); if (next) { const b = el("button", null, "Skip to " + words(next)); b.type = "button"; b.addEventListener("click", () => { set({ month: next }); play(); }); dock.state.append(b); } return; }
        set({ month: month(i) }, false);
      } setTimeout(tick, 60);
    }; tick();
  }
  function build(bar) {
    const box = el("div", "a-time"), range = el("input"), ticks = el("div", "ticks"), when = el("output", "when"), pick = el("input"), state = el("p", "state"), count = el("p", "count"), layers = el("div", "seg"), win = el("select"), rate = el("select"), button = (text, act, name) => { const b = el("button", null, text); b.type = "button"; if (name) b.setAttribute("aria-label", name); b.addEventListener("click", () => act(b)); return b; };
    for (const [k, t] of LAYERS) { const b = button(t, () => set({ layer: k, account: k === "people" ? at.account : "" })); b.dataset.k = k; layers.append(b); } layers.setAttribute("role", "group"); layers.setAttribute("aria-label", "What the map shows"); bar.prepend(layers);
    range.type = "range"; range.min = first(); range.max = last(); range.step = 1; range.setAttribute("aria-label", "Month"); range.addEventListener("input", () => { playing = 0; buttons(); set({ month: +range.value >= last() ? "" : month(+range.value) }, false); }); range.addEventListener("change", () => { history.pushState(null, "", location.hash); show(false); });
    pick.type = "month"; pick.min = month(first()); pick.max = manifest.now_month; pick.setAttribute("aria-label", "Go to a month"); pick.addEventListener("change", () => { if (/^\d{4}-\d\d$/.test(pick.value)) { const i = Math.min(last(), Math.max(first(), idx(pick.value))); set({ month: i >= last() ? "" : month(i) }); } });
    for (const [v, t] of [["90", "Merged in the last 90 days"], ["365", "Merged in the last year"], ["all", "Since we have records"]]) { const o = el("option", null, t); o.value = v; win.append(o); } win.setAttribute("aria-label", "Which merged pull requests count"); win.addEventListener("change", () => set({ window: win.value }));
    for (const v of [0.5, 1, 2]) { const o = el("option", null, v + "×"); o.value = v; rate.append(o); } rate.value = 1; rate.setAttribute("aria-label", "Speed"); rate.addEventListener("change", () => { speed = +rate.value; });
    const span = Math.max(1, last() - first()), years = Math.ceil(span / 12 / (innerWidth < 700 ? 5 : 12)); for (let i = Math.ceil(first() / 12) * 12; i <= last(); i += 12 * years) { const t = el("span", null, String(2000 + i / 12)); t.dataset.at = (i - first()) / span; ticks.append(t); }
    const gaps = el("canvas", "gaps"); gaps.setAttribute("aria-hidden", "true"); ticks.setAttribute("aria-hidden", "true");
    const playb = button("Play", play), live = button("Now", () => { playing = 0; buttons(); set({ month: "" }); }), compare = button("Compare", () => set({ compare: at.compare ? "" : month(Math.max(first(), (at.month ? idx(at.month) : last()) - 12)) }));
    const top = el("div", "t-row"), low = el("div", "t-row track"), line = el("div", "line"); line.append(gaps, range, ticks); low.append(button("‹", () => step(-1), "Month before"), line, button("›", () => step(1), "Next month")); top.append(when, playb, rate, pick, live, win, compare); const foot = el("div", "t-row foot"); state.setAttribute("role", "status"); foot.append(state, count); box.append(top, low, foot);
    for (const e of ["pointerdown", "wheel", "keydown"]) box.addEventListener(e, (x) => x.stopPropagation());
    dock = { box, range, when, pick, state, count, layers, window: win, live, compare, play: playb, ticks, gaps }; requestAnimationFrame(place); new ResizeObserver(place).observe(box); return box;
  }
  function place() {                              // year marks, and hatching where merged pull requests haven't been read
    for (const t of dock.ticks.children) t.style.left = `calc(${t.dataset.at * 100}% + ${8 - t.dataset.at * 16}px)`;
    const c = dock.gaps, w = c.clientWidth, h = c.clientHeight, x = c.getContext("2d"); if (!w) return; c.width = w; c.height = h; const span = Math.max(1, last() - first()), have = manifest.people_months || {}; x.strokeStyle = "#2c3a34"; x.lineWidth = 1;
    for (let i = first(); i <= last(); i++) if (!have[month(i)]) { const a = 8 + (i - first()) / span * (w - 16), b = a + (w - 16) / span; x.save(); x.beginPath(); x.rect(a, 0, b - a + 0.5, h); x.clip(); x.beginPath(); for (let k = Math.floor(a / 5) * 5 - h; k < b + h; k += 5) { x.moveTo(k, h); x.lineTo(k + h, 0); } x.stroke(); x.restore(); }
  }

  // ---------- rings on the map ----------
  function draw(ctx, W, H, project) {
    if (!rings.size) return; const most = Math.max(...rings.values(), 1), mine = [...rings.keys()].filter((p) => !p.gone); let n = 0; ctx.lineWidth = 1.5;
    if (at.account && mine.length > 1) { const pts = mine.slice(0, 200).map((p) => project(p.x, p.h, p.z)).filter(Boolean), cx = pts.reduce((s, q) => s + q[0], 0) / pts.length, cy = pts.reduce((s, q) => s + q[1], 0) / pts.length; ctx.setLineDash([4, 4]); ctx.strokeStyle = "rgba(255,255,255,.45)"; ctx.beginPath(); for (const q of pts) { ctx.moveTo(cx, cy); ctx.lineTo(q[0], q[1]); } ctx.stroke(); ctx.setLineDash([]); }
    for (const p of mine) { const q = project(p.x, p.h, p.z); if (!q || q[0] < -20 || q[0] > W + 20 || q[1] < -20 || q[1] > H + 20) continue; if (++n > 1500) break; const s = Math.sqrt(rings.get(p) / most); const r = Math.max(2.5, Math.min(30, q[2] * 0.43)); ctx.lineWidth = 1 + 2.5 * s; ctx.strokeStyle = at.account ? "#fff" : `rgba(255,255,255,${0.35 + 0.6 * s})`; ctx.strokeRect(q[0] - r, q[1] - r, 2 * r, 2 * r); }
  }

  // ---------- the card ----------
  const go = (text, act, cls) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", () => act(b)); return b; };
  const person = (r, more) => { const li = el("li"), b = go(r.login || "account " + r.id, () => set({ layer: "people", account: r.id })); li.append(b, el("span", null, more)); return li; };
  const covers = (d) => el("p", "small", `${num(d.total.accounts)} accounts, ${num(d.total.repos)} repositories and ${num(d.total.links)} links between them${d.total.density == null ? "" : `, which is ${(d.total.density * 100).toFixed(2)}% of all possible links`}. ${d.coverage.read_for_the_whole_period === d.coverage.repos ? "Every one of these repositories has been read for the whole period." : `We've read ${num(d.coverage.read_for_the_whole_period)} of ${num(d.coverage.repos)} repositories for the whole period, so this isn't a ranking of everyone.`}`);
  function method() {
    const d = el("details", "method"), p = (a, b) => { const e = el("p", "small"); e.append(el("b", null, a), " " + b); return e; }; d.append(el("summary", null, "What the numbers mean"),
      p("Repositories:", "how many different ones merged a pull request by this account in the period. Ten packages from one repository count once."), p("People they share one with:", "other accounts with a merged pull request in the same repositories."),
      p("Languages:", "of Rust, Python and JavaScript, how many have a package that comes from these repositories."), p("Bridges:", "how many more separate groups of repositories there would be without this account's links. It describes this sample and says nothing about how much anyone matters."),
      p("Not counted:", "direct commits, reviews, bots, forks and private work. A link that ran out only means no merge in the period."), p("Names:", "are GitHub's current ones. An account is followed by its number and never matched to a real name, an email address or a wallet.")); const off = el("p", "small"); off.append("To be left out or to correct something, ", link("https://github.com/RattleFive-Dev/RattleFive/issues/new?title=People+on+the+map", "open an issue"), " from that account."); d.append(off); return d;
  }
  function list(box) {
    const mine = gen, h = el("h2", null, "People"), pick = el("select"), find = el("input"), ul = el("ul", "people"), foot = el("div"), holder = el("div"); for (const [v, t] of SORTS) { const o = el("option", null, t); o.value = v; pick.append(o); } pick.value = sort; pick.setAttribute("aria-label", "Sort by"); pick.addEventListener("change", () => { sort = pick.value; fill(0); });
    find.type = "search"; find.placeholder = "Find an account"; find.value = q; find.setAttribute("aria-label", "Find an account"); find.maxLength = 60; let wait = 0; find.addEventListener("input", () => { clearTimeout(wait); wait = setTimeout(() => { q = find.value.trim(); fill(0); }, 220); });
    const twice = go(at.least === "2" ? "Two merges or more" : "One merge or more", () => set({ least: at.least === "2" ? "1" : "2" }));
    box.append(h, el("p", "small", "Accounts with merged pull requests in the repositories behind these packages."), find, pick, twice, holder, ul, foot, method());
    async function fill(cursor) { const r = await get("people/summary", { ...which(), sort, q, cursor: cursor || "" }).catch(() => null); if (mine !== gen || !box.contains(ul)) return; if (!r || !r.ok) return holder.replaceChildren(el("p", "small", r ? r.body.error : "The record didn't answer.")); if (!cursor) { ul.replaceChildren(); holder.replaceChildren(covers(r.body)); } ul.append(...r.body.rows.map((x) => person(x, num(x[sort])))); if (!ul.children.length) ul.append(el("li", "small", "Nobody matches.")); foot.replaceChildren(...(r.body.next ? [go("More", () => fill(r.body.next))] : [])); }
    fill(0);
  }
  function one(box) {
    const shut = go("×", () => set({ account: "" }), "shut"); shut.setAttribute("aria-label", "Back to all people"); box.append(shut); if (!account || !account.ok) return box.append(el("p", "small", account ? account.body.error : "Reading…")); const d = account.body, n = d.numbers;
    box.append(el("h2", null, d.login), el("p", "small", `First merged pull request we've read: ${day(d.first_seen)}`)); if (/^[A-Za-z0-9-]{1,39}$/.test(d.login)) { const a = link("https://github.com/" + d.login, "On GitHub"); box.append(a); }
    if (!n) return box.append(el("p", "small", "No merged pull request in this period in what we've read. That doesn't mean the account wasn't active."), method());
    const dl = el("dl", "facts"); for (const [k, t] of SORTS) dl.append(el("dt", null, t), el("dd", null, num(n[k]))); box.append(dl, el("h3", null, `Repositories ${num(d.repos.length + d.more_repos)}`));
    d.repos.forEach((r) => { const s = el("div", "repo"), ps = r.packages.map(([l, x]) => map.find(l, x)).filter((p) => p && !p.gone); s.append(el("b", null, r.name), el("span", "small", ` ${num(r.merges)} merged`)); const line = el("div", "small"); ps.slice(0, 6).forEach((p) => line.append(go(p.name, () => map.open(p)), " ")); if (ps.length > 6) line.append(`and ${num(ps.length - 6)} more`); const prs = el("div", "small"); for (const p of r.pull_requests.slice(0, 3)) { if (/^[\w.-]+\/[\w.-]+$/.test(r.name)) prs.append(link(`https://github.com/${r.name}/pull/${p.number}`, `#${p.number}`), ` ${day(p.at)}  `); } s.append(line, prs); box.append(s); });
    if (d.with.length) { const ul = el("ul"); ul.append(...d.with.slice(0, 10).map((o) => person(o, `${num(o.repos.length)} shared`))); box.append(el("h3", null, "Shares repositories with"), ul); } box.append(method());
  }
  function compare(box) {
    const a = at.compare, b = at.month || manifest.now_month, head = el("h2", null, "Two months side by side"), pick = el("input"), out = el("div"), mine = gen, shut = go("×", () => set({ compare: "" }), "shut"); shut.setAttribute("aria-label", "Close the comparison"); pick.type = "month"; pick.value = a; pick.min = month(first()); pick.max = manifest.now_month; pick.setAttribute("aria-label", "Compare with"); pick.addEventListener("change", () => /^\d{4}-\d\d$/.test(pick.value) && set({ compare: pick.value }));
    box.append(shut, head, pick, out); out.append(el("p", "small", "Reading…")); get("history/diff", { ...which(""), a, b }).then((r) => {
      if (mine !== gen || !box.contains(out)) return; const d = r.body; if (!r.ok) return out.replaceChildren(el("p", "small", d.error)); if (!d.comparable) return out.replaceChildren(el("p", "small", d.why));
      const t = el("table", "ab"), row = (name, x, y, f = num) => { const tr = el("tr"), k = y - x; tr.append(el("td", null, name), el("td", null, f(x)), el("td", null, f(y)), el("td", null, (k > 0 ? "+" : k < 0 ? "−" : "") + f(Math.abs(k)))); t.append(tr); }, h = el("tr"); for (const x of ["", a, at.month || "now", "Change"]) h.append(el("th", null, x)); t.append(h);
      row("Packages out", d.a.packages, d.b.packages); row("Verified or proved", d.a.verified, d.b.verified); row("Accounts", d.a.total.accounts, d.b.total.accounts); row("Links", d.a.total.links, d.b.total.links); if (d.a.total.density != null && d.b.total.density != null) row("Links of all possible", d.a.total.density * 100, d.b.total.density * 100, (x) => x.toFixed(2) + "%");
      const some = (title, n, list) => { if (!n) return []; const ul = el("ul"); ul.append(...list.slice(0, 8).map((x) => person({ id: x.account, login: x.login }, x.name))); return [el("h3", null, `${title} ${num(n)}`), ul]; };
      out.replaceChildren(t, el("p", "small", `Accounts and links are counted in the ${num(d.cohort)} repositories that we've read for both periods. ${num(d.left_out)} others are left out. Packages and checks are counted over everything we've dated.`), ...some("New links", d.new_links, d.new), ...some("Links that ran out", d.links_that_ran_out, d.ran_out), el("p", "small", "A link that ran out means no merge in the later period. It doesn't mean that someone left."));
    }).catch(() => out.replaceChildren(el("p", "small", "The record didn't answer.")));
  }
  /** Fills the card. Returns true if it took the whole of it. */
  function card(box, p) {
    if (!on) return false; if (p) { building(box, p); return false; }
    if (at.compare) compare(box); else if (at.layer === "people" && at.account) one(box); else if (at.layer === "people") list(box); else return false; return true;
  }
  function building(box, p) {
    const mine = gen, more = el("div"), folk = el("div"); box.append(more, folk); if (p.gone) more.append(el("p", "small", `No record for ${words(at.month)}: it came out later. It stays chosen, so you can move on to a later month.`));
    get("history/package", { language: p.city.lang, name: p.name, month: at.month }).then((r) => {
      if (mine !== gen || !box.contains(more)) return; if (!r.ok) return more.append(el("p", "small", r.code === 404 ? "We haven't read its release dates yet." : r.body.error || "")); const d = r.body, name = (n, extra) => { const q = map.find(p.city.lang, n), li = el("li"); li.append(q ? go(n, () => map.open(q)) : el("span", null, n)); if (extra) li.append(el("span", null, extra)); return li; };
      if (at.month && d.version_then) more.append(el("p", null, `Newest version then: ${d.version_then}`));
      if (d.needs_known) { const uses = d.needs.filter((x) => x.kind === "normal"); if (at.month || p.city.lang === "rust") { more.append(el("h3", null, uses.length ? `${at.month ? "It declared" : "It uses"} ${num(uses.length)}` : "It uses no other package.")); const ul = el("ul"); ul.append(...uses.slice(0, 30).map((x) => name(x.name, x.optional ? "optional" : x.target ? "some systems" : ""))); if (uses.length > 30) ul.append(el("li", "small", `and ${num(uses.length - 30)} more`)); more.append(ul); }
        if (p.city.lang === "rust") { more.append(el("h3", null, d.used_by_count ? `Used by ${num(d.used_by_count)}` : "None of the crates we've read use it.")); const ul = el("ul"); ul.append(...d.used_by.slice(0, 30).map((x) => name(x))); more.append(ul); map.lines(p, uses.map((x) => map.find("rust", x.name)).filter(Boolean), d.used_by.map((x) => map.find("rust", x)).filter(Boolean)); } }
      else if (at.month && p.city.lang === "python") more.append(el("p", "small", "PyPI doesn't list what older versions needed, so its lines are today's."));
    }).catch(() => {});
    if (at.layer === "people") get(`people/repo/${p.city.lang}/${p.name.split("/").map(encodeURIComponent).join("/")}`, which()).then((r) => {
      if (mine !== gen || !box.contains(folk)) return; if (!r.ok) return folk.append(el("h3", null, "People"), el("p", "small", r.body.error)); const d = r.body, ul = el("ul"); ul.append(...d.people.slice(0, 15).map((x) => person(x, `${num(x.merges)} merged`)));
      const h = el("h3", null, `People ${num(d.accounts)}`), from = el("p", "small"); from.append("In ", /^[\w.-]+\/[\w.-]+$/.test(d.name) ? link("https://github.com/" + d.name, d.name) : d.name, d.whole ? "." : `. Read back to ${day(d.read_from)}, so there may be more.`); if (d.packages.length > 1) from.append(` ${num(d.packages.length)} packages here come from it.`); folk.append(h, from, ul); if (!d.accounts) folk.append(el("p", "small", "No merged pull request in this period in what we've read."));
    }).catch(() => {});
  }

  return {
    /** Called once the map stands. Adds the dock if this part of the site is on. */
    async start(root, bar, text) { try { const c = await fetch("config.json").then((r) => r.json()); if (!(c.features || []).some((f) => f === "history" || f === "people")) return; if (!await ready()) return; } catch (e) { return; } if (dock) return; root.append(build(bar)); root.classList.add("timed"); on = true; const key = root.querySelector(".a-key"); if (key) key.open = false; at = read(text); root.legend(); show(false); },
    land(text) { if (!on) return; const next = read(text); if (JSON.stringify(next) === JSON.stringify(at)) return map.card(); at = next; show(false); },
    card, draw, query, stop() { playing = 0; clearTimeout(timer); if (stop) stop.abort(); if (dock) buttons(); }, changed() { if (on && at.layer === "people") show(false); }, get box() { return dock && dock.box; }, get on() { return on; }, says: () => at.month ? words(at.month) : "",
  };
}
