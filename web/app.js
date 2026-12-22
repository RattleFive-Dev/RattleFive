(() => {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const term = $("term"), log = $("log");
  const MAX_LINES = 1500;
  const human = (n) => n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n);
  let registry = { lists: {}, counts: {}, precheck: {}, prechecks: [], repair: {}, repairs: [] }, tab = "ready";

  // tells the loading screen (snakes.js) what has arrived
  const arrived = (step, text) => window.dispatchEvent(new CustomEvent("r5:loaded", { detail: { step, text } }));

  // ---------- paced rendering ----------
  const pending = [];
  let typing = null;
  const KEEP = 160;                       // lines of a long backlog worth showing
  function pump() {
    if (pending.length <= 40) {
      if (pending.length) handle(pending.shift(), pending.length < 6);
      setTimeout(pump, 38); return;
    }
    // a backlog: only its last lines and its latest file, target and counts matter, a few at a time so nothing stutters
    const last = {}, lines = [];
    for (const ev of pending) if (ev.kind === "log") lines.push(ev); else last[ev.kind] = ev;
    pending.length = 0;
    const todo = [...lines.slice(-KEEP), ...Object.values(last)];
    const some = () => {
      const until = performance.now() + 4;
      bulk = true; while (todo.length && performance.now() < until) handle(todo.shift(), false); bulk = false;
      if (todo.length) requestAnimationFrame(some); else { term.scrollTop = term.scrollHeight; pump(); }
    };
    some();
  }
  let bulk = false;

  function nearBottom() { return term.scrollHeight - term.scrollTop - term.clientHeight < 80; }

  function addLine(ev, animate) {
    const stick = !bulk && nearBottom();                  // measuring forces a layout, so not for every line of a backlog
    const d = new Date(ev.t * 1000);
    const ts = d.toTimeString().slice(0, 8);
    const ln = el("div", "ln " + (ev.tone || ""));
    if (ev.tag === "rattle5" && ev.tone === "bold" && /^target/.test(ev.text)) ln.classList.add("sep");
    ln.append(el("span", "ts", ts), el("span", "tag", ev.tag || ""));
    const tx = el("span", "tx", animate ? "" : ev.text);
    ln.append(tx);
    log.append(ln);
    while (log.childElementCount > MAX_LINES) log.firstElementChild.remove();
    if (animate) {
      if (typing) typing();
      let i = 0; const s = ev.text; let stop = false;
      typing = () => { stop = true; tx.textContent = s; };
      const step = () => {
        if (stop) return;
        i = Math.min(s.length, i + 3); tx.textContent = s.slice(0, i);
        if (stick) term.scrollTop = term.scrollHeight;
        if (i < s.length) requestAnimationFrame(step); else typing = null;
      };
      step();
    }
    if (stick) term.scrollTop = term.scrollHeight;
  }

  function showFile(ev) {
    $("c-path").textContent = ev.path;
    const ctx = $("c-ctx");
    ctx.textContent = ev.context === "build" ? "build-time code" : "source";
    ctx.className = "badge" + (ev.context === "build" ? " build" : "");
    $("c-lines").textContent = ev.lines + " lines";
    const body = $("c-body");
    body.replaceChildren();
    const sweep = el("div", "sweep"); body.append(sweep);
    const hits = new Set(ev.hits || []);
    for (const [n, s] of ev.snippet) {
      const row = el("div", "cl" + (hits.has(n) ? " hit" : ""));
      row.append(el("span", "n", String(n)), el("span", "s", s));
      body.append(row);
    }
    if (!ev.snippet.length) body.append(el("div", "code-empty", "(empty file)"));
    const first = body.querySelector(".hit");
    body.scrollTop = first ? first.offsetTop - body.clientHeight / 2 : 0;  // scrollIntoView would move the whole page on phones
    requestAnimationFrame(() => sweep.classList.add("run"));
  }

  function showTarget(ev) {
    const t = $("target"); t.replaceChildren();
    const name = el("div", "name"); const a = el("a", null, ev.full_name);
    a.href = ev.url; a.target = "_blank"; a.rel = "noopener noreferrer"; name.append(a);
    t.append(name, el("div", "meta", ev.downloads != null
      ? `⬇ ${human(ev.downloads)} downloads   crate ${ev.crate}   from crates.io`
      : `★ ${ev.stars}   ${ev.license}   ${ev.size_kb} KB`));
    if (ev.description) t.append(el("div", "desc", ev.description));
  }

  function setStats(ev) {
    const c = ev.counts || {};
    for (const k of ["scanned", "ready", "flagged", "unverifiable", "verified"]) $("n-" + k).textContent = c[k] ?? 0;
    if (ev.precheck) setPrecheck(ev.precheck);
    if (ev.api_remaining != null) $("n-api").textContent = `${ev.api_remaining}/${ev.api_limit}`;
    const st = $("state"); st.textContent = ev.state || "idle"; st.className = "pill " + (ev.state || "");
  }

  function handle(ev, animate) {
    if (ev.kind === "log") addLine(ev, animate);
    else if (ev.kind === "file") showFile(ev);
    else if (ev.kind === "repo") showTarget(ev);
    else if (ev.kind === "stats") setStats(ev);
    else if (ev.kind === "verdict") refreshRegistry();
  }

  // ---------- precheck ----------
  const TIERS = [["likely", "Looks likely"], ["possible", "Possible"], ["needs_proof", "Needs a written proof"],
                 ["empty", "No functions to check"], ["blocked", "Not supported yet"], ["error", "Could not be read"]];
  const num = (n) => (n ?? 0).toLocaleString("en-US");
  const tierName = (t) => (TIERS.find(([k]) => k === t) || TIERS[5])[1];

  // the terminal's queue can deliver an older count after a newer one
  function setPrecheck(c) {
    const behind = (registry.precheck.checked ?? 0) - (c.checked ?? 0);
    if (behind > 0 && behind < 1000) return;
    registry.precheck = c;
    $("n-prechecked").textContent = num(c.checked);
    $("tabs").querySelector('[data-k="precheck"] span').textContent = num(c.checked);
    if (tab === "precheck") drawTally();
  }

  function drawTally() {
    const box = $("tally"), c = registry.precheck; if (!box) return;
    box.querySelector(".t-head b").textContent = `${num(c.checked)} of ${num(c.total)}`;
    for (const [k] of TIERS) {
      const line = box.querySelector(`[data-t="${k}"]`), share = c.checked ? (c[k] ?? 0) / c.checked : 0;
      line.querySelector("b").textContent = num(c[k]);
      line.querySelector("rect").setAttribute("width", String(Math.round(share * 1000)));
    }
  }

  function precheckRow(p) {
    const row = el("div", "row"), top = el("div", "top");
    top.append(el("span", "tier " + p.tier, tierName(p.tier)), el("span", "rn", p.crate || p.full_name), el("span", "rm", p.version));
    row.append(top);
    if ((p.reasons || []).length) row.append(el("div", "why", p.reasons.slice(0, 4).join(" · ")));
    if (p.library && p.library !== p.tier) row.append(el("div", "why", `without its unit tests: ${tierName(p.library).toLowerCase()}`));
    return row;
  }

  function tallyLine(k, label) {
    const line = el("div", "t-line t-" + k); line.dataset.t = k;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), bar = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    svg.setAttribute("viewBox", "0 0 1000 6"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    bar.setAttribute("height", "6"); svg.append(bar);
    line.append(el("span", null, label), svg, el("b"));
    return line;
  }

  function renderPrecheck(rows) {
    const box = el("div", "tally"); box.id = "tally";
    const head = el("p", "t-head"); head.append(el("b"), document.createTextNode(" ready crates read")); box.append(head);
    for (const [k, label] of TIERS) box.append(tallyLine(k, label));
    box.append(el("p", "t-note", "An estimate from reading the source against Rattle's documented limits. It decides which crates are tried first. Only Rattle itself can verify one."));
    const list = el("div"); list.id = "prelist"; list.append(...registry.prechecks.map(precheckRow));
    rows.append(box, list); drawTally();
  }

  function onPrecheck(ev) {
    setPrecheck(ev.precheck);
    if (registry.prechecks.some((p) => p.full_name === ev.last.full_name)) return;
    registry.prechecks.unshift(ev.last); registry.prechecks.length = Math.min(registry.prechecks.length, 100);
    const list = $("prelist"); if (!list) return;
    list.prepend(precheckRow(ev.last)); while (list.childElementCount > 100) list.lastElementChild.remove();
  }

  // ---------- repair ----------
  const EDITS = {
    clone_from: ["removed its own clone_from", "The standard clone_from takes its place. The value is the same; it may allocate more."],
    fold: ["removed its own Iterator::fold", "The standard fold takes its place and calls next. The result is the same if the author's version agrees with next; it may be slower."],
    include_bytes: ["wrote an included file into the source", "The same bytes, spelled out, because Rattle has no include_bytes!."],
    include_str: ["made an included file's path relative", "The same file, named without env!."],
  };
  const AFTER = [["likely", "Looks likely"], ["possible", "Possible"], ["needs_proof", "Needs a written proof"], ["blocked", "Still not supported"]];
  const diffs = new Map();

  function drawRepairTally() {
    const box = $("rtally"), c = registry.repair; if (!box) return;
    box.querySelector(".t-head b").textContent = `${num(c.fixed)} of ${num(c.tried)}`;
    for (const [k] of AFTER) {
      const line = box.querySelector(`[data-t="${k}"]`), n = k === "blocked" ? (c.tried ?? 0) - (c.fixed ?? 0) : c[k];
      line.querySelector("b").textContent = num(n);
      line.querySelector("rect").setAttribute("width", String(Math.round((c.tried ? n / c.tried : 0) * 1000)));
    }
    box.querySelector(".t-done b").textContent = num(c.verified);
  }

  function drawDiff(box, text) {
    const lines = text.split("\n"), most = 400;
    const pre = el("pre", "diff");
    for (const l of lines.slice(0, most)) {
      const kind = /^(\+\+\+|---) /.test(l) ? "file" : l[0] === "+" ? "add" : l[0] === "-" ? "del" : l[0] === "@" ? "at" : "";
      pre.append(el("span", kind, (l.length > 400 ? l.slice(0, 400) + " …" : l) + "\n"));
    }
    box.replaceChildren(pre);
    if (lines.length > most) box.append(el("div", "p", `${num(lines.length - most)} more lines not shown`));
  }

  function repairDetails(r) {
    const det = el("div", "detail");
    for (const k of r.rules) if (EDITS[k]) det.append(el("div", "p", EDITS[k][1]));
    if ((r.after_reasons || []).length) det.append(el("div", "p", "Left for Rattle: " + r.after_reasons.join(" · ")));
    const box = el("div", "diffbox", "loading the edit…"), key = `${r.crate} ${r.version}`; det.append(box);
    if (diffs.has(key)) drawDiff(box, diffs.get(key));
    else fetch("api/repair/" + encodeURIComponent(r.crate)).then((x) => { if (!x.ok) throw x; return x.json(); })
      .then((d) => { diffs.set(key, d.diff); drawDiff(box, d.diff); }).catch(() => { box.textContent = "The edit could not be loaded."; });
    det.append(el("div", "p hash", "edit sha256 " + r.diff_sha256), el("div", "p hash", "original crate sha256 " + r.original_sha256));
    const a = el("a", null, `crates.io: ${r.crate} ${r.version}`);
    a.href = `https://crates.io/crates/${encodeURIComponent(r.crate)}/${encodeURIComponent(r.version)}`; a.target = "_blank"; a.rel = "noopener noreferrer";
    det.append(a);
    return det;
  }

  function repairRow(r) {
    const row = el("div", "row"), top = el("div", "top"), id = "repair " + r.full_name;
    top.append(el("span", "rn", r.crate), el("span", "tier was", "not supported yet →"), el("span", "tier " + r.after, tierName(r.after).toLowerCase()),
               el("span", "rm", `${r.version} · ⬇${human(r.downloads ?? 0)}`));
    row.append(top, el("div", "why", `${r.edits} edit${r.edits > 1 ? "s" : ""}: ${r.rules.map((k) => (EDITS[k] || [k])[0]).join(", ")}`));
    const show = () => { row.classList.add("open"); if (!row.querySelector(".detail")) row.append(repairDetails(r)); };
    if (opened.has(id)) show();
    row.addEventListener("click", (e) => {
      if (e.target.closest("a, .detail")) return;
      if (opened.delete(id)) row.classList.remove("open"); else { opened.add(id); show(); }
    });
    return row;
  }

  function renderRepair(rows) {
    const box = el("div", "tally"); box.id = "rtally";
    const head = el("p", "t-head"); head.append(el("b"), document.createTextNode(" crates tried are no longer blocked after small edits")); box.append(head);
    for (const [k, label] of AFTER) box.append(tallyLine(k, label));
    const done = el("p", "t-done"); done.append(document.createTextNode("Repaired and verified by Rattle: "), el("b")); box.append(done);
    box.append(el("p", "t-note", "Each edit takes out something Rattle doesn't support, then the precheck reads the crate again. These are estimates: nothing here has been compiled or run. A repair counts only when Rattle verifies it. Open a crate to see the exact change."));
    const list = el("div"); list.id = "replist"; list.append(...registry.repairs.map(repairRow));
    rows.append(box, list); drawRepairTally();
  }

  function onRepair(ev) {
    registry.repair = ev.repair;
    $("tabs").querySelector('[data-k="repair"] span').textContent = num(ev.repair.fixed);
    if (ev.last) {
      registry.repairs = [ev.last, ...registry.repairs.filter((r) => r.full_name !== ev.last.full_name)].sort((a, b) => (b.downloads ?? 0) - (a.downloads ?? 0));
      const list = $("replist"), at = registry.repairs.indexOf(ev.last);
      if (list && list.childElementCount === registry.repairs.length - 1) list.insertBefore(repairRow(ev.last), list.children[at] || null);
    }
    drawRepairTally();
  }

  // ---------- compiler ----------
  function compilerBox(c) {
    const box = el("div", "tally compiler");
    const head = el("p", "t-head"); head.append(el("b", null, "Rattle's compiler is built"), document.createTextNode(` · ${c.built} · from Anthropic's source at `));
    const a = el("a", null, c.commit.slice(0, 7)); a.href = "https://github.com/anthropics/rattle/tree/" + c.commit; a.target = "_blank"; a.rel = "noopener noreferrer";
    head.append(a); box.append(head, el("p", "sha", "sha256 " + c.sha256));
    const done = el("p", "t-done"); done.append(document.createTextNode("Crates checked by it: "), el("b", null, num(c.checked))); box.append(done);
    box.append(el("p", "t-note", "Rattle's build is reproducible: build the same commit yourself and you should get the same SHA-256. " + (c.checked
      ? `Last result ${new Date(c.last_checked * 1000).toISOString().slice(0, 16).replace("T", " ")} UTC.`
      : "The first crate checks run on GitHub's machines, away from this site.")));
    const runs = el("a", null, "See the checks and their logs on GitHub"); runs.href = "https://github.com/RattleFive-Dev/RattleFive/actions/workflows/check-crates.yml"; runs.target = "_blank"; runs.rel = "noopener noreferrer";
    box.append(runs);
    return box;
  }
  $("cc").addEventListener("click", () => { tab = "verified"; renderRegistry(); $("tabs").scrollIntoView({ block: innerWidth <= 980 ? "start" : "nearest" }); });

  // ---------- registry ----------
  let refreshTimer = null;
  function refreshRegistry() {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(async () => {
      try {
        const fresh = await (await fetch("api/registry")).json(), had = registry.precheck;
        registry = { precheck: {}, prechecks: [], repair: {}, repairs: [], ...fresh, precheck: had }; setPrecheck(fresh.precheck || {}); renderRegistry();
        arrived("registry", `registry: ${(registry.counts.scanned ?? 0).toLocaleString("en-US")} scanned`);
      } catch (e) { arrived("registry", "registry unavailable"); }
    }, 250);
  }

  function renderRegistry() {
    for (const b of $("tabs").children) {
      const k = b.dataset.k; b.classList.toggle("on", k === tab);
      b.querySelector("span").textContent = k === "precheck" ? num(registry.precheck.checked) : k === "repair" ? num(registry.repair.fixed) : registry.counts[k] ?? 0;
    }
    const rows = $("rows"), at = rows.scrollTop; rows.replaceChildren();
    if (tab === "precheck") { renderPrecheck(rows); rows.scrollTop = at; return; }
    if (tab === "repair") { renderRepair(rows); rows.scrollTop = at; return; }
    $("cc").hidden = !registry.compiler;
    if (tab === "verified" && registry.compiler) rows.append(compilerBox(registry.compiler));
    const list = (registry.lists[tab] || []);
    if (!list.length) {
      const msg = { verified: "Nothing verified yet. Crates appear here only after Rattle's compiler passes them.",
                    ready: "Clean, in-scope crates land here and wait for a check on the Rattle build machine.",
                    flagged: "No repository has been flagged by the security scan.",
                    unverifiable: "Clean repositories that cannot go through Rattle yet land here, with the reasons." }[tab];
      rows.append(el("div", "empty", msg)); return;
    }
    if (tab === "flagged") rows.append(el("div", "legend", "CRITICAL matches a known-malicious pattern. HIGH is risky build-time behaviour, often legitimate (for example downloading a library) and not confirmed malicious. Flagged repositories never go to Rattle."));
    for (const r of list) rows.append(crateRow(r));
    rows.scrollTop = at;
  }

  const opened = new Set();               // rows stay open when the list is drawn again
  function crateRow(r) {
      const row = el("div", "row");
      const top = el("div", "top");
      if (r.severity) top.append(el("span", "sev " + r.severity, r.severity));
      top.append(el("span", "rn", r.full_name));
      if (r.precheck && r.status === "ready") top.append(el("span", "tier " + r.precheck, "precheck: " + tierName(r.precheck).toLowerCase()));
      const m0 = r.metrics || {};
      const pop = m0.downloads != null ? `⬇${human(m0.downloads)}` : `★${r.stars}`;
      top.append(el("span", "rm", `${r.license} · ${pop} · ${(r.sha || "").slice(0, 7) || "no commit"}`));
      row.append(top, el("div", "why", (r.reasons || []).join(" · ")));
      const show = () => { row.classList.add("open"); if (!row.querySelector(".detail")) row.append(details(r)); };
      if (opened.has(r.full_name)) show();
      row.addEventListener("click", (e) => {
        if (e.target.tagName === "A") return;
        if (opened.delete(r.full_name)) row.classList.remove("open"); else { opened.add(r.full_name); show(); }
      });
      return row;
  }

  // built only when a row is opened
  function details(r) {
      const det = el("div", "detail");
      const notable = (r.findings || []).filter(f => f.severity !== "info");
      if (notable.length) for (const f of notable.slice(0, 12)) {
        const line = el("div", "f", `${f.severity.toUpperCase()}  ${f.title} `);
        line.append(el("span", "p", f.line ? `${f.path}:${f.line}` : f.path));
        det.append(line);
        if (f.evidence) det.append(el("div", "p", "    " + f.evidence));
      } else det.append(el("div", "p", "No findings."));
      const m = r.metrics || {};
      if (m.rattle) {
        const rt = m.rattle, when = rt.checked_at ? new Date(rt.checked_at * 1000).toISOString().slice(0, 10) : "";
        const line = el("div", "f", `RATTLE ${rt.rung} ${rt.status.replace("_", " ")} · ${when} · Rattle `);
        const rc = el("a", null, (rt.commit || "").slice(0, 7) || "unknown");
        if (/^[0-9a-f]{40}$/.test(rt.commit || "")) {
          rc.href = `https://github.com/anthropics/rattle/tree/${rt.commit}`; rc.target = "_blank"; rc.rel = "noopener noreferrer";
        }
        line.append(rc);
        det.append(line);
        if (rt.status === "verified") det.append(el("div", "p",
          "    Proofs generated and checked by Rattle's compiler, for this release's own source, unchanged. "
          + "They hold under Rattle's trusted base and its threat model; Rattle is a research preview."));
      }
      if (m.rs_lines != null) det.append(el("div", "p", `${m.rs_files} .rs files · ${m.rs_lines} lines · ${m.unsafe} unsafe · ${m.deps} required deps`));
      const a = el("a", null, "open on GitHub at this commit");
      a.href = r.sha ? `${r.url}/tree/${r.sha}${m.path ? "/" + m.path : ""}` : r.url;
      if (m.crate) {
        const c = el("a", null, `crates.io: ${m.crate} ${m.version}`);
        c.href = `https://crates.io/crates/${encodeURIComponent(m.crate)}/${encodeURIComponent(m.version)}`;
        c.target = "_blank"; c.rel = "noopener noreferrer";
        det.append(c, document.createTextNode("  "));
      } a.target = "_blank"; a.rel = "noopener noreferrer";
      det.append(a);
      return det;
  }

  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return; tab = b.dataset.k; renderRegistry();
  });

  // ---------- contract address ----------
  $("ca").addEventListener("click", async () => {
    const text = $("caText").textContent, say = $("caDo");
    try { await navigator.clipboard.writeText(text); say.textContent = "copied"; $("ca").classList.add("done"); }
    catch (e) {                                   // no clipboard access: show and select it instead
      $("ca").classList.add("open"); getSelection().selectAllChildren($("caText")); say.textContent = "selected";
    }
    setTimeout(() => { say.textContent = "copy"; $("ca").classList.remove("done"); }, 1600);
  });

  // ---------- queue input ----------
  $("q").addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    const repo = e.target.value.trim(); if (!repo) return;
    e.target.value = "";
    try {
      const r = await fetch("api/queue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ repo }) });
      if (!r.ok) pending.push({ kind: "log", t: Date.now() / 1000, tag: "queue", tone: "medium", text: `could not queue "${repo}": expected owner/repo` });
    } catch (err) {}
  });

  // ---------- stream ----------
  function connect() {
    const es = new EventSource("events");
    es.onmessage = (m) => { try { const ev = JSON.parse(m.data); if (ev.kind === "precheck") onPrecheck(ev); else if (ev.kind === "repair") onRepair(ev); else pending.push(ev); } catch (e) {} };
    es.onopen = () => arrived("stream", "live stream connected");
    es.onerror = () => { const st = $("state"); st.textContent = "reconnecting"; st.className = "pill offline"; };
  }
  fetch("config.json").then(r => r.json()).then(c => { if (c.public) document.body.classList.add("public"); }).catch(() => {}).finally(() => arrived("config"));
  connect(); pump(); refreshRegistry();
})();
