// Saved walks: a list of buildings on the map with a note for each, kept in this browser or packed into a link. A walk only names packages. It can't
// change a color, an answer or a vote. Buildings are kept by name, because a place on the map moves when downloads change.
//   #/map?walk=1.BASE64URL     {t: title, n: note, v: map|fly|walk, m: "2025-12" or nothing, s: [[r|p|j, name, note], ...]}
const Walks = (() => {
  const KEY = "r5-walks", LETTER = { r: "rust", p: "python", j: "javascript" }, STOPS = 30, SAVED = 40, LONGEST = 6000, TEXT = { t: 60, n: 200, s: 160 };
  const NAME = { r: /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/, p: /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/, j: /^(?:@[A-Za-z0-9~][A-Za-z0-9._~-]{0,100}\/)?[A-Za-z0-9~_][A-Za-z0-9._~-]{0,212}$/ };
  const flat = (s, most) => typeof s === "string" ? s.replace(/[\p{C}\p{Z}\s]+/gu, " ").trim().slice(0, most) : "";
  /** A walk with everything that isn't what it should be taken out, or null. */
  function clean(d) {
    if (!d || typeof d !== "object" || !Array.isArray(d.s)) return null; const t = flat(d.t, TEXT.t), s = [];
    for (const x of d.s.slice(0, STOPS)) if (Array.isArray(x) && Object.hasOwn(NAME, x[0]) && typeof x[1] === "string" && NAME[x[0]].test(x[1])) s.push([x[0], x[1], flat(x[2], TEXT.s)]);
    const m = typeof d.m === "string" && /^20\d\d-(0[1-9]|1[0-2])$/.test(d.m) ? d.m : ""; return s.length ? { t: t || "A walk", n: flat(d.n, TEXT.n), v: ["map", "fly", "walk"].includes(d.v) ? d.v : "walk", m, s } : null;
  }
  function pack(w) { const b = new TextEncoder().encode(JSON.stringify(clean(w))); let s = ""; for (const x of b) s += String.fromCharCode(x); return "1." + btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function unpack(text) {
    if (typeof text !== "string" || text.length > LONGEST || !/^1\.[A-Za-z0-9_-]+$/.test(text)) return null;
    try { return clean(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(atob(text.slice(2).replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))))); } catch (e) { return null; }
  }
  const saved = (text) => { try { const d = JSON.parse(text); return Array.isArray(d) ? d.map(clean).filter(Boolean).slice(0, SAVED) : []; } catch (e) { return []; } };
  return { KEY, LETTER, STOPS, SAVED, LONGEST, TEXT, clean, pack, unpack, saved };
})();
function makeWalks(kit, map) {
  const { el, num } = kit, calm = matchMedia("(prefers-reduced-motion: reduce)"), letter = (lang) => lang[0]; let on = false, panel = false, making = null, editing = -1, playing = null, at = 0, timer = 0, note = "";
  const go = (text, act, cls) => { const b = el("button", cls || null, text); b.type = "button"; b.addEventListener("click", () => act(b)); return b; };
  const read = () => { try { return Walks.saved(localStorage.getItem(Walks.KEY)); } catch (e) { return []; } }, write = (all) => { try { localStorage.setItem(Walks.KEY, JSON.stringify(all)); return true; } catch (e) { note = "This browser won't let the page keep walks."; return false; } };
  const spot = (x) => map.find(Walks.LETTER[x[0]], x[1]);
  const halt = () => { clearTimeout(timer); timer = 0; };
  function visit(i) { at = Math.max(0, Math.min(playing.s.length - 1, i)); const p = spot(playing.s[at]); if (p && !(p.gone && !playing.m)) map.open(p, playing.m); else map.card(); }
  function play(w, i = 0) { halt(); panel = false; making = null; playing = w; map.see(w.v); visit(i); }
  function auto() { if (timer) { halt(); return map.card(); } const step = () => { if (!playing || at >= playing.s.length - 1) { halt(); return map.card(); } visit(at + 1); timer = setTimeout(step, 6000); }; timer = setTimeout(step, 6000); map.card(); }
  function line(name, value, most, set) { const i = el("input"); i.value = value; i.maxLength = most; i.placeholder = name; i.setAttribute("aria-label", name); i.addEventListener("input", () => set(i.value)); i.addEventListener("keydown", (e) => e.stopPropagation()); return i; }

  function list(box) {
    const shut = go("×", () => { panel = false; map.card(); }, "shut"); shut.setAttribute("aria-label", "Close"); const all = read(); box.append(shut, el("h2", null, "Walks"), el("p", "small", "A walk goes from building to building with your notes. Walks are kept in this browser. A shared link carries the whole walk, and we never see it."));
    if (note) { box.append(el("p", "small", note)); note = ""; }
    all.forEach((w, i) => { const row = el("div", "walk"), say = el("p", "small"); row.append(el("h3", null, w.t), el("p", "small", `${num(w.s.length)} stop${w.s.length === 1 ? "" : "s"}${w.m ? ", in " + w.m : ""}`)); const b = el("p", "acts");
      const gone = go("Delete", () => { if (!gone.dataset.sure) { gone.dataset.sure = "1"; gone.textContent = "Delete it?"; return; } const x = read(); x.splice(i, 1); write(x); map.card(); });
      b.append(go("Play", () => play(w)), go("Edit", () => { making = JSON.parse(JSON.stringify(w)); editing = i; map.card(); }), go("Share", async () => { const to = location.origin + location.pathname + "#/map?walk=" + Walks.pack(w); if (to.length > Walks.LONGEST) { say.textContent = "It's too long for a link. Shorten some notes."; return; } try { await navigator.clipboard.writeText(to); say.textContent = "Link copied."; } catch (e) { const f = el("input"); f.readOnly = true; f.value = to; say.replaceChildren(f); f.select(); } }), gone); row.append(b, say); box.append(row); });
    box.append(all.length >= Walks.SAVED ? el("p", "small", `That's ${Walks.SAVED}, the most this browser keeps.`) : go("Make a walk", () => { making = { t: "", n: "", v: map.view(), m: map.month(), s: [] }; editing = -1; panel = false; map.card(); }, "go"));
  }
  /** The part of the card that a walk being made or played needs. `p` is the chosen building, if there is one. */
  function maker(box, p) {
    const w = making, part = el("div", "walk"); part.append(el("h3", null, editing < 0 ? "Your new walk" : "Change this walk"), line("Name of the walk", w.t, Walks.TEXT.t, (v) => w.t = v), line("What it's about", w.n, Walks.TEXT.n, (v) => w.n = v)); const ol = el("ol");
    w.s.forEach((x, i) => { const li = el("li"), here = spot(x), head = el("div"), move = (by, t, says) => { const b = go(t, () => { const [y] = w.s.splice(i, 1); if (by) w.s.splice(i + by, 0, y); map.card(); }); b.className = "by"; b.setAttribute("aria-label", says + " " + x[1]); return b; }; head.append(go(x[1], () => here && map.open(here)), ...(i ? [move(-1, "↑", "Move up")] : []), ...(i < w.s.length - 1 ? [move(1, "↓", "Move down")] : []), move(0, "×", "Take out")); li.append(head, line("A note", x[2], Walks.TEXT.s, (v) => x[2] = v)); ol.append(li); }); part.append(ol);
    if (!p) part.append(el("p", "small", w.s.length ? "Choose another building to add it." : "Choose a building on the map to start.")); else if (w.s.length >= Walks.STOPS) part.append(el("p", "small", `That's ${Walks.STOPS} stops, the most a walk can have.`)); else part.append(go(`Add ${p.name}`, () => { w.s.push([letter(p.city.lang), p.name, ""]); map.card(); }, "go"));
    const acts = el("p", "acts"), save = go("Save", () => { const c = Walks.clean(w), all = read(); if (!c) return; if (editing < 0) all.unshift(c); else all[editing] = c; if (write(all)) making = null; panel = true; map.open(null); map.card(); }), look = go("Preview", () => { const c = Walks.clean(w); if (c) { const kept = making, was = editing; play(c); playing.back = () => { making = kept; editing = was; }; } }); save.disabled = look.disabled = !w.s.length; acts.append(save, look, go("Cancel", () => { making = null; panel = true; map.card(); })); part.append(acts); box.append(part);
  }
  function player(box) {
    const w = playing, x = w.s[at], part = el("div", "walk"), acts = el("p", "acts"), p = spot(x), b = (t, by, off, says) => { const y = go(t, () => { halt(); visit(at + by); }); y.disabled = off; y.setAttribute("aria-label", says); return y; };
    part.append(el("h3", null, w.t)); if (!at && w.n) part.append(el("p", null, w.n)); part.append(el("p", "small", `Stop ${at + 1} of ${w.s.length}: ${x[1]}`)); if (!p) part.append(el("p", "small", "This package isn't on the map any more.")); if (x[2]) part.append(el("p", null, x[2]));
    acts.append(b("‹", -1, !at, "The stop before"), b("›", 1, at === w.s.length - 1, "The next stop")); if (!calm.matches && w.s.length > 1) { const y = go(timer ? "Pause" : "Play", auto); acts.append(y); }
    if (w.shared) acts.append(go("Keep it", () => { const all = read(); if (all.length < Walks.SAVED) { all.unshift(Walks.clean(w)); if (write(all)) { w.shared = false; map.card(); } } })); acts.append(go("End", () => { const back = w.back; halt(); playing = null; if (back) back(); map.card(); })); part.append(acts); box.append(part);
  }
  return {
    async start(bar) { try { const c = await fetch("config.json").then((r) => r.json()); if (!(c.features || []).includes("walks")) return; } catch (e) { return; } on = true; bar.append(go("Walks", () => { halt(); playing = null; making = null; panel = !panel; if (panel) map.open(null); map.card(); }, "road keep")); map.land(); },
    /** A shared walk in the address. It's taken out of the address, so that moving on doesn't start it again. */
    land(query) { if (!on) return; const text = new URLSearchParams(query).get("walk"); if (text == null) return; const w = Walks.unpack(text); history.replaceState(null, "", "#/map"); if (!w) { note = "That link doesn't hold a walk that we can read."; panel = true; return map.card(); } w.shared = true; play(w); },
    /** Returns true if it took the whole card. */
    card(box, p) { if (!on) return false; if (playing) { player(box); return !p; } if (making) { maker(box, p); return !p; } if (panel && !p) { list(box); return true; } return false; },
    stop() { halt(); },
  };
}
if (typeof module !== "undefined") module.exports = { Walks };
