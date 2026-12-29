// The page for people who hold RFIVE: connect Phantom, vote on what Rattle checks next, use the faster line. The only thing this asks of a
// wallet is its address and a signature on a short text. There is no code here that makes or sends a transaction.
function makeHolders(kit) {
  const { el, link, num, human, ask, label, trouble, take } = kit;
  const go = (text, act) => { const b = el("button", "go", text); b.type = "button"; b.addEventListener("click", () => act(b)); return b; };
  const send = (what, body) => ask("api/holder/" + what, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => ({ ok: false, body: { error: "The site didn't answer. Try again in a moment." } }));
  const phantom = () => { const p = (window.phantom && window.phantom.solana) || window.solana; return p && p.isPhantom ? p : null; };
  const short = (w) => w.slice(0, 4) + "…" + w.slice(-4), votes = (n) => `${num(n)} vote${n === 1 ? "" : "s"}`;
  const phone = () => /android|iphone|ipad|ipod/i.test(navigator.userAgent);
  const TRIED = " has been through Rattle already. It needs something that our setup can't give it yet.";
  const OUT = { verified: "it's already verified", passed: "Rattle passed it, though we don't count it as verified", turned_down: "Rattle turned it down", held: "it isn't ready for Rattle", flagged: "the scan flagged it" };
  const STATE = { queued: ["waiting", "waiting for its run"], verified: ["verified", "verified"], passed: ["passed", "passed, not counted"], turned_down: ["turned_down", "turned down"], no_fair_answer: ["held", "no fair answer yet"], no_answer: ["held", "no answer"], proved: ["verified", "proved"], not_proved: ["held", "not proved"], chosen: ["verified", "chosen"] };
  const WHY = { "no answer": "stopped or cut off, so it's tried again", "needs more": "it needs something that our setup can't give it", "other files": "its files weren't the ones that were voted on" };
  const FILES = "https://github.com/RattleFive-Dev/RattleFive/blob/main/";
  // The ballots besides Rust packages. Which of them are open comes with the round.
  const LANES = {
    rust: ["Rust", "Name a Rust package", (n) => `The top ${n} go first in that night's run of Rattle's compiler.`, "Nothing waiting for Rattle matches that."],
    linked: ["Checked together", "Name a Rust package that needs others", (n) => `These need other crates, so Rattle has to check them together. The top ${n} go first. A pass covers the package with exactly the versions beside it, and it isn't added to our count of verified crates.`, "Nothing that could be checked together with others matches that."],
    repaired: ["Edited copies", "Name a Rust package", (n) => `Rattle can't read these as published, so we made small edits to a copy. The top ${n} copies go first. A pass is about our copy and says nothing about the package that people download.`, "We have no edited copy that matches that."],
    python: ["Python", "Name a Python package", (n) => `The top ${n} go to Quixote first. It tries to prove that a package can't use the network, files or other programs.`, "Nothing waiting for Quixote matches that."],
    javascript: ["JavaScript", "Name a JavaScript package", (n) => `The top ${n} go to Hail first. It tries to prove that a package can't use the network, files or other programs.`, "Nothing waiting for Hail matches that."],
    project: ["Research", "Name a project", (n) => `Holders choose which research and verification projects come first. ${n === 1 ? "The one" : `The ${n}`} with the most votes when the round ends ${n === 1 ? "is" : "are"} chosen.`, "No project that is open for votes matches that."],
  };
  const WHERE = { rust: "#/crate/", linked: "#/crate/", repaired: "#/crate/", python: "#/python/", javascript: "#/javascript/" };
  const page = (lane, name, text) => lane === "project" ? link("#/funding", text || name) : link(WHERE[lane || "rust"] + (lane === "javascript" ? name.split("/").map(encodeURIComponent).join("/") : encodeURIComponent(name)), name);
  let data = null, problem = "", typing = null, ticking = null, lane = "rust";

  const when = (t, zone) => new Date(t * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short", ...(zone ? { timeZone: zone } : {}) });
  const span = (s) => { const d = Math.floor(s / 86400), h = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60; return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : m ? `${m} min` : "less than a minute"; };
  const round = (n) => link("#/holders/round/" + n, "Round " + n);

  /** When this round ends, in the visitor's time and in Los Angeles. */
  function deadline() {
    const p = el("p", "says"); clearInterval(ticking);
    if (data.status === "paused") { p.append("Rounds are paused. The next deadline is shown here before voting opens."); return p; }
    if (!data.voting) { p.append(data.reason || "This round is over and is being counted. The next one opens right after."); return p; }
    const left = el("b"), tick = () => { const s = data.closes_at - Date.now() / 1000; if (!p.isConnected && p.dataset.on) return clearInterval(ticking); p.dataset.on = p.isConnected ? "1" : ""; left.textContent = s > 0 ? span(s) : "over"; };
    const pt = when(data.closes_at, "America/Los_Angeles"), mine = when(data.closes_at); p.append("Ends in ", left, `, on ${mine}${pt === mine ? "" : ` (${pt})`}. You can vote and change your mind until then.`); tick(); ticking = setInterval(tick, 20000); return p;
  }

  /** One round's picks, each at the version that was voted on, with every time it was run. */
  function picks(r) {
    const t = el("table", "ballot past"), body = el("tbody"), several = new Set(r.picks.map((p) => p.lane)).size > 1; let last = null;
    for (const p of r.picks) {
      if (several && p.lane !== last) { const h = el("tr", "lane"), c = el("td", null, LANES[p.lane][0]); c.colSpan = 4; h.append(c); body.append(h); last = p.lane; }
      const tr = el("tr"), name = el("td", "c-name"), end = el("td", "c-vote"), [cls, words] = STATE[p.state] || ["held", p.state]; name.append(page(p.lane, p.name, "Project " + p.name), " ", el("span", "ver", p.version));
      end.append(el("span", "res " + cls, words)); tr.append(el("td", "c-rank", p.place == null ? "" : String(p.place)), name, el("td", "c-votes", votes(p.votes)), end); body.append(tr);
      if (r.full && (p.runs.length || p.sha256)) {
        const more = el("tr", "runs"), cell = el("td"); cell.colSpan = 3;
        for (const x of p.runs) { const line = el("p", "says small", when(x.at) + ": " + (WHY[x.answer] || x.error || x.answer) + ". "); if (/^[\w./-]+$/.test(x.file)) line.append(link(FILES + x.file, "The night's results")); cell.append(line); }
        if (p.sha256) cell.append(el("p", "says small hash", "SHA-256 " + p.sha256)); more.append(el("td"), cell); body.append(more);
      }
    }
    t.append(body); return t;
  }
  function summary(r) {
    const bits = []; if (r.counted_at) bits.push("Counted " + when(r.counted_at)); if (r.votes != null) bits.push(r.voters ? `${votes(r.votes)} from ${num(r.voters - r.dropped)} wallet${r.voters - r.dropped === 1 ? "" : "s"}` : "no votes");
    if (r.picks.length) bits.push(`${r.answered} of ${r.picks.length} answered`); return el("p", "says", bits.join(" · ") + ".");
  }

  async function archive(page) {
    const r = await ask("api/holder/rounds?page=" + page).catch(() => ({ ok: false })); if (!location.hash.startsWith("#/holders/rounds")) return;
    const parts = [back(), el("h2", null, "Every round")]; if (!r.ok) return take(...parts, trouble());
    if (!r.body.total) parts.push(el("p", "says", "No round has been counted yet."));
    for (const x of r.body.rounds) { const h = el("h3"); h.append(round(x.round)); parts.push(h, summary(x), x.picks.length ? picks(x) : el("p", "says", x.reason)); }
    if (r.body.pages > 1) { const p = el("p", "says"); if (page > 1) p.append(link("#/holders/rounds/" + (page - 1), "Newer"), " "); if (page < r.body.pages) p.append(link("#/holders/rounds/" + (page + 1), "Older")); parts.push(p); }
    take(...parts);
  }
  async function one(n) {
    const r = await ask("api/holder/rounds?round=" + n).catch(() => ({ ok: false })); if (!location.hash.startsWith("#/holders/round/")) return;
    const parts = [back(), el("h2", null, "Round " + n)]; if (!r.ok) return take(...parts, r.code === 404 ? el("p", "says", r.body.error) : trouble());
    const x = { ...r.body, full: true }; parts.push(summary(x));
    if (x.closes_at) parts.push(el("p", "says small", `${x.opens_at ? "Opened " + when(x.opens_at) + ". " : ""}Voting ended ${when(x.closes_at)}.${x.dropped ? ` ${num(x.dropped)} wallet${x.dropped === 1 ? "" : "s"} held too little when we counted.` : ""}`));
    parts.push(x.picks.length ? picks(x) : el("p", "says", x.reason));
    if (x.left_out.length) { const ul = el("ul", "perks"); for (const l of x.left_out) { const li = el("li"); li.append(el("b", null, l.name), ` ${l.votes ? votes(l.votes) + ", " : ""}${l.why}`); ul.append(li); } parts.push(el("h3", null, "Voted for and not picked"), ul); }
    parts.push(el("p", "says small", "With the same number of votes, the package that got its first vote earlier goes first. Each answer is about the version shown here, even if there's a newer one now. We don't keep which wallets voted."));
    take(...parts);
  }
  const back = () => { const p = el("p", "says"); p.append(link("#/holders", "Back to the vote")); return p; };

  async function load() { const r = await ask("api/holder/votes").catch(() => ({ ok: false })); if (r.ok) data = r.body; return r.ok; }

  async function connect(b) {
    const wallet = phantom(); if (!wallet) return;
    problem = ""; b.disabled = true; b.textContent = "Look for Phantom…";
    try {
      const address = (await wallet.connect()).publicKey.toString(), start = await send("start", { wallet: address });
      if (!start.ok) throw { say: start.body.error };
      const signed = await wallet.signMessage(new TextEncoder().encode(start.body.text), "utf8");
      const signature = [...signed.signature].map((x) => x.toString(16).padStart(2, "0")).join("");
      b.textContent = "Reading the balance…";
      const end = await send("finish", { wallet: address, code: start.body.code, signature });
      if (!end.ok) throw { say: end.body.error };
      data = end.body;
    } catch (e) { problem = e.say || (e.code === 4001 ? "Nothing was signed, so you aren't connected." : "Phantom couldn't connect. Unlock it and try again."); }
    draw();
  }
  async function vote(crate, on) { problem = ""; const r = await send("vote", { crate, on }); if (r.ok) data = r.body; else problem = r.body.error; if (!r.ok && [401, 403].includes(r.code)) await load(); return r.ok; }

  function button(name, after, called = name) {                 // what a waiting package offers this visitor. `name` is its key on the ballot
    const mine = data.me && data.me.mine.includes(name), b = go(mine ? "Voted" : "Vote", async () => { b.disabled = true; await vote(name, !mine); after(); });
    b.classList.toggle("on", !!mine); b.setAttribute("aria-pressed", !!mine); b.setAttribute("aria-label", mine ? `Take back your vote for ${called}` : `Vote for ${called}`);
    b.disabled = !data.me || !data.voting || (!mine && !data.me.left); if (mine) b.title = "Click to take it back";
    return b;
  }

  function wallet() {
    const box = el("div", "wallet"), me = data.me;
    if (me) {
      const who = el("p", "who"); who.append(el("b", null, short(me.wallet)), ` holds ${num(me.held)} RFIVE`);
      const left = el("p", "left", me.left ? `${votes(me.left)} left this round` : "All your votes are in. Take one back to change it.");
      const out = go("Sign out", async () => { const r = await send("leave", {}); if (r.ok) data = r.body; draw(); }); const text = el("div"); text.append(who, left); box.append(text, out);
      return box;
    }
    const text = el("div"); text.append(el("p", "who", `Hold ${num(data.minimum)} RFIVE or more to vote`),
      el("p", "left", "You sign a short message to show the wallet is yours. It isn't a transaction, and we never ask for one."));
    let b;
    if (phantom()) b = go("Connect Phantom", connect);
    else { b = phone() ? link(`https://phantom.app/ul/browse/${encodeURIComponent(location.href)}?ref=${encodeURIComponent(location.origin)}`, "Open in Phantom") : link("https://phantom.com/download", "Get Phantom"); b.className = "go"; }
    box.append(text, b); return box;
  }

  function table(rows, last) {
    const t = el("table", "ballot"), body = el("tbody");
    rows.forEach((r, i) => {
      const tr = el("tr"), name = el("td", "c-name"), end = el("td", "c-vote"); name.append(page(r.lane, r.name, r.title), " ", el("span", "ver", r.version));
      end.append(last(r)); tr.append(el("td", "c-rank", r.votes == null ? "" : String(i + 1)), name, el("td", "c-downloads", r.downloads == null ? "" : human(r.downloads) + " downloads"), el("td", "c-votes", r.votes == null ? "" : votes(r.votes)), end);
      body.append(tr);
    });
    t.append(body); return t;
  }

  async function search(q, out) {
    const mine = out.dataset.turn = String(Math.random()), r = await ask("api/holder/find?" + new URLSearchParams({ q, ...(lane === "rust" ? {} : { ballot: lane }) })).catch(() => ({ ok: false }));
    if (out.dataset.turn !== mine) return;
    if (!r.ok) return out.replaceChildren(trouble());
    const parts = [], { named, rows } = r.body, says = (...text) => { const m = el("p", "says"); m.append(...text); parts.push(m); };
    if (named && named.why === "missing") says(`We haven't scanned ${named.name} yet. `, go("Check it", () => kit.submit(q)));
    else if (named) says(link("#/crate/" + encodeURIComponent(named.name), named.name), named.why === "tried" ? TRIED : ` can't be voted for: ${OUT[named.why] || label(named.why)}.`);
    if (rows.length) parts.push(table(rows, (x) => button(x.key || x.name, draw, x.title || x.name))); else if (!parts.length) says(LANES[lane][3]);
    out.replaceChildren(...parts);
  }

  function draw() {
    if (!location.hash.startsWith("#/holders")) return;
    const old = document.getElementById("vote-q"), book = document.getElementById("book"), down = book.scrollTop, page = scrollY;     // drawn again after a vote
    const had = old && { q: old.value, on: document.activeElement === old, found: [...old.nextSibling.childNodes] };
    if (!data.ballots.some((b) => b.lane === lane)) lane = "rust";
    const several = data.ballots.length > 1, here = data.votes.filter((r) => r.lane === lane), top = data.ballots.find((b) => b.lane === lane).top;
    const parts = [el("h2", null, "Holders choose what gets checked next"),
      el("p", "says", `Rattle's compiler checks packages every night. A wallet with ${num(data.minimum)} RFIVE gets ${data.each} votes a round${several ? ", for all ballots together. " : `. When a round ends, the top ${data.top} packages go first in that night's run.`}`), wallet()];
    if (problem) { const p = el("p", "problem", problem); p.setAttribute("role", "alert"); parts.push(p); }
    parts.push(el("h3", null, `Round ${data.round}`));
    parts.push(deadline());
    if (several) {
      const tabs = el("div", "chips lanes"); tabs.setAttribute("role", "group"); tabs.setAttribute("aria-label", "Ballots");
      for (const b of data.ballots) { const t = el("button", "chip" + (b.lane === lane ? " on" : ""), LANES[b.lane][0]), n = data.votes.filter((r) => r.lane === b.lane).reduce((s, r) => s + r.votes, 0); t.type = "button"; t.setAttribute("aria-pressed", b.lane === lane); if (n) t.append(" ", el("b", null, num(n)));
        t.addEventListener("click", () => { lane = b.lane; const q = document.getElementById("vote-q"); if (q) { q.value = ""; q.nextSibling.replaceChildren(); } draw(); document.querySelector(".lanes .on").focus({ preventScroll: true }); }); tabs.append(t); }
      parts.push(tabs, el("p", "says", LANES[lane][2](top)));
      if (lane === "project") { const p = el("p", "says"); p.append(link("#/funding", "Read about the projects")); parts.push(p); }
    }
    parts.push(here.length ? table(here, (r) => button(r.key, draw, r.title || r.name)) : el("p", "says", "No votes yet."));
    const q = el("input", "pick"), out = el("div", "found"); q.id = "vote-q"; q.type = "search"; q.placeholder = LANES[lane][1]; q.setAttribute("aria-label", lane === "project" ? "Find a project to vote for" : "Find a package to vote for"); q.autocomplete = "off"; q.spellcheck = false; q.maxLength = 200;
    q.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => search(q.value.trim(), out), 220); });
    parts.push(el("h3", null, lane === "project" ? "Find a project to vote for" : "Find a package to vote for"), q, out);
    const list = el("ul", "perks");
    for (const [head, text] of [[`${data.each} votes a round`, "on which packages Rattle checks next."], ["The front of the line", "when you ask for a scan, and 30 new checks an hour. Everyone else gets 6."],
      ["Your whole project at once", "Open its lock file and line up every package that we haven't read, up to 30 in one go. It works for Rust, Python and JavaScript."], ["The credit", "A package that holders picked says so on its page, next to its result."]]) {
      const li = el("li"); li.append(el("b", null, head), " ", text); list.append(li);
    }
    parts.push(el("h3", null, "What holders get"), list);
    if (data.past.length) { const h = el("h3", null, "Past rounds"); parts.push(h); for (const p of data.past) { const line = el("p", "says"); line.append(round(p.round), ": ", p.picks.length ? `${p.picks.length} picked, ${p.answered} answered` : p.reason); parts.push(line); } const all = el("p", "says"); all.append(link("#/holders/rounds", "Every round")); parts.push(all); }
    parts.push(el("p", "says small", `Votes choose what gets checked. They never change a result. Searching, scanning and checking a project stay free for everyone. We read the balance again when a round is counted, so keep your ${num(data.minimum)} RFIVE until then. Your address is kept with your votes until the round is counted, then deleted.`));
    take(...parts);
    if (had) { q.value = had.q; out.append(...had.found); book.scrollTop = down; scrollTo(0, page); if (had.on) q.focus({ preventScroll: true }); }
    search(q.value.trim(), out);
  }

  // ---- projects that holders choose and can pay for together ----
  const PART = { open: "open for votes", chosen: "chosen by holders", funding: "raising money", working: "under way", done: "done", closed: "closed" };
  const amount = (n, unit) => `${n.toLocaleString("en-US", { maximumFractionDigits: 2 })} ${unit}`;
  async function funding() {
    const [r] = await Promise.all([ask("api/funding").catch(() => ({ ok: false })), load()]); if (!location.hash.startsWith("#/funding")) return;
    const parts = [back(), el("h2", null, "Research that holders choose")]; if (!r.ok) return take(...parts, r.code === 404 ? el("p", "says", "This part of the site isn't open yet.") : trouble());
    const d = r.body, again = () => funding();
    parts.push(el("p", "says", "Holders propose research and verification projects and vote on which come first. The ones they choose can then be paid for together, in SOL or in RFIVE."));
    if (!d.paying) parts.push(el("p", "says", "Payments aren't open yet. Nobody should send anything, and any address that you see for one of these projects isn't from us."));
    if (problem) { const p = el("p", "problem", problem); p.setAttribute("role", "alert"); parts.push(p); }
    if (!d.projects.length) parts.push(el("p", "says", "There are no projects yet."));
    for (const state of ["funding", "working", "chosen", "open", "done", "closed"]) for (const p of d.projects.filter((x) => x.state === state)) {
      const box = el("section", "fund"), top = el("p", "says small"), h = el("h3", null, p.title);
      top.append(el("span", "res " + (state === "open" ? "waiting" : state === "closed" ? "held" : "verified"), PART[state]), ` · ${p.kind}`); for (const n of p.rounds) top.append(" · ", round(n));
      box.append(h, top, el("p", "says", p.summary)); const what = el("p", "says"); what.append(el("b", null, "What people get: "), p.done); box.append(what);
      const goal = el("p", "says"); goal.append(el("b", null, "Goal: "), p.goal ? amount(p.goal, p.unit) : "not set yet"); box.append(goal);
      if (p.pool && p.goal) {
        const m = el("progress"); m.max = p.goal; m.value = Math.min(p.held || 0, p.goal); m.setAttribute("aria-label", "In the pool, out of the goal"); const code = el("div", "code-line"), copy = go("Copy", async (b) => { try { await navigator.clipboard.writeText(p.pool); b.textContent = "Copied"; } catch (e) { b.textContent = "Select it"; } }); code.append(el("code", null, p.pool), copy);
        const see = el("p", "says small"); see.append(p.held == null ? "We haven't read the pool yet. " : `${amount(p.held, p.unit)} in the pool on ${when(p.read_at)}. `, link("https://solscan.io/account/" + p.pool, "See it on Solana")); box.append(m, see, code, el("p", "says small", `Only send ${p.unit}. This site never asks your wallet for a payment.`));
      }
      if (p.report && p.report.startsWith("https://")) { const l = el("p", "says"); l.append(link(p.report, "Read the results")); box.append(l); }
      if (state === "open" && d.voting && data) { const v = el("p", "says votes"), b = button("project:" + p.id, again, p.title); v.append(p.votes ? votes(p.votes) + " this round. " : "", data.me ? b : link("#/holders", "Vote for it with RFIVE")); box.append(v); }
      parts.push(box);
    }
    parts.push(el("h3", null, "Propose a project"));
    if (!data || !data.me) { const p = el("p", "says"); p.append(link("#/holders", "Connect a wallet"), ` that holds ${num(data ? data.minimum : 10000)} RFIVE to propose one.`); parts.push(p); }
    else parts.push(form());
    parts.push(el("p", "says small", "We read every proposal before it's shown. Money has no part in what a check says or in how votes count. We don't keep which wallet sent a proposal."));
    take(...parts);
  }
  function form() {
    const f = el("form", "propose"), fields = {}, says = el("p", "says"); says.setAttribute("role", "status");
    const add = (key, text, input) => { const l = el("label", null, text); input.name = key; fields[key] = input; l.append(input); return l; };
    const line = (most) => { const i = el("input", "pick"); i.maxLength = most; i.required = true; i.autocomplete = "off"; return i; }, area = (most) => { const i = el("textarea", "pick"); i.maxLength = most; i.rows = 4; i.required = true; return i; };
    const pick = (...some) => { const s = el("select", "pick"); for (const [v, t] of some) { const o = el("option", null, t); o.value = v; s.append(o); } return s; }, goal = line(12); goal.inputMode = "decimal";
    const row = el("div", "fields"); row.append(add("kind", "Kind", pick(["research", "Research"], ["verification", "Verification"])), add("goal", "Goal", goal), add("unit", "In", pick(["SOL", "SOL"], ["RFIVE", "RFIVE"])));
    const b = el("button", "go", "Send it"); b.type = "submit"; f.append(add("title", "Title", line(90)), add("summary", "What it is about, and why it matters", area(700)), add("done", "What people will get at the end", area(400)), row, b, says);
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); b.disabled = true; says.textContent = ""; const v = Object.fromEntries(Object.entries(fields).map(([k, i]) => [k, i.value])); v.goal = Number(v.goal.replace(/,/g, "")) || 0;
      const r = await send("propose", v); b.disabled = false; says.textContent = r.ok ? "Sent. It's shown here once we've read it." : r.body.error; if (r.ok) for (const k of ["title", "summary", "done", "goal"]) fields[k].value = "";
    });
    return f;
  }

  return {
    async show() {
      const [, what, n] = location.hash.match(/^#\/holders\/(rounds|round)(?:\/(\d{1,6}))?$/) || []; clearInterval(ticking);
      if (what === "rounds") return archive(+n || 1); if (what === "round" && n) return one(+n);
      problem = ""; const ok = await load(); if (!location.hash.startsWith("#/holders")) return; if (ok) draw(); else take(el("h2", null, "Holders choose what gets checked next"), trouble()); },
    /** What one package's page says about votes. */
    crate(r, name) {
      const p = el("p", "says votes"); for (const x of (r.picked || []).slice(-3)) p.append(el("b", null, "Picked by RFIVE holders"), x.lane === "linked" ? " to be checked with what it needs" : x.lane === "repaired" ? " as an edited copy" : "", " in ", round(x.round), `, at version ${x.version}: ${(STATE[x.state] || ["", x.state])[1]}. `);
      if (r.result === "waiting" && r.tried) p.append("It" + TRIED);
      else if (r.result === "waiting") load().then((ok) => {
        if (!ok) return;
        const fill = () => { const row = data.votes.find((v) => v.key === name); p.replaceChildren(); if (row) p.append(`${votes(row.votes)} to check it next. `);
          p.append(data.me ? button(name, fill) : link("#/holders", "Vote for it with RFIVE")); if (problem) p.append(" " + problem); };
        problem = ""; fill();
      });
      return p;
    },
    /** What Rattle said about a crate together with the ones it needs, and about our edited copy of it. */
    beside(list) {
      const out = [], say = { verified: ["verified", "passed"], partial: ["passed", "passed with some features left out"], "no functions": ["passed", "passed, with no functions of its own"], "bundled program": ["passed", "passed, not counted"], "turned down": ["turned_down", "turned down"], "needs more": ["held", "no fair answer"] };
      for (const [kind, head, text] of [["linked", "Checked together with what it needs", "A pass covers this version with exactly the versions beside it. It isn't part of our count of verified crates."], ["repaired", "Our edited copy", "This is about a copy that we edited. It says nothing about the package that people download."]]) {
        const some = (list || []).filter((x) => x.lane === kind); if (!some.length) continue;
        const ul = el("ul", "others");
        for (const x of some.slice(0, 8)) { const li = el("li"), [cls, words] = say[x.answer] || ["held", "no answer"]; li.append(el("b", null, x.version), " ", el("span", "res " + cls, words), " "); if (x.needs) li.append(el("span", "ver", "with " + x.needs.join(", ")), " "); if (x.answer !== "verified" && x.error) li.append(el("span", "ver", x.error), " "); if (/^[\w./-]+$/.test(x.file)) li.append(link(FILES + x.file, "Results")); ul.append(li); }
        out.push(el("h3", null, head), ul, el("p", "says small", text));
      }
      return out;
    },
    /** What a Python or JavaScript package's page says about picks. */
    picked(list) { const p = el("p", "says votes"); for (const x of (list || []).slice(-3)) p.append(el("b", null, "Picked by RFIVE holders"), " in ", round(x.round), `, at version ${x.version}: ${(STATE[x.state] || ["", x.state])[1]}. `); return p; },
    funding,
    /** For the project page: line up everything that we haven't scanned. */
    project(names, language) {
      const p = el("p", "says votes"), some = names.slice(0, 30); if (!names.length) return p;
      load().then((ok) => {
        if (!ok) return;
        if (!data.me) return p.append(`We haven't read ${names.length === 1 ? "one" : num(names.length)} of them. `, link("#/holders", `RFIVE holders can line ${names.length === 1 ? "it" : "them"} up in one go`));
        const b = go(names.length > 30 ? `Scan 30 of the ${num(names.length)} we don't have` : names.length === 1 ? "Scan the one we don't have" : `Scan the ${names.length} we don't have`, async () => {
          b.disabled = true; const r = await send("check", { crates: some, language });
          p.replaceChildren(r.ok ? `${num(r.body.lined.length)} in line, ahead of the others. Open this project again in a few minutes to see them.` + (r.body.error ? " " + r.body.error : "") : r.body.error);
        });
        p.append(b);
      });
      return p;
    },
  };
}
