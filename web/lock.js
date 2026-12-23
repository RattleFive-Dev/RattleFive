// Reads a Cargo.lock in the visitor's browser. Only the name and version of packages from crates.io come out of here to be looked
// up: the visitor's own packages, and those from git or a private registry, are only counted.
function readLock(text) {
  const seen = new Map(); let left = 0;
  const parts = String(text).replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n").split(/^\[\[package\]\][ \t]*$/m).slice(1);
  for (const part of parts) {
    const own = part.split(/^\[/m)[0], field = (k) => (own.match(new RegExp(`^${k} = "([^"\\n]*)"[ \\t]*$`, "m")) || [])[1];
    const name = field("name"), version = field("version"), source = field("source") || "";
    if (!name || !version) continue;
    const open = source === "registry+https://github.com/rust-lang/crates.io-index" || source === "sparse+https://index.crates.io/";
    if (open && /^[A-Za-z0-9_-]{1,64}$/.test(name) && /^[0-9A-Za-z.+-]{1,100}$/.test(version)) seen.set(name + " " + version, [name, version]); else left++;
  }
  return { packages: [...seen.values()], left };
}
