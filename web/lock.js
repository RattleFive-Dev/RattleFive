// Reads a project's list of packages in the visitor's browser: Cargo.lock, package-lock.json, poetry.lock, uv.lock or requirements.txt. Only the
// name and version of packages from crates.io, npm or PyPI come out of here to be looked up: the visitor's own packages, and those from git or a
// private registry, are only counted.
function readLock(text) {
  text = String(text).replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
  const seen = new Map(); let left = 0, language = "rust";
  const add = (name, version) => seen.set(name + " " + version, [name, version]), out = () => ({ packages: [...seen.values()], left, language });
  if (/^\s*\{/.test(text)) {                                                       // package-lock.json
    language = "javascript"; let d; try { d = JSON.parse(text); } catch (e) { return out(); }
    const good = (n, v) => typeof n === "string" && typeof v === "string" && n.length <= 214 && /^(?:@[\w.~-]+\/)?[\w.~-]+$/.test(n) && /^[0-9A-Za-z.+-]{1,100}$/.test(v);
    const take = (name, p) => { const r = p.resolved; if (p.link || p.inBundle && !r) return; if (good(name, p.version) && (r == null || /^https:\/\/registry\.(?:npmjs\.org|yarnpkg\.com)\//.test(r))) add(name, p.version); else left++; };
    if (d && d.packages && typeof d.packages === "object") {
      for (const [path, p] of Object.entries(d.packages)) if (p && typeof p === "object" && path.includes("node_modules/")) take(p.name || path.slice(path.lastIndexOf("node_modules/") + 13), p);
    } else if (d && d.lockfileVersion && d.dependencies) {
      const walk = (deps, deep) => { for (const [name, p] of Object.entries(deps || {})) if (p && typeof p === "object" && deep < 50) { take(name, p); walk(p.dependencies, deep + 1); } }; walk(d.dependencies, 0);
    }
    return out();
  }
  const parts = text.split(/^\[\[package\]\][ \t]*$/m), python = (n) => /^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$/.test(n);
  if (parts.length > 1) {
    const uv = /^source = \{/m.test(text), poetry = /^python-versions = /m.test(text); if (uv || poetry) language = "python";
    for (const part of parts.slice(1)) {
      const own = part.split(/^\[(?!\[?package\.source)/m)[0], top = part.split(/^\[/m)[0], field = (k) => (top.match(new RegExp(`^${k} = "([^"\\n]*)"[ \\t]*$`, "m")) || [])[1];
      const name = field("name"), version = field("version"), source = field("source") || "";
      if (!name || !version) { if (name && uv) left++; continue; }
      if (language === "python") {
        const open = uv ? /^source = \{ registry = "https:\/\/pypi\.org\/simple\/?" \}/m.test(top) : !/^\[package\.source\]/m.test(own);
        if (open && python(name) && version.length <= 100) add(name, version); else left++;
        continue;
      }
      const open = source === "registry+https://github.com/rust-lang/crates.io-index" || source === "sparse+https://index.crates.io/";
      if (open && /^[A-Za-z0-9_-]{1,64}$/.test(name) && /^[0-9A-Za-z.+-]{1,100}$/.test(version)) add(name, version); else left++;
    }
    return out();
  }
  if (/^\[/m.test(text)) return out();                                             // some other TOML file, such as Cargo.toml
  const lines = text.replace(/\\\n/g, " ").split("\n").map((s) => s.replace(/(?:^|\s)#.*$/, "").trim()).filter(Boolean), pinned = lines.map((s) => s.match(/^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:(===?|~=|>=|<=|!=|<|>)\s*([0-9A-Za-z.+!*-]+)[^;]*)?(?:;.*|\s--hash.*)?$/));
  if (lines.length && pinned.filter(Boolean).length >= lines.length / 2) {          // requirements.txt; without == we look at the newest release
    language = "python";
    lines.forEach((s, i) => { const m = pinned[i]; if (m && python(m[1])) add(m[1], m[2] && m[2].startsWith("==") && !m[3].includes("*") ? m[3] : ""); else if (!s.startsWith("-") || /^-e\b/.test(s)) left++; });
  }
  return out();
}
