// Python and JavaScript: a table of the packages we've read, a page for each one, a project's packages, and the page about AI agents.
//   #/python?q=…  #/python/NAME   #/javascript?q=…  #/javascript/NAME   #/agents
function makePackages(kit) {
  const { el, link, num, human, ask, trouble, submit, frame, page, day, stage } = kit;
  const LANGS = { python: ["Python", "PyPI", (n) => `https://pypi.org/project/${encodeURIComponent(n)}/`], javascript: ["JavaScript", "npm", (n) => "https://www.npmjs.com/package/" + n] };
  const RESULTS = [["closed", "Keeps to itself"], ["leans", "Relies on others"], ["reaches", "Reaches out"], ["unclear", "Can't tell"], ["flagged", "Flagged"]];
  const label = (k) => (RESULTS.find(([r]) => r === k) || ["", k])[1];
  const SHORT = { install: "runs at install", network: "network", programs: "other programs", code: "makes code", env: "environment", files: "files", storage: "browser storage", host: "computer details", native: "compiled code", hidden: "can't follow" };
  const KINDS = { install: "Runs code when it's installed", network: "Uses the network", programs: "Starts other programs", code: "Runs code it puts together as it goes", env: "Reads environment variables", files: "Reads or writes files",
    storage: "Reads what the browser stores", host: "Looks up details of the computer", native: "Has compiled code, which this check can't read", hidden: "Does something this check can't follow" };
  const SAYS = {
    closed: "As far as we can read, its code has no way to use the network, your files, other programs or environment variables. It doesn't use any other package either.",
    leans: "As far as we can read, its own code keeps to itself. It uses other packages, and those may not.",
    reaches: "Its code reaches outside itself. That's normal for many packages. Check that the list fits what it's for.",
    unclear: "Part of it can't be read or followed, so we can't say what it reaches.",
    flagged: "Something in it needs a person to look before you install it. It isn't proof of malware unless the line below says so.",
  };
  const START = { q: "", result: "", gained: "", proved: "", page: 1 };
  const PROVER = { python: "Quixote", javascript: "Hail" }, FOLDER = "https://github.com/RattleFive-Dev/RattleFive/tree/main/";
  let lang = "python", state = { ...START }, turn = 0;
  const book = document.getElementById("book"), box = document.getElementById("q");
  const pageOf = (l, name) => `#/${l}/` + name.split("/").map(encodeURIComponent).join("/").replace("%40", "@");
  const hashOf = (l, s) => { const p = new URLSearchParams(); for (const k in START) if (String(s[k]) !== String(START[k])) p.set(k, s[k]); const t = p.toString(); return "#/" + l + (t ? "?" + t : ""); };
  const res = (k, text) => el("span", "res " + k, text || label(k));
  const button = (text, run) => { const b = el("button", "go", text); b.type = "button"; b.addEventListener("click", () => run(b)); return b; };

  function show(change, step = true) {
    state = { ...state, page: 1, ...change }; const to = hashOf(lang, state);
    if (to === location.hash) return kit.route();
    if (step) location.hash = to; else { history.replaceState(null, "", to); kit.route(); }
  }

  // ---------- the table ----------
  function drawFrame() {
    if (book.dataset.view === "packages-" + lang) return;
    book.dataset.view = "packages-" + lang;
    const bar = el("div", "b-bar"), chips = el("div", "chips"), missing = el("div", "missing"), wrap = el("div", "b-wrap"), table = el("table", "packages"), head = el("tr"), thead = el("thead"), body = el("tbody"), foot = el("div", "b-foot");
    chips.id = "p-chips"; chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Result"); missing.id = "p-missing"; missing.hidden = true; body.id = "p-rows"; wrap.id = "p-wrap"; foot.id = "p-foot";
    const chip = (key, value, text) => { const b = el("button", "chip " + value, text); b.type = "button"; b.dataset.k = key; b.dataset.r = value; b.append(" ", el("b")); b.addEventListener("click", () => show(key === "result" ? { result: value, gained: "", proved: "" } : { gained: "", proved: "", result: "", [key]: state[key] ? "" : "1" })); chips.append(b); };
    chip("result", "", "All"); for (const [k, text] of RESULTS) chip("result", k, text); chip("gained", "gained", "Newly reaches out"); chip("proved", "proved", "Proved by " + PROVER[lang]);
    bar.append(chips);
    for (const [c, text] of [["c-name", "Package"], ["c-result", "Result"], ["c-reach", "What it can reach"], ["c-downloads", "Downloads a month"], ["c-at", "Read on"]]) { const th = el("th", c, text); th.scope = "col"; head.append(th); }
    thead.append(head); table.append(thead, body); wrap.append(table); book.replaceChildren(bar, missing, wrap, foot);
  }
  function line(r) {
    const tr = el("tr"), name = el("td", "c-name"), result = el("td", "c-result"), reach = el("td", "c-reach"), to = pageOf(lang, r.name);
    name.append(link(to, r.name), " ", el("span", "ver", r.version)); result.append(res(r.result)); if (r.proved) result.append(" ", el("span", "ver", "+ proof"));
    for (const k of r.reach) reach.append(el("span", "kind" + (r.gained.includes(k) ? " new" : ""), SHORT[k] + (r.gained.includes(k) ? " (new)" : "")));
    tr.append(name, result, reach, el("td", "c-downloads", human(r.downloads)), el("td", "c-at", day(r.at)));
    tr.addEventListener("click", (e) => { if (!e.target.closest("a") && !String(getSelection())) location.hash = to; });
    return tr;
  }
  async function table() {
    const mine = ++turn, $ = (id) => document.getElementById(id); drawFrame();
    for (const b of $("p-chips").children) { const on = b.dataset.k !== "result" ? !!state[b.dataset.k] : !state.gained && !state.proved && b.dataset.r === state.result; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
    if (document.activeElement !== box) box.value = state.q;
    let r; try { r = await ask("api/packages?" + new URLSearchParams({ language: lang, ...state })); } catch (e) { r = { ok: false }; }
    if (mine !== turn || !$("p-rows")) return;
    if (!r.ok) { $("p-rows").replaceChildren(); $("p-foot").replaceChildren(trouble()); return; }
    const d = r.body, every = Object.values(d.counts).reduce((a, b) => a + b, 0);
    for (const b of $("p-chips").children) b.querySelector("b").textContent = num(b.dataset.k !== "result" ? d[b.dataset.k] : b.dataset.r ? d.counts[b.dataset.r] : every);
    $("p-rows").replaceChildren(...d.rows.map(line)); $("p-wrap").scrollTop = 0;
    const m = $("p-missing"); m.hidden = !d.missing; m.replaceChildren();
    if (d.missing) m.append(el("span", null, `We haven't read ${d.missing.name} yet.`), button("Check it", () => submit(d.missing.name, lang)));
    const step = (text, p, off) => { const b = el("button", null, text); b.type = "button"; b.disabled = off; b.addEventListener("click", () => show({ page: p })); return b; }, first = (d.page - 1) * 50 + 1;
    $("p-foot").replaceChildren(el("span", null, d.total ? `${num(first)} to ${num(first + d.rows.length - 1)} of ${num(d.total)}` : "Nothing matches."), step("← Back", d.page - 1, d.page <= 1), step("Next →", d.page + 1, d.page >= d.pages));
  }

  // ---------- one package ----------
  function draw(r) {
    const [, home, address] = LANGS[r.language], head = el("h2", null, r.name), steps = el("ol", "steps reach"); head.append(" ", el("span", "ver", r.version));
    const parts = [head, el("p", "verdict " + r.result, label(r.result)), el("p", "says", SAYS[r.result] + (r.note ? " " + r.note : "")), kit.holders().picked(r.picked)];
    for (const f of r.flags) steps.append(stage(f.title, "bad", f.path ? `${f.path}${f.line ? ":" + f.line : ""}` : ""));
    for (const k in KINDS) if (r.reach[k]) {
      const where = el("div", "small"), e = r.reach[k];
      for (const p of e.places) where.append(el("div", null, `${p.what} · ${p.path}${p.line ? ":" + p.line : ""}`));
      steps.append(stage(KINDS[k], r.gained.includes(k) ? "wait new" : "wait", r.gained.includes(k) ? `new since ${r.before}` : e.count > 1 ? `in ${num(e.count)} places` : "", where));
    }
    if (r.before) parts.push(el("p", "says small", r.gained.length ? `We compared it with ${r.before}, the release before it. What's marked new wasn't in that one.` : `We compared it with ${r.before}, the release before it, and it doesn't reach anything new.`));
    if (steps.children.length) parts.push(steps);
    if (r.proved) {
      const js = r.language === "javascript", more = el("p", "says small"); more.append(link(FOLDER + r.proved.by.toLowerCase(), "How it works and what it doesn't cover"));
      parts.push(el("h3", null, `Proved by ${r.proved.by}`), el("p", "says", `${js ? "Loading this version in Node" : "Importing this version"}, and calling anything in it, can't use the network, files, other programs or environment variables${js ? " (apart from reading NODE_ENV)" : ""}, unless the code calling it hands it something that can.`),
        el("p", "says small", `Two separate programs agreed on ${day(Date.parse(r.proved.on + "T12:00:00Z") / 1000)}${r.needs.length ? ", with the releases of the packages it uses that we had then" : ""}. ${r.result === "reaches" ? "The list above also counts files that you don't load when you use it, such as tests and command-line programs. The proof leaves those out. " : ""}It's our own method, and nobody outside the project has reviewed it. It doesn't mean that the package is safe.`), more);
    }
    const known = r.advisories;
    if (known && known.length) {
      const ul = el("p", "says reports"); for (const id of known.slice(0, 12)) ul.append(link("https://osv.dev/vulnerability/" + encodeURIComponent(id), id), " ");
      parts.push(el("h3", null, known.length === 1 ? "One known security report about this version" : `${num(known.length)} known security reports about this version`), ul);
    }
    if (r.needs.length) {
      const ul = el("ul", "others"); for (const n of r.needs) { const li = el("li"); li.append(link(pageOf(r.language, n.name), n.name), " ", n.result ? res(n.result) : el("span", "ver", "not read yet")); ul.append(li); }
      parts.push(el("h3", null, r.needs.length === 1 ? "The package it uses" : `The ${num(r.needs.length)} packages it uses`), ul);
    }
    const facts = el("dl", "facts"), fact = (k, v) => { if (v != null && v !== "" && v !== "–") facts.append(el("dt", null, k), el("dd", null, v)); };
    fact("Downloads in a month", num(r.downloads)); fact("Code files read", num(r.files)); fact("Lines read", num(r.lines)); fact("Released", r.released); fact("Read on", day(r.at)); fact("What we read", r.file);
    fact("Security reports", known == null ? "We couldn't reach OSV to look" : known.length ? null : "none known to OSV");
    const links = el("p", "links"); links.append(kit.watch.button(r.language, r.name), " ", link(address(r.name), "On " + home), link("#/map" + pageOf(r.language, r.name).slice(1), "See it on the map"), button("Copy link", async (b) => { try { await navigator.clipboard.writeText(location.href); b.textContent = "Copied"; } catch (e) { b.textContent = "Copy it from the address bar"; } setTimeout(() => { b.textContent = "Copy link"; }, 1800); }));
    parts.push(kit.versions(r.language, r.name), facts, links, el("p", "says small", (r.proved ? "Everything else on this page is a reading and not a proof. " : "This is a reading and not a proof. ") + "We never run the code, and code can be written to hide what it does. It isn't the same as Verified, which only Rust packages can be."));
    frame(...parts); document.title = `${r.name} · Rattle 5`;
  }
  async function one(l, name) {
    const mine = ++turn; let r; try { r = await ask("api/package?" + new URLSearchParams({ language: l, name })); } catch (e) { r = { ok: false }; }
    if (mine !== turn) return;
    if (r.ok) return draw(r.body);
    if (r.code !== 404) return frame(trouble());
    frame(el("h2", null, name), el("p", "says", "We haven't read this one yet."), button("Check it", () => submit(name, l)));
  }

  // ---------- the packages of someone's project ----------
  const GROUPS = [["flagged", "Flagged"], ["unclear", "Can't tell"], ["reaches", "Reaches out"], ["leans", "Relies on others"], ["closed", "Keeps to itself"], ["unknown", "Not read yet"]];
  function report(project, again) {
    const { rows, name, left, language } = project, count = {}, chips = el("div", "chips"), list = el("tbody"); let only = "";
    for (const r of rows) count[r.group] = (count[r.group] || 0) + 1;
    const shown = GROUPS.filter(([k]) => count[k]), bar = el("div", "meter"), quiet = (count.closed || 0) + (count.leans || 0), fresh = rows.filter((r) => r.had && r.had.version === r.version && r.had.gained.length);
    bar.setAttribute("aria-hidden", "true"); for (const [k] of shown) { const i = el("i", k); i.style.flexGrow = count[k]; bar.append(i); }
    const fill = () => {
      for (const b of chips.children) { const on = b.dataset.r === only; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
      const order = GROUPS.map(([k]) => k), some = rows.filter((r) => !only || r.group === only).sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group) || ((b.had || {}).downloads || 0) - ((a.had || {}).downloads || 0));
      list.replaceChildren(...some.map((r) => {
        const tr = el("tr"), n = el("td", "c-name"), result = el("td", "c-result"), reach = el("td", "c-reach"), to = pageOf(language, r.crate);
        n.append(link(to, r.crate), " ", el("span", "ver", r.version)); result.append(r.had ? res(r.group) : el("span", "res", "Not read yet"));
        if (r.had && r.version && r.had.version !== r.version) result.append(" ", el("span", "ver", "about " + r.had.version));
        if (r.had) for (const k of r.had.reach) reach.append(el("span", "kind", SHORT[k]));
        tr.append(n, result, reach); tr.addEventListener("click", (e) => { if (!e.target.closest("a") && !String(getSelection())) location.hash = to; }); return tr;
      }));
    };
    for (const [k, text] of [["", "All"], ...shown]) { const b = el("button", "chip", text); b.type = "button"; b.dataset.r = k; b.append(" ", el("b", null, num(k ? count[k] : rows.length))); b.addEventListener("click", () => { only = k; fill(); }); chips.append(b); }
    const table = el("table", "packages"), notes = [count.flagged ? `${num(count.flagged)} ${count.flagged === 1 ? "is" : "are"} flagged.` : "None are flagged.", `${num(count.reaches || 0)} reach${count.reaches === 1 ? "es outside itself" : " outside themselves"}` + (count.unclear ? `, and we can't tell for ${num(count.unclear)}.` : ".")];
    if (fresh.length) notes.push(`${num(fresh.length)} of them gained something in the version you use: ${fresh.slice(0, 5).map((r) => r.crate).join(", ")}.`);
    if (left) notes.push(`${num(left)} other${left === 1 ? " is" : "s are"} the project's own or from somewhere else, so we didn't look ${left === 1 ? "it" : "them"} up.`);
    table.append(list); const row = el("p", "links"); row.append(button("Check another", again), kit.watch.all(project.language, rows.map((r) => r.crate)));
    page(el("p", "name", name), el("h2", null, `${num(quiet)} of ${num(rows.length)} package${rows.length === 1 ? "" : "s"} ${quiet === 1 ? "keeps to itself" : "keep to themselves"}`), bar, el("p", "says", notes.join(" ")),
      kit.holders().project(rows.filter((r) => !r.had).map((r) => r.crate), language), row, chips, table, el("p", "says small", "This is a reading and not a proof. Where it says \"about\" a version, we've read that one and not the one you use."));
    fill();
  }

  // ---------- AI agents ----------
  function agents() {
    const at = "https://rattlefive.com/mcp", code = (text) => { const p = el("div", "code-line"), c = el("code", null, text); p.append(c, button("Copy", async (b) => { try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch (e) { b.textContent = "Couldn't copy"; } setTimeout(() => { b.textContent = "Copy"; }, 1800); })); return p; };
    const tools = el("ul", "perks"), can = (name, text) => { const li = el("li"); li.append(el("b", null, name), " ", text); tools.append(li); };
    can("check_package", "gives what we know about one package. If we haven't read it, we read it then."); can("check_project", "looks up a project's packages, at the versions it uses."); can("find_packages", "searches by name and result.");
    page(el("h2", null, "Let your AI agent check packages first"), el("p", "says", "Coding agents add packages on their own. With this, yours can ask Rattle 5 about a Rust, Python or JavaScript package before it installs it. It's an MCP server, it's free, and there's no sign-in."),
      el("h3", null, "Claude Code"), code("claude mcp add --transport http rattle5 " + at), el("h3", null, "Claude, Cursor and other apps"), el("p", "says", "Add a custom connector or a remote MCP server with this address:"), code(at),
      el("h3", null, "What it can do"), tools, el("p", "says small", "It answers in our own words and never passes on text that a package's author wrote, since an agent could take that for an instruction. One address can ask for 6 new checks an hour. Looking up what we've already read has no such limit. We don't keep what agents ask."));
    document.title = "AI agents · Rattle 5";
  }

  return {
    LANGS, pageOf, label, report, agents, one, stop() { turn++; },
    list(l, text) { lang = l; const p = new URLSearchParams(text); state = { ...START }; for (const k in START) if (p.has(k)) state[k] = p.get(k); state.page = Math.max(1, parseInt(state.page, 10) || 1); return table(); },
    search(l, q, step) { if (l !== lang) { lang = l; state = { ...START }; } show({ q }, step); },
  };
}
