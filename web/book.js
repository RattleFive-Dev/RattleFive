// The table of every crate, a page for each one, and the box that takes a link. The address after # says what is shown:
//   (nothing) the live scan   #/all?q=…   the table   #/crate/NAME, #/repo/OWNER/NAME   one page   #/check/crate:NAME   a check under way
//   #/python, #/javascript, #/agents   the other languages and AI agents (packages.js)
//   #/map   every package as a building in a city (map.js)
//   #/project   what we know about the packages in a visitor's lock file   #/holders   votes on what is checked next (holders.js)
(() => {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const link = (href, text) => { const a = el("a", null, text); a.href = href; if (!href.startsWith("#")) { a.target = "_blank"; a.rel = "noopener noreferrer"; } return a; };
  const num = (n) => n == null ? "–" : Number(n).toLocaleString("en-US");
  const human = (n) => n == null ? "–" : n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n);
  const secs = (n) => n == null ? "–" : n < 90 ? (n < 10 ? n.toFixed(1) : Math.round(n)) + " s" : Math.round(n / 60) + " min";
  const day = (t) => t ? new Date(t * 1000).toISOString().slice(0, 10) : "–";
  const RESULTS = [["verified", "Verified"], ["passed", "Passed, not counted"], ["turned_down", "Turned down"], ["waiting", "Waiting for Rattle"],
                   ["held", "Not ready for Rattle"], ["flagged", "Flagged"]];
  const label = (k) => (RESULTS.find(([r]) => r === k) || ["", k])[1];
  const COLUMNS = [["name", "Crate"], [null, "Repository"], [null, "Result"], ["downloads", "Downloads"], ["lines", "Lines"], ["unsafe", "Unsafe"], ["seconds", "Proof time"], ["at", "Last checked"]];
  const SIZES = [["", "any size"], ["100", "under 100 lines"], ["200", "100 to 199"], ["400", "200 to 399"], ["800", "400 to 799"], ["more", "800 and up"]];
  const TIERS = { likely: "looks likely to pass", possible: "could pass", needs_proof: "needs a proof written by hand", empty: "has no functions to check",
                  blocked: "uses something Rattle doesn't support yet", error: "couldn't be read" };
  const START = { q: "", result: "", size: "", sort: "downloads", order: "desc", page: 1 };
  let state = { ...START }, turn = 0, poll = null, back = "#/all", project = null;
  const book = $("book"), box = $("q");

  const pageOf = (r) => r.source === "crates" ? "#/crate/" + encodeURIComponent(r.name) : "#/repo/" + r.repo.split("/").map(encodeURIComponent).join("/");
  const pageOfId = (id, kind, name) => kind === "crate" ? "#/crate/" + encodeURIComponent(name) : "#/repo/" + id.split("/").map(encodeURIComponent).join("/");
  const hashOf = (s) => {
    const p = new URLSearchParams(); for (const k in START) if (String(s[k]) !== String(START[k])) p.set(k, s[k]);
    const text = p.toString(); return "#/all" + (text ? "?" + text : "");
  };
  // typing changes the address without adding a step to the browser's Back button
  function show(change, step = true) {
    state = { ...state, page: 1, ...change }; const to = hashOf(state);
    if (to === location.hash) return route();
    if (step) location.hash = to; else { history.replaceState(null, "", to); route(); }
  }

  async function ask(path, options) {
    const r = await fetch(path, options), body = await r.json().catch(() => ({}));
    return { ok: r.ok, code: r.status, body };
  }
  const trouble = (text = "The site didn't answer. Try again in a moment.") => el("div", "b-note", text);

  // ---------- the table ----------
  function drawFrame() {
    if (book.dataset.view === "all") return;
    book.dataset.view = "all";
    const bar = el("div", "b-bar"), chips = el("div", "chips"), size = el("select"); chips.id = "chips"; size.id = "size"; size.setAttribute("aria-label", "Size");
    chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Result");
    for (const [k, text] of [["", "All"], ...RESULTS]) {
      const b = el("button", "chip " + k, text); b.type = "button"; b.dataset.r = k; b.append(" ", el("b"));
      b.addEventListener("click", () => show({ result: k })); chips.append(b);
    }
    for (const [k, text] of SIZES) { const o = el("option", null, text); o.value = k; size.append(o); }
    size.addEventListener("change", () => show({ size: size.value }));
    bar.append(chips, size);
    const missing = el("div", "missing"); missing.id = "missing"; missing.hidden = true;
    const wrap = el("div", "b-wrap"), table = el("table"), head = el("tr"), thead = el("thead"), tbody = el("tbody"); tbody.id = "b-rows"; wrap.id = "b-wrap";
    for (const [k, text] of COLUMNS) {
      const th = el("th", "c-" + (k || text.toLowerCase())); th.scope = "col";
      if (k) { const b = el("button", null, text); b.type = "button"; b.addEventListener("click", () => show(state.sort === k ? { order: state.order === "desc" ? "asc" : "desc" } : { sort: k, order: k === "name" ? "asc" : "desc" })); th.dataset.sort = k; th.append(b); }
      else th.textContent = text;
      head.append(th);
    }
    thead.append(head); table.append(thead, tbody); wrap.append(table);
    const foot = el("div", "b-foot"); foot.id = "b-foot";
    book.replaceChildren(bar, missing, wrap, foot);
  }

  function line(r) {
    const tr = el("tr"), name = el("td", "c-name"), a = link(pageOf(r), r.name);
    name.append(a); if (r.version) name.append(" ", el("span", "ver", r.version));
    const result = el("td", "c-result"); result.append(el("span", "res " + r.result, label(r.result)));
    tr.append(name, el("td", "c-repository", r.repo), result);
    for (const [k, text] of [["downloads", human(r.downloads)], ["lines", num(r.lines)], ["unsafe", num(r.unsafe)], ["seconds", secs(r.seconds)], ["at", day(r.at)]]) tr.append(el("td", "c-" + k, text));
    tr.addEventListener("click", (e) => { if (!e.target.closest("a") && !String(getSelection())) location.hash = pageOf(r); });
    return tr;
  }

  async function table() {
    const mine = ++turn; drawFrame(); back = hashOf(state);
    for (const b of $("chips").children) { const on = b.dataset.r === state.result; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
    $("size").value = state.size; if (document.activeElement !== box) box.value = state.q;
    let r; try { r = await ask("api/crates?" + new URLSearchParams(state)); } catch (e) { r = { ok: false }; }
    if (mine !== turn) return;
    if (!r.ok) { $("b-rows").replaceChildren(); $("b-foot").replaceChildren(trouble()); return; }
    const d = r.body, every = Object.values(d.counts).reduce((a, b) => a + b, 0);
    for (const b of $("chips").children) b.querySelector("b").textContent = num(b.dataset.r ? d.counts[b.dataset.r] : every);
    for (const th of book.querySelectorAll("th[data-sort]")) { const on = th.dataset.sort === state.sort; th.setAttribute("aria-sort", !on ? "none" : state.order === "desc" ? "descending" : "ascending"); }
    $("b-rows").replaceChildren(...d.rows.map(line)); $("b-wrap").scrollTop = 0;
    const m = $("missing"); m.hidden = !d.missing; m.replaceChildren();
    if (d.missing) {
      const go = el("button", "go", "Check it"); go.type = "button"; go.addEventListener("click", () => submit(state.q));
      m.append(el("span", null, `We haven't checked ${d.missing.name} yet.`), go);
    }
    const foot = $("b-foot"), first = (d.page - 1) * 50 + 1;
    const step = (text, page, off) => { const b = el("button", null, text); b.type = "button"; b.disabled = off; b.addEventListener("click", () => show({ page })); return b; };
    foot.replaceChildren(el("span", null, d.total ? `${num(first)} to ${num(first + d.rows.length - 1)} of ${num(d.total)}` : "Nothing matches."),
      step("← Back", d.page - 1, d.page <= 1), step("Next →", d.page + 1, d.page >= d.pages));
  }

  // ---------- one page ----------
  function frame(...parts) {
    book.dataset.view = "one"; const page = el("div", "one"), home = link(back, back === "#/project" ? "← Your project" : back === "#/holders" ? "← Holders" : back === "#/watching" ? "← What you watch" : /^#\/(python|javascript)/.test(back) ? "← " + packages.LANGS[langOf(back)][0] : "← Rust"); home.className = "home"; page.append(home, ...parts); book.replaceChildren(page); book.scrollTop = 0;
  }
  const SAYS = {
    verified: () => "Rattle's compiler proved that this version has no undefined behaviour, whatever the input. It can still panic or give a wrong answer.",
    passed: () => "Rattle's compiler passed it, but we don't call it verified.",
    turned_down: () => "This version uses something that Rattle's compiler doesn't accept yet. That doesn't mean the crate has a bug.",
    waiting: () => "The scan didn't flag it, and it could go through Rattle. Those checks run every night on GitHub's machines.",
    held: () => "The scan didn't flag it, but it can't go through Rattle yet.",
    flagged: (r) => r.severity === "critical" ? "The scan found something that matches a known-malicious pattern. A person should look at it." : "The scan found something risky that a person should look at. It isn't proof of malware.",
  };
  function stage(name, state_, text, ...more) {
    const li = el("li", state_), body = el("div"); body.append(el("b", null, name), " ", el("span", null, text), ...more); li.append(body); return li;
  }
  function releases(list, shown) {                             // other versions of the crate that Rattle has answered on
    const some = (list || []).filter((o) => o.version !== shown); if (!some.length) return [];
    const ul = el("ul", "others");
    for (const o of some) { const li = el("li"); li.append(el("b", null, o.version), " ", el("span", "res " + o.result, label(o.result)), " ", el("span", "ver", day(o.at))); ul.append(li); }
    return [el("h3", null, shown ? "Other versions Rattle has checked" : "Versions Rattle has checked"), ul];
  }
  function crate(r) {
    const m = r.metrics || {}, name = m.crate || r.full_name, rt = m.rattle && !["error", "not_portable"].includes(m.rattle.status) ? m.rattle : null;
    const head = el("h2", null, name); if (m.version) head.append(" ", el("span", "ver", m.version));
    const verdict = el("p", "verdict " + r.result, label(r.result)), says = el("p", "says", SAYS[r.result](r));
    const steps = el("ol", "steps"), found = r.findings || [];
    const seen = el("div", "small"); for (const f of found.slice(0, 8)) seen.append(el("div", null, `${f.severity.toUpperCase()}  ${f.title}  ${f.path}${f.line ? ":" + f.line : ""}`));
    steps.append(stage("Scan", r.status === "flagged" ? "bad" : "good", r.status === "flagged" ? "flagged for a person to look at" : found.length ? "not flagged; it noted:" : "nothing to report", ...(found.length ? [seen] : [])));
    if (r.result === "held" || r.precheck) {
      const why = r.precheck ? r.precheck.reasons : r.status === "ready" ? ["Rattle 5 only gives Rattle crates that are published on crates.io"] : r.reasons;
      const list = el("div", "small"); for (const w of (why || []).slice(0, 6)) list.append(el("div", null, w.replace(/ \([DPR, ]+\)/, "")));
      const t = r.precheck && r.precheck.tier;
      steps.append(stage("Precheck", t === "likely" || t === "possible" ? "good" : "wait", t ? `an estimate: ${TIERS[t] || t}${(why || []).length && (t === "likely" || t === "possible") ? ". It noted:" : ""}` : "it can't go through Rattle yet", list));
    } else if (r.result === "waiting") steps.append(stage("Precheck", "wait", "next in line"));
    if (rt) {
      const ok = rt.status === "verified", said = el("div", "small"); for (const s of ok ? [] : r.said || []) said.append(el("div", null, s));
      steps.append(stage("Rattle", ok ? "good" : "wait", (ok ? "passed" : rt.status === "uncounted" ? "passed, not counted" : "turned down") + (rt.seconds != null ? ` in ${secs(rt.seconds)}` : "") + `, ${day(rt.checked_at)}`, said));
    } else if (r.result === "waiting") steps.append(stage("Rattle", "wait", "not run yet"));
    const facts = el("dl", "facts"), fact = (k, v) => { if (v != null && v !== "" && v !== "–") facts.append(el("dt", null, k), el("dd", null, v)); };
    fact("Downloads", m.downloads == null ? null : num(m.downloads)); fact("Stars", m.downloads == null ? num(r.stars) : null);
    fact("Lines of library source", num(m.src_lines ?? m.rs_lines)); fact("Uses of unsafe", num(m.unsafe));
    fact("Crates it needs", num(m.deps)); fact("License", r.license); fact("Scanned", day(r.scanned_at));
    if (rt) { fact("Rattle's commit", (rt.commit || "").slice(0, 9)); fact("Hash of what was checked", rt.workspace_sha256); }
    const links = el("p", "links"), others = releases(r.others, m.version);
    if (m.crate) links.append(link(`https://crates.io/crates/${encodeURIComponent(m.crate)}/${encodeURIComponent(m.version)}`, "crates.io"));
    if (/^https:\/\/github\.com\//.test(r.url)) links.append(link(r.sha ? `${r.url}/tree/${r.sha}${m.path ? "/" + m.path : ""}` : r.url, "Source on GitHub"));
    const copy = el("button", "go", "Copy link"); copy.type = "button";
    copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(location.href); copy.textContent = "Copied"; } catch (e) { copy.textContent = "Copy it from the address bar"; } setTimeout(() => { copy.textContent = "Copy link"; }, 1800); });
    links.append(copy); if (m.crate) links.append(watch.button("rust", name));
    frame(head, verdict, says, holders.crate(r, name), steps, ...holders.beside(r.beside), ...others, m.crate ? evidence.versions("rust", name) : "", facts, links);
    document.title = `${name} · Rattle 5`;
  }
  async function one(kind, name) {
    const mine = ++turn; let r;
    try { r = await ask(`api/crate?${kind}=${encodeURIComponent(name)}`); } catch (e) { r = { ok: false }; }
    if (mine !== turn) return;
    if (r.ok) return crate(r.body);
    if (r.code !== 404) return frame(trouble());
    const go = el("button", "go", "Check it"); go.type = "button"; go.addEventListener("click", () => submit(name));
    const others = [...holders.beside(r.body.beside), ...releases(r.body.others)];
    frame(el("h2", null, name), ...others, el("p", "says", others.length ? "We haven't scanned its newest version yet." : "We haven't checked this one yet."), go);
  }

  // ---------- a check under way ----------
  function finished(e) {
    location.replace(e.ids.length === 1 ? (e.kind === "crate" ? pageOfId("", "crate", e.name) : pageOfId(e.ids[0].split(" › ")[0], e.ids[0].includes(" › ") ? "table" : "repo")) : hashOf({ ...START, q: e.name }));
  }
  function arrive(e) {
    if (packages.LANGS[e.kind]) return location.replace(packages.pageOf(e.kind, e.ids[0] || e.name));
                                     // one repository can hold several crates: then the table lists them
    if (e.kind === "repo" && (e.ids.length !== 1 || e.ids[0].includes(" › "))) location.replace(hashOf({ ...START, q: e.name })); else finished(e);
  }
  async function submit(text, language) {
    const mine = ++turn; let r;
    try { r = await ask("api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ target: text, language }) }); } catch (e) { r = { ok: false, body: {} }; }
    if (mine !== turn) return;
    if (!r.ok) return frame(el("h2", null, text.slice(0, 80)), trouble(r.body.error));
    if (r.body.state === "done") return arrive(r.body);
    location.hash = "#/check/" + r.body.key;
  }
  function draw(e) {
    const steps = el("ol", "steps"), other = !!packages.LANGS[e.kind], waiting = e.state === "waiting", failed = e.state === "failed";
    if (failed) steps.append(stage("Not checked", "bad", e.note));
    else steps.append(stage("In line", waiting ? "wait now" : "good", waiting ? e.note || (e.place > 1 ? `${e.place - 1} ahead of it` : "next") : "done"),
                      stage(other ? "Read" : "Scan", waiting ? "wait" : "wait now", waiting ? other ? "looks for what it can reach, and what's new since the release before" : "looks for signs of malware" : "reading its files now"));
    const more = el("p", "links"), live = link("#/", "Watch the live scan"); if (!failed) more.append(live);
    frame(el("h2", null, e.name), el("p", "says", failed ? "" : "We read the code. We never run it. This page shows the answer as soon as it's in."), steps, more);
  }
  async function follow(key) {
    const mine = ++turn;
    const look = async () => {
      let r; try { r = await ask("api/check?key=" + encodeURIComponent(key)); } catch (e) { r = null; }
      if (mine !== turn) return;
      if (r && r.ok) { if (r.body.state === "done") return arrive(r.body); draw(r.body); if (r.body.state === "failed") return; }
      else if (r && r.code === 404) { const name = key.replace(/^\w+:/, ""), lang = key.split(":")[0]; if (packages.LANGS[lang]) return packages.one(lang, name); return one(key.startsWith("repo:") ? "repo" : "crate", name); }
      poll = setTimeout(look, 1500);
    };
    look();
  }

  // ---------- a visitor's own project ----------
  const GROUPS = [["flagged", "Flagged"], ["verified", "Verified"], ["other", "Different version"], ["passed", "Passed, not counted"], ["turned_down", "Turned down"],
                  ["waiting", "Waiting for Rattle"], ["held", "Not ready for Rattle"], ["unknown", "Not scanned yet"]];
  const ELSE = { verified: "is verified", passed: "passed, not counted", turned_down: "was turned down", waiting: "is waiting for Rattle", held: "isn't ready for Rattle", flagged: "was flagged" };
  const percent = (n, all) => !n ? "0%" : n / all < 0.01 ? "under 1%" : Math.floor(100 * n / all) + "%";
  async function open(text, name) {
    const lock = readLock(text);
    if (!lock.packages.length) {
      return drop(/^\[(package|workspace|dependencies)\]/m.test(text) ? "That looks like Cargo.toml. We need Cargo.lock, which sits next to it." :
        lock.left ? "None of the packages in that file come from crates.io, PyPI or npm, so there's nothing to look up." : "We couldn't find a list of packages in that. It takes Cargo.lock, package-lock.json, poetry.lock, uv.lock or requirements.txt.");
    }
    const mine = ++turn; let r;
    try { r = await ask("api/project", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ packages: lock.packages, language: lock.language }) }); } catch (e) { r = { ok: false, body: {} }; }
    if (mine !== turn) return;
    if (!r.ok) return drop(r.body.error || "The site didn't answer. Try again in a moment.", text);
    if (lock.language !== "rust") {
      project = { name, left: lock.left, language: lock.language, rows: lock.packages.map(([crate, version], i) => ({ crate, version, had: r.body.packages[i], group: r.body.packages[i] ? r.body.packages[i].result : "unknown" })) };
      return report();
    }
    const rows = lock.packages.map(([crate, version], i) => {
      const had = r.body.packages[i]; return { crate, version, had, group: !had ? "unknown" : had.version === version ? had.result : "other" };
    });
    project = { name, rows, left: lock.left, only: "" }; report();
  }
  async function take(file) {
    if (!file) return;
    if (file.size > 5e6) return drop("That file is too big for this page.");
    open(await file.text(), "Your project");
  }
  function page(...parts) { book.dataset.view = "project"; const p = el("div", "one project"); p.append(...parts); book.replaceChildren(p); book.scrollTop = 0; }
  function drop(problem, pasted = "") {                                   // the form that takes the file
    const zone = el("label", "zone"), file = el("input"), text = el("textarea"), look = el("button", "go", "Look them up"), example = el("button", "go", "Try it with tokio"), row = el("p", "links");
    file.type = "file"; file.id = "lock-file"; file.addEventListener("change", () => take(file.files[0]));
    zone.append(file, el("b", null, "Choose your lock file"), el("span", null, "or drop it on this page"));
    text.id = "lock-text"; text.placeholder = "Or paste what's in it here"; text.setAttribute("aria-label", "The contents of your lock file"); text.spellcheck = false; text.value = pasted;
    look.type = example.type = "button"; look.addEventListener("click", () => open(text.value, "Your project"));
    example.addEventListener("click", async () => { const mine = ++turn; try { const r = await fetch("example.lock"); if (!r.ok) throw 0; const t = await r.text(); if (mine === turn) open(t, "tokio 1.55.0"); } catch (e) { if (mine === turn) drop("The site didn't answer. Try again in a moment."); } });
    row.append(look, example); const alone = el("button", "go", "Check it without sending anything"); alone.type = "button"; alone.hidden = true; evidence.ready().then((yes) => { alone.hidden = !yes; }); row.append(alone);
    alone.addEventListener("click", async () => { const back = el("button", "go", "Check another"), t = text.value; back.type = "button"; back.addEventListener("click", () => drop()); turn++; await evidence.stayHere(t, page, back); });
    const warn = problem ? [el("p", "problem", problem)] : []; if (problem) warn[0].setAttribute("role", "alert");
    page(el("h2", null, "Check your project"), el("p", "says", "See what we know about every package your project uses. For Rust we need Cargo.lock. For Python, poetry.lock, uv.lock or requirements.txt. For JavaScript, package-lock.json."),
      ...warn, zone, text, row, el("p", "says small", "Your browser reads the file. It sends us only the names and versions of packages from crates.io, PyPI and npm, and we don't keep them. Checked without sending anything, it's compared here with a list that we give everyone: paste the file for that."));
  }
  function report() {
    if (project.language) return packages.report(project, () => { project = null; drop(); });
    const { name, rows, left } = project, count = {}, total = rows.length;
    for (const r of rows) count[r.group] = (count[r.group] || 0) + 1;
    const shown = GROUPS.filter(([k]) => count[k]), yes = count.verified || 0, title = `${num(yes)} of ${num(total)} package${total === 1 ? "" : "s"} verified`;
    const bar = el("div", "meter"); bar.setAttribute("aria-hidden", "true");
    for (const [k] of shown) { const part = el("i", k); part.style.flexGrow = count[k]; bar.append(part); }
    const chips = el("div", "chips"), list = el("tbody"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Result");
    const fill = () => {
      for (const b of chips.children) { const on = b.dataset.r === project.only; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
      const order = GROUPS.map(([k]) => k), some = rows.filter((r) => !project.only || r.group === project.only);
      some.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group) || (a.group === "other" ? order.indexOf(a.had.result) - order.indexOf(b.had.result) : 0) || ((b.had || {}).downloads || 0) - ((a.had || {}).downloads || 0) || a.crate.localeCompare(b.crate));
      list.replaceChildren(...some.map((r) => {
        const tr = el("tr"), to = "#/crate/" + encodeURIComponent(r.crate), crate = el("td", "c-name"), result = el("td", "c-result");
        crate.append(link(to, r.crate), " ", el("span", "ver", r.version));
        result.append(r.group === "other" ? el("span", "res other", `${r.had.version} ${ELSE[r.had.result]}`) : el("span", "res " + r.group, GROUPS.find(([k]) => k === r.group)[1]));
        tr.append(crate, result, el("td", "c-downloads", r.had ? human(r.had.downloads) : "–"));
        tr.addEventListener("click", (e) => { if (!e.target.closest("a") && !String(getSelection())) location.hash = to; });
        return tr;
      }));
    };
    for (const [k, text] of [["", "All"], ...shown]) {
      const b = el("button", "chip", text); b.type = "button"; b.dataset.r = k; b.append(" ", el("b", null, num(k ? count[k] : total))); b.addEventListener("click", () => { project.only = k; fill(); }); chips.append(b);
    }
    const table = el("table"), head = el("tr"), thead = el("thead");
    for (const [c, text] of [["c-name", "Package"], ["c-result", "Result"], ["c-downloads", "Downloads"]]) { const th = el("th", c, text); th.scope = "col"; head.append(th); }
    thead.append(head); table.append(thead, list);
    const again = el("button", "go", "Check another"), copy = el("button", "go", "Copy summary"), row = el("p", "links"); again.type = copy.type = "button";
    again.addEventListener("click", () => { project = null; drop(); });
    copy.addEventListener("click", async () => {
      const said = `${name}: ${title}.\n` + shown.filter(([k]) => k !== "verified").map(([k, text]) => `${text}: ${num(count[k])}`).join("\n") + `\n${location.origin}${location.pathname}#/project`;
      try { await navigator.clipboard.writeText(said); copy.textContent = "Copied"; } catch (e) { copy.textContent = "Couldn't copy"; } setTimeout(() => { copy.textContent = "Copy summary"; }, 1800);
    });
    row.append(copy, again, watch.all("rust", rows.map((r) => r.crate)));
    const notes = [`That's ${percent(yes, total)} of the packages it gets from crates.io, at exactly the versions it uses.`];
    if (left) notes.push(`${num(left)} other${left === 1 ? " is" : "s are"} the project's own or from somewhere else, so we didn't look ${left === 1 ? "it" : "them"} up.`);
    page(el("p", "name", name), el("h2", null, title), bar, el("p", "says", notes.join(" ")), holders.project(rows.filter((r) => r.group === "unknown").map((r) => r.crate).filter((c, i, all) => all.indexOf(c) === i)), row, chips, table,
      el("p", "says small", "Verified means Rattle's compiler proved the package has no undefined behaviour, checked on its own with its default features on 64-bit Linux. It doesn't prove that the whole project is safe. Open a package to see more, or to ask for a scan if we don't have it."));
    fill();
  }
  function own() { turn++; back = "#/project"; document.title = "Your project · Rattle 5"; if (project) report(); else drop(); }
  const here = () => location.hash.startsWith("#/project");    // a dropped file must not replace the page
  addEventListener("dragover", (e) => { if (here()) { e.preventDefault(); book.classList.add("over"); } });
  addEventListener("dragleave", (e) => { if (!e.relatedTarget) book.classList.remove("over"); });
  addEventListener("drop", (e) => { book.classList.remove("over"); if (here()) { e.preventDefault(); take(e.dataTransfer.files[0]); } });

  const watch = makeWatch({ el, link, num, day, trouble, take: (...parts) => page(...parts) });
  const research = makeResearch({ el, link, num, day, trouble, take: (...parts) => page(...parts) });
  const evidence = makeEvidence({ el, link, num, day, trouble, frame });
  const holders = makeHolders({ el, link, num, human, ask, label, trouble, submit, take: (...parts) => page(...parts) });
  const packages = makePackages({ el, link, num, human, ask, trouble, submit, frame, page, day, stage, versions: (l, n) => evidence.versions(l, n), route: () => route(), holders: () => holders, watch });
  const atlas = makeMap({ el, link, num, human, trouble, label, packages: () => packages });
  const langOf = (h) => (h.match(/^#\/(python|javascript)\b/) || [])[1];

  // ---------- which of them to show ----------
  function route() {
    clearTimeout(poll);
    const h = location.hash, live = !/^#\/(all|crate|repo|check|project|holders|funding|watching|numbers|python|javascript|agents|map|receipt)\b/.test(h), chart = /^#\/map\b/.test(h), mine = /^#\/(project|watching)\b/.test(h), votes = /^#\/(holders|funding)\b/.test(h), lang = langOf(h) || langOf("#/" + (h.match(/^#\/check\/(\w+)/) || [])[1]), robots = h.startsWith("#/agents"), part = (s) => { try { return decodeURIComponent(s); } catch (e) { return s; } };
    document.body.classList.toggle("book-view", !live); book.hidden = live; document.querySelector("main").hidden = !live;
    for (const [id, on] of [["v-live", live], ["v-all", !live && !mine && !votes && !lang && !robots && !chart], ["v-map", chart], ["v-python", lang === "python"], ["v-javascript", lang === "javascript"], ["v-agents", robots], ["v-project", mine], ["v-holders", votes]]) {
      $(id).classList.toggle("on", on); if (on) { $(id).setAttribute("aria-current", "page"); const row = $(id).parentNode; if (row.scrollWidth > row.clientWidth) row.scrollLeft = $(id).offsetLeft - row.offsetLeft - 40; } else $(id).removeAttribute("aria-current");
    }
    document.title = "Rattle 5 · repository verifier";
    packages.stop(); atlas.stop(); document.body.classList.toggle("map-view", chart);
    if (live) { turn++; return; }
    if (chart) { turn++; back = "#/map"; return atlas.show(h.slice(5).replace(/^\//, "")); }
    if (h.startsWith("#/receipt/")) { turn++; return evidence.receipt(h.slice(10)); }
    if (robots) { turn++; return packages.agents(); }
    if (langOf(h)) {
      turn++; const rest = h.slice(2 + lang.length);
      if (rest.startsWith("/") && rest.length > 1) { if (langOf(back) !== lang) back = "#/" + lang; return packages.one(lang, rest.slice(1).split("/").map(part).join("/")); }
      packages.list(lang, rest.slice(rest.indexOf("?") < 0 ? rest.length : rest.indexOf("?") + 1)); back = h; return;
    }
    if (h.startsWith("#/watching")) { turn++; back = "#/watching"; document.title = "What you watch · Rattle 5"; return watch.show(); }
    if (mine) return own();
    if (h.startsWith("#/numbers")) { turn++; back = "#/all"; document.title = "The numbers · Rattle 5"; return research.show(); }
    if (h.startsWith("#/funding")) { turn++; back = "#/holders"; document.title = "Research · Rattle 5"; return holders.funding(); }
    if (votes) { turn++; back = "#/holders"; document.title = "Holders · Rattle 5"; return holders.show(); }
    if (h.startsWith("#/all")) {
      const p = new URLSearchParams(h.slice(h.indexOf("?") < 0 ? h.length : h.indexOf("?") + 1)); state = { ...START };
      for (const k in START) if (p.has(k)) state[k] = p.get(k);
      state.page = Math.max(1, parseInt(state.page, 10) || 1); table();
    } else if (h.startsWith("#/crate/")) one("crate", part(h.slice(8)));
    else if (h.startsWith("#/repo/")) one("repo", h.slice(7).split("/").map(part).join("/"));
    else follow(part(h.slice(8)));
  }

  let typing = null;
  box.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => find(box.value.trim(), !/^#\/(all|python(?!\/)|javascript(?!\/))/.test(location.hash)), 220); });
  const find = (q, step = true) => { if (/^#\/map\b/.test(location.hash)) return atlas.search(q, step === "enter"); const lang = langOf(location.hash); if (lang) packages.search(lang, q, step); else show({ q }, step); };
  $("find").addEventListener("submit", (e) => {
    e.preventDefault(); clearTimeout(typing); const text = box.value.trim(); if (!text) return find("");
    if (/[/:]/.test(text) && !/^@[\w.~-]+\/[\w.~-]*$/.test(text)) submit(text); else find(text, /^#\/map\b/.test(location.hash) ? "enter" : true);          // a link goes straight to its answer
  });
  addEventListener("hashchange", route);
  fetch("api/crates?page=1").then((r) => r.json()).then((d) => { $("v-count").textContent = num(d.total); }).catch(() => {});
  route();
})();
