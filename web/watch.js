// Packages that a visitor watches. The list stays in this browser. The site gives everybody the same file with every package's newest version
// and answer, and the comparing happens here, so we never learn what anyone watches.
//   localStorage "r5-watching": {v: 1, items: {"rust:NAME": {version, answer, since}}}
const Watching = (() => {
  const KEY = "r5-watching", MOST = 500, LANGS = ["rust", "python", "javascript"], key = (lang, name) => lang + ":" + (lang === "python" ? name.replace(/[-_.]+/g, "-").toLowerCase() : name);
  const fine = (x) => x && typeof x === "object" && typeof x.name === "string" && x.name.length < 215 && typeof x.version === "string" && x.version.length < 101 && typeof x.answer === "string" && x.answer.length < 30 && Number.isFinite(x.since);
  /** What's stored, without anything that isn't what it should be. */
  function parse(text) {
    const out = {}; let d; try { d = JSON.parse(text); } catch (e) { return out; }
    if (d && d.v === 1 && d.items && typeof d.items === "object") for (const [k, x] of Object.entries(d.items).slice(0, MOST)) if (LANGS.includes(k.split(":")[0]) && fine(x) && k === key(k.split(":")[0], x.name)) out[k] = { name: x.name, version: x.version, answer: x.answer, since: x.since };
    return out;
  }
  /** Compare the list with the site's file. `news` is new version, new answer, gone or nothing. A missing answer is never called a step back. */
  function compare(items, feed) {
    return Object.entries(items).map(([k, x]) => {
      const lang = k.slice(0, k.indexOf(":")), list = feed[lang] || {}, now = Object.hasOwn(list, k.slice(k.indexOf(":") + 1)) ? list[k.slice(k.indexOf(":") + 1)] : null;
      return { key: k, lang, ...x, now: now && { version: now[0], answer: now[1] }, news: !now ? "gone" : now[0] !== x.version ? "version" : now[1] !== x.answer ? "answer" : "" };
    }).sort((a, b) => (b.news !== "") - (a.news !== "") || a.name.localeCompare(b.name));
  }
  return { KEY, MOST, key, parse, compare };
})();
function makeWatch(kit) {
  const { el, link, num, day } = kit, SAYS = { verified: ["verified", "verified"], proved: ["verified", "proved"], passed: ["passed", "passed, not counted"], turned_down: ["turned_down", "turned down"], waiting: ["waiting", "waiting for its check"], unproved: ["held", "not proved"], held: ["held", "can't be checked yet"], flagged: ["flagged", "flagged for a person to look at"] };
  let on = null, feed = null, problem = "";
  const ready = () => on = on || fetch("config.json").then((r) => r.json()).then((c) => (c.features || []).includes("watches")).catch(() => false);
  const read = () => { try { return Watching.parse(localStorage.getItem(Watching.KEY)); } catch (e) { return {}; } };
  const write = (items) => { try { localStorage.setItem(Watching.KEY, JSON.stringify({ v: 1, items })); problem = ""; return true; } catch (e) { problem = "This browser won't let the page keep a list."; return false; } };
  const go = (text, act, cls = "go") => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", () => act(b)); return b; };
  const page = (lang, name) => (lang === "rust" ? "#/crate/" : `#/${lang}/`) + name.split("/").map(encodeURIComponent).join("/").replace("%40", "@");
  const seal = (a) => { const [cls, text] = SAYS[a] || ["held", "no answer"]; return el("span", "res " + cls, text); };
  const load = async () => feed = feed || await fetch("api/versions").then((r) => { if (!r.ok) throw 0; return r.json(); });

  /** The button on a package's page. */
  function button(lang, name) {
    const box = el("span"); ready().then((yes) => {
      if (!yes) return; const k = Watching.key(lang, name), b = go("", async () => {
        const items = read(); if (items[k]) { delete items[k]; write(items); return draw(); }
        if (Object.keys(items).length >= Watching.MOST) { b.textContent = `That's ${Watching.MOST}, the most a list can hold`; return; }
        b.disabled = true; try { const f = await load(), x = (f[lang] || {})[k.slice(lang.length + 1)]; if (!x) throw 0; items[k] = { name, version: x[0], answer: x[1], since: Math.floor(Date.now() / 1000) }; write(items); } catch (e) { b.disabled = false; b.textContent = "Couldn't add it. Try again"; return; } b.disabled = false; draw();
      });
      const draw = () => { const has = !!read()[k]; b.textContent = has ? "Watching" : "Watch it"; b.classList.toggle("on", has); b.setAttribute("aria-pressed", has); b.title = "The list stays in this browser"; }; draw(); box.append(b, " ", link("#/watching", "Your list"));
    }); return box;
  }
  /** For a lock file: watch everything in it that we know. */
  function all(lang, names) {
    const box = el("span"); ready().then((yes) => { if (!yes || !names.length) return; box.append(go("Watch these packages", async (b) => {
      b.disabled = true; try { const f = await load(), items = read(); let n = 0, left = 0; for (const name of new Set(names)) { const k = Watching.key(lang, name), x = (f[lang] || {})[k.slice(lang.length + 1)]; if (!x || items[k]) continue; if (Object.keys(items).length >= Watching.MOST) { left++; continue; } items[k] = { name, version: x[0], answer: x[1], since: Math.floor(Date.now() / 1000) }; n++; }
        box.replaceChildren(el("span", "says", write(items) ? `${num(n)} added to your list in this browser${left ? `, and ${num(left)} left out because it's full` : ""}. ` : problem + " "), link("#/watching", "Your list")); } catch (e) { b.disabled = false; b.textContent = "Couldn't. Try again"; }
    })); }); return box;
  }

  async function show() {
    const head = () => [el("h2", null, "What you watch")]; if (!await ready()) return kit.take(...head(), el("p", "says", "This part of the site isn't open yet."));
    const items = read(), count = Object.keys(items).length, parts = [...head(), el("p", "says", "The list is kept in this browser and never sent to us. We give everybody the same file of versions and answers, and your browser compares them.")]; if (problem) parts.push(el("p", "problem", problem));
    if (!count) return kit.take(...parts, el("p", "says", "Nothing yet. Open a package and choose Watch it, or check your project and watch everything in it."));
    let f; try { feed = null; f = await load(); } catch (e) { return kit.take(...parts, kit.trouble()); } if (!location.hash.startsWith("#/watching")) return;
    const rows = Watching.compare(items, f), news = rows.filter((r) => r.news), t = el("table", "ballot"), body = el("tbody");
    parts.push(el("p", "says", news.length ? `${num(news.length)} of ${num(count)} changed since you last looked.` : `Nothing changed in the ${num(count)} you watch.`));
    for (const r of rows) {
      const tr = el("tr"), name = el("td", "c-name"), then = el("td", "c-votes"), end = el("td", "c-vote"); name.append(link(page(r.lang, r.name), r.name)); then.append(el("span", "ver", r.version), " ", seal(r.answer));
      if (r.news === "gone") then.append(el("p", "says small", "It isn't in our list any more.")); else if (r.news) { const now = el("p", "says small"); now.append(el("b", null, r.news === "version" ? "New version " + r.now.version : "New answer"), " ", seal(r.now.answer)); if (r.now.answer === "waiting") now.append(" That says nothing about it yet."); else if (r.now.answer === "turned_down") now.append(" It uses something the compiler doesn't accept yet. That doesn't mean it has a bug."); then.append(now); }
      if (r.news && r.now) end.append(go("Seen", () => { const x = read(); if (x[r.key]) { x[r.key] = { ...x[r.key], ...r.now, since: Math.floor(Date.now() / 1000) }; write(x); } show(); }), " "); const off = go("Stop", () => { const x = read(); delete x[r.key]; write(x); show(); }); off.setAttribute("aria-label", "Stop watching " + r.name); end.append(off); tr.append(name, then, end); body.append(tr);
    }
    t.append(body); const row = el("p", "links"), save = el("a", "go", "Export"); save.href = URL.createObjectURL(new Blob([JSON.stringify({ v: 1, items }, null, 1)], { type: "application/json" })); save.download = "rattle5-watching.json";
    const clear = go("Clear the list", (b) => { if (b.dataset.sure) { try { localStorage.removeItem(Watching.KEY); } catch (e) {} return show(); } b.dataset.sure = "1"; b.textContent = "Clear all of it?"; setTimeout(() => { delete b.dataset.sure; b.textContent = "Clear the list"; }, 4000); }); row.append(save, clear);
    parts.push(t, row, el("p", "says small", "An answer is only about the version beside it. If you want a new version checked sooner, open its page: RFIVE holders can vote for it there. Nothing is voted for by itself.")); kit.take(...parts);
  }
  return { button, all, show };
}
if (typeof module !== "undefined") module.exports = { Watching };
