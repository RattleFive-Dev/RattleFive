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
  const STATE = { queued: ["waiting", "waiting for its run"], verified: ["verified", "verified"], passed: ["passed", "passed, not counted"], turned_down: ["turned_down", "turned down"], no_fair_answer: ["held", "no fair answer yet"], no_answer: ["held", "no answer"] };
  const WHY = { "no answer": "stopped or cut off, so it's tried again", "needs more": "it needs something that our setup can't give it", "other files": "its files weren't the ones that were voted on" };
  const FILES = "https://github.com/RattleFive-Dev/RattleFive/blob/main/";
  let data = null, problem = "", typing = null, ticking = null;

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
    const t = el("table", "ballot past"), body = el("tbody");
    for (const p of r.picks) {
      const tr = el("tr"), name = el("td", "c-name"), end = el("td", "c-vote"), [cls, words] = STATE[p.state] || ["held", p.state]; name.append(link("#/crate/" + encodeURIComponent(p.name), p.name), " ", el("span", "ver", p.version));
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

  function button(name, after) {                                // what a waiting package offers this visitor
    const mine = data.me && data.me.mine.includes(name), b = go(mine ? "Voted" : "Vote", async () => { b.disabled = true; await vote(name, !mine); after(); });
    b.classList.toggle("on", !!mine); b.setAttribute("aria-pressed", !!mine); b.setAttribute("aria-label", mine ? `Take back your vote for ${name}` : `Vote for ${name}`);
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
      const tr = el("tr"), name = el("td", "c-name"), end = el("td", "c-vote"); name.append(link("#/crate/" + encodeURIComponent(r.name), r.name), " ", el("span", "ver", r.version));
      end.append(last(r)); tr.append(el("td", "c-rank", r.votes == null ? "" : String(i + 1)), name, el("td", "c-downloads", r.downloads == null ? "" : human(r.downloads) + " downloads"), el("td", "c-votes", r.votes == null ? "" : votes(r.votes)), end);
      body.append(tr);
    });
    t.append(body); return t;
  }

  async function search(q, out) {
    const mine = out.dataset.turn = String(Math.random()), r = await ask("api/holder/find?" + new URLSearchParams({ q })).catch(() => ({ ok: false }));
    if (out.dataset.turn !== mine) return;
    if (!r.ok) return out.replaceChildren(trouble());
    const parts = [], { named, rows } = r.body, says = (...text) => { const m = el("p", "says"); m.append(...text); parts.push(m); };
    if (named && named.why === "missing") says(`We haven't scanned ${named.name} yet. `, go("Check it", () => kit.submit(q)));
    else if (named) says(link("#/crate/" + encodeURIComponent(named.name), named.name), named.why === "tried" ? TRIED : ` can't be voted for: ${OUT[named.why] || label(named.why)}.`);
    if (rows.length) parts.push(table(rows, (x) => button(x.name, draw))); else if (!parts.length) says("Nothing waiting for Rattle matches that.");
    out.replaceChildren(...parts);
  }

  function draw() {
    if (!location.hash.startsWith("#/holders")) return;
    const old = document.getElementById("vote-q"), book = document.getElementById("book"), down = book.scrollTop, page = scrollY;     // drawn again after a vote
    const had = old && { q: old.value, on: document.activeElement === old, found: [...old.nextSibling.childNodes] };
    const parts = [el("h2", null, "Holders choose what gets checked next"),
      el("p", "says", `Rattle's compiler checks packages every night. A wallet with ${num(data.minimum)} RFIVE gets ${data.each} votes a round. When a round ends, the top ${data.top} packages go first in that night's run.`), wallet()];
    if (problem) { const p = el("p", "problem", problem); p.setAttribute("role", "alert"); parts.push(p); }
    parts.push(el("h3", null, `Round ${data.round}`));
    parts.push(deadline());
    parts.push(data.votes.length ? table(data.votes, (r) => button(r.name, draw)) : el("p", "says", "No votes yet."));
    const q = el("input", "pick"), out = el("div", "found"); q.id = "vote-q"; q.type = "search"; q.placeholder = "Name a Rust package"; q.setAttribute("aria-label", "Find a package to vote for"); q.autocomplete = "off"; q.spellcheck = false; q.maxLength = 200;
    q.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => search(q.value.trim(), out), 220); });
    parts.push(el("h3", null, "Find a package to vote for"), q, out);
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

  return {
    async show() {
      const [, what, n] = location.hash.match(/^#\/holders\/(rounds|round)(?:\/(\d{1,6}))?$/) || []; clearInterval(ticking);
      if (what === "rounds") return archive(+n || 1); if (what === "round" && n) return one(+n);
      problem = ""; const ok = await load(); if (!location.hash.startsWith("#/holders")) return; if (ok) draw(); else take(el("h2", null, "Holders choose what gets checked next"), trouble()); },
    /** What one package's page says about votes. */
    crate(r, name) {
      const p = el("p", "says votes"); for (const x of (r.picked || []).slice(-3)) p.append(el("b", null, "Picked by RFIVE holders"), " in ", round(x.round), `, at version ${x.version}: ${(STATE[x.state] || ["", x.state])[1]}. `);
      if (r.result === "waiting" && r.tried) p.append("It" + TRIED);
      else if (r.result === "waiting") load().then((ok) => {
        if (!ok) return;
        const fill = () => { const row = data.votes.find((v) => v.name === name); p.replaceChildren(); if (row) p.append(`${votes(row.votes)} to check it next. `);
          p.append(data.me ? button(name, fill) : link("#/holders", "Vote for it with RFIVE")); if (problem) p.append(" " + problem); };
        problem = ""; fill();
      });
      return p;
    },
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
