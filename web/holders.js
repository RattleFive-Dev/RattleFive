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
  let data = null, problem = "", typing = null;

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
    b.disabled = !data.me || data.counting || (!mine && !data.me.left); if (mine) b.title = "Click to take it back";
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
      el("p", "says", `Rattle's compiler checks packages every night. A wallet with ${num(data.minimum)} RFIVE gets ${data.each} votes a round. We count at 02:00 UTC, and the top ${data.top} packages go first that night.`), wallet()];
    if (problem) { const p = el("p", "problem", problem); p.setAttribute("role", "alert"); parts.push(p); }
    parts.push(el("h3", null, `Round ${data.round}`));
    parts.push(data.counting ? el("p", "says", "This round is being counted. The next one opens in a few minutes.") : data.votes.length ? table(data.votes, (r) => button(r.name, draw)) : el("p", "says", "No votes yet."));
    const q = el("input", "pick"), out = el("div", "found"); q.id = "vote-q"; q.type = "search"; q.placeholder = "Name a Rust package"; q.setAttribute("aria-label", "Find a package to vote for"); q.autocomplete = "off"; q.spellcheck = false; q.maxLength = 200;
    q.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => search(q.value.trim(), out), 220); });
    parts.push(el("h3", null, "Find a package to vote for"), q, out);
    const list = el("ul", "perks");
    for (const [head, text] of [[`${data.each} votes a round`, "on which packages Rattle checks next."], ["The front of the line", "when you ask for a scan, and 30 new checks an hour. Everyone else gets 6."],
      ["Your whole project at once", "Open its lock file and line up every package that we haven't read, up to 30 in one go. It works for Rust, Python and JavaScript."], ["The credit", "A package that holders picked says so on its page, next to its result."]]) {
      const li = el("li"); li.append(el("b", null, head), " ", text); list.append(li);
    }
    parts.push(el("h3", null, "What holders get"), list);
    for (const p of data.past) parts.push(el("h3", null, `Round ${p.round}: what holders picked`), table(p.picks, (r) => r.result ? el("span", "res " + r.result, label(r.result)) : el("span", "ver", "newer version out")));
    parts.push(el("p", "says small", `Votes choose what gets checked. They never change a result. Searching, scanning and checking a project stay free for everyone. We read the balance again when a round is counted, so keep your ${num(data.minimum)} RFIVE until then. Your address is kept with your votes until the round is counted, then deleted.`));
    take(...parts);
    if (had) { q.value = had.q; out.append(...had.found); book.scrollTop = down; scrollTo(0, page); if (had.on) q.focus({ preventScroll: true }); }
    search(q.value.trim(), out);
  }

  return {
    async show() { problem = ""; const ok = await load(); if (!location.hash.startsWith("#/holders")) return; if (ok) draw(); else take(el("h2", null, "Holders choose what gets checked next"), trouble()); },
    /** What one package's page says about votes. */
    crate(r, name) {
      const p = el("p", "says votes"); if ((r.picked || []).length) p.append(el("b", null, "Picked by RFIVE holders"), ` in round ${r.picked[r.picked.length - 1]}. `);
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
