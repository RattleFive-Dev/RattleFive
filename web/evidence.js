// Receipts: one page for each answer that we've recorded, the dated list of a package's versions, and a check of a lock file that stays in the
// browser. The last one downloads the list of everything that has been checked, which is the same for everybody, and compares on this computer.
function makeEvidence(kit) {
  const { el, link, num, day } = kit, WORDS = { rattle: "Rattle's compiler", linked: "Rattle's compiler, together with the crates it needs", repaired: "Rattle's compiler, on a repaired copy", quixote: "Quixote", hail: "Hail" };
  const TINT = { verified: "verified", proved: "verified", "passed, not counted": "passed", "turned down": "turned_down", "not proved": "held", "no answer": "held", "no fair answer": "held" };
  const MEANS = { verified: "It proved that this version has no undefined behaviour, whatever the input, checked on its own with its default features on 64-bit Linux. It can still panic or give a wrong answer.", "passed, not counted": "It passed, but we don't count it as verified. The reason is below.", "turned down": "It uses something the compiler doesn't accept yet. That doesn't mean it has a bug.", "no fair answer": "It needs something that our setup can't give it, so this says nothing about it.", "no answer": "The check was cut off or failed on our side. It says nothing about the package.", proved: "Two separate programs agree that loading this version, and calling anything in it, can't reach outside itself unless it's handed something that can.", "not proved": "It wasn't proved. That can be a limit of the tool, and it isn't a finding against the package." };
  const CHECKER = { rattle: "Rattle at commit 3237c1496, our own build (SHA-256 f33002fb…)", quixote: "Quixote, the version in the repo that day", hail: "Hail, the version in the repo that day" }, FILES = "https://github.com/RattleFive-Dev/RattleFive/blob/main/";
  let on = null, index = null; const ready = () => on = on || fetch("config.json").then((r) => r.json()).then((c) => (c.features || []).includes("receipts")).catch(() => false);
  const page = (lang, name) => (lang === "rust" ? "#/crate/" : `#/${lang}/`) + name.split("/").map(encodeURIComponent).join("/").replace("%40", "@"), get = async (url) => { const r = await fetch(url); return { ok: r.ok, code: r.status, body: await r.json().catch(() => ({})) }; };
  const seal = (c) => link("#/receipt/" + c.id, c.answer);

  /** Every release with its date and the answers about exactly that one. Fills itself in, and stays empty if this part is off. */
  function versions(lang, name) {
    const box = el("div", "versions"); ready().then(async (yes) => {
      if (!yes) return; const r = await get("api/history/package?" + new URLSearchParams({ language: lang, name })).catch(() => ({ ok: false })); if (!r.ok) return; const d = r.body, t = el("table", "ballot"), body = el("tbody"), all = [...d.releases, ...d.undated]; let shown = 12;
      const fill = () => { body.replaceChildren(...all.slice(0, shown).map((v) => { const tr = el("tr"), end = el("td", "c-vote"); if (v.checks.length) for (const c of v.checks) { const s = el("span", "res " + (TINT[c.answer] || "held")); s.append(seal(c)); end.append(s, " "); } else end.append(el("span", "ver", "not checked")); tr.append(el("td", "c-name", v.version), el("td", "c-votes", v.at ? day(v.at) : "date not read"), end); return tr; })); more.hidden = shown >= all.length; };
      const more = el("button", "go", "Show all versions"); more.type = "button"; more.addEventListener("click", () => { shown = Infinity; fill(); }); t.append(body); fill();
      if (all.length) box.append(el("h3", null, `Versions and their checks, ${num(all.length + d.more)}`), t, more, el("p", "says small", "An answer is only about the version beside it. The date is when that version was published. Open an answer to see when it was checked, and how."));
    }); return box;
  }

  async function receipt(id) {
    if (!await ready()) return kit.frame(el("h2", null, "Receipt"), el("p", "says", "Receipts aren't on yet.")); const r = await get("api/proofs/" + encodeURIComponent(id)).catch(() => null); if (!location.hash.startsWith("#/receipt/")) return; if (!r) return kit.frame(kit.trouble()); if (!r.ok) return kit.frame(el("h2", null, "Receipt"), el("p", "says", r.body.error || "There is no receipt with that number."));
    const d = r.body, x = d.data, head = el("h2", null, d.name), dl = el("dl", "facts"), fact = (k, v) => { if (v != null && v !== "") { const dd = el("dd"); dd.append(v); dl.append(el("dt", null, k), dd); } }, links = el("p", "links"), back = link(page(d.language, d.name), "The package's page"), save = el("a", "go", "Download"); head.append(" ", el("span", "ver", d.version));
    save.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 1)], { type: "application/json" })); save.download = `receipt-${d.id}.json`;
    fact("Checked by", WORDS[d.kind] || d.kind); fact("Which build", CHECKER[d.kind === "linked" || d.kind === "repaired" ? "rattle" : d.kind]); fact("Checked on", day(d.at)); fact("The compiler's message", x.error); if ((x.features || []).length) fact("Features", x.features.join(", ")); if ((x.left_out || []).length) fact("Left out", x.left_out.join(", ")); fact("Time it took", x.seconds == null ? null : x.seconds + " s"); fact("Hash of the package", d.sha256);
    if ((x.stops || []).length) { const ul = el("ul", "others"); for (const s of x.stops) ul.append(el("li", null, s)); fact("Where it stopped", ul); } if (x.prover != null) fact("The two programs", `prover ${x.prover ? "yes" : "no"}, checker ${x.checker == null ? "not run" : x.checker ? "yes" : "no"}`); fact("Receipt", d.id);
    if (/^[\w./-]+\.jsonl#L\d+$/.test(d.file)) links.append(link(FILES + d.file, "The line in our public results")); links.append(back, save); const parts = [head, el("p", "verdict " + (TINT[d.answer] || "held"), d.answer), el("p", "says", MEANS[d.answer] || ""), dl, links];
    if (d.others.length) { const ul = el("ul", "others"); for (const o of d.others) { const li = el("li"); li.append(el("b", null, o.version), " ", seal(o), " ", el("span", "ver", `${WORDS[o.kind] || o.kind}, ${day(o.at)}`)); ul.append(li); } parts.push(el("h3", null, "Other answers about this package"), ul); }
    parts.push(el("p", "says small", "This is our record of the answer. The compiler's own output isn't kept with it, and nobody outside the project has repeated this check. You can: the README says how.")); kit.frame(...parts); document.title = `Receipt ${d.id} · Rattle 5`;
  }

  // ---------- a lock file that stays here ----------
  const key = (lang, n) => lang === "python" ? n.replace(/[-_.]+/g, "-").toLowerCase() : n;
  function measure(lock, list) {
    const known = list[lock.language], rows = lock.packages.map(([name, version]) => ({ name, version, kinds: (Object.hasOwn(known, key(lock.language, name)) && known[key(lock.language, name)][version]) || [] })), good = (r) => r.kinds.some((k) => k === "rattle" || k === "quixote" || k === "hail");
    return { language: lock.language, checked: rows.filter(good).length, total: rows.length, linked_only: rows.filter((r) => !good(r) && r.kinds.includes("linked")).length, repaired_copy_only: rows.filter((r) => r.kinds.length && r.kinds.every((k) => k === "repaired")).length, left_out: lock.left, rows, good };
  }
  async function list() { if (index) return index; const r = await get("api/proofs/index"); if (!r.ok) throw 0; return index = r.body; }
  async function stayHere(text, show, again) {
    const lock = readLock(text); if (!lock.packages.length) return show(el("h2", null, "Check it privately"), el("p", "problem", "We couldn't find any public packages in that."), again); let l; try { l = await list(); } catch (e) { return show(el("h2", null, "Check it privately"), el("p", "problem", "The list of checked packages can't be had right now. Nothing about your project was sent."), again); }
    const m = measure(lock, l), t = el("table", "ballot"), body = el("tbody"); for (const r of m.rows.sort((a, b) => m.good(b) - m.good(a) || a.name.localeCompare(b.name))) { const tr = el("tr"), end = el("td", "c-vote"); end.append(m.good(r) ? el("span", "res verified", m.language === "rust" ? "verified" : "proved") : el("span", "res held", r.kinds.includes("linked") ? "checked with others" : r.kinds.length ? "repaired copy only" : "not checked")); tr.append(el("td", "c-name", `${r.name} ${r.version}`), end); body.append(tr); } t.append(body);
    show(el("p", "name", "Your project, privately"), el("h2", null, `${num(m.checked)} of ${num(m.total)} packages ${m.language === "rust" ? "verified" : "proved"}`), el("p", "says", `At exactly the versions it uses, as of ${day(l.until)}. ${m.left_out ? `${num(m.left_out)} other${m.left_out === 1 ? " is" : "s are"} the project's own or from elsewhere. ` : ""}Nothing about your project left this browser, and it's gone when you leave the page.`), again, t);
  }
  return { ready, versions, receipt, stayHere, measure };
}
if (typeof module !== "undefined") module.exports = { makeEvidence };
