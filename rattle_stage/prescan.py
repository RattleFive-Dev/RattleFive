"""Prescan: guess, from the source text alone, how likely a Ready crate is to pass Rattle's R1 check.

It decides what the build machine tries first. It proves nothing and never changes a crate's status.
Each rule comes from Rattle's own docs at commit 3237c14:
  D  rattle/tests/dialect/README.md, "Limits" and "What still needs a proof"
  R  rattle/docs/REFERENCE.md, "What is missing"
  P  rattle/compiler/proving/proof-terms/README.md, "What is unsupported"
  C  rattle/compiler/syntax/expand/src/conditions.rt, which `cfg` conditions hold
  B  rattle/bazel/rules.bzl: a proved library's unit tests are built and proved with it
So each crate gets two tiers: `tier` counts its unit tests, as Rattle does, and `library` leaves them out.
The code is only read. Nothing is extracted to disk, built or run.

  python -m rattle_stage.prescan READY.jsonl OUT.jsonl     each input line: [full_name, crate, version, downloads]
"""
import json
import posixpath
import re
import sys
import tomllib
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from rattle_stage.workspace import NotPortable, build_module
from scanner.scan import read_archive

TIERS = ("likely", "possible", "needs_proof", "empty", "blocked")      # empty: no functions, so a pass would mean nothing

# Rattle refuses these outright.
BLOCKED = [(re.compile(p), why) for p, why in (
    (r"(?<!['\w])static\s+mut\b", "static mut (R)"),
    (r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?union\s+[A-Z]\w*", "union (R)"),
    (r"#\s*\[\s*repr\s*\([^)]*\bpacked\b", "repr(packed) (R)"),
    (r"#\s*\[\s*repr\s*\([^)]*\b[ui]128\b", "128-bit repr (R)"),
    (r"#\s*\[\s*repr\s*\(\s*C\b[^)]*\)\s*\](?:\s*#\s*\[[^\]]*\])*\s*(?:pub(?:\([^)]*\))?\s+)?enum\b", "repr(C) on an enum (R)"),
    (r"\b(?:global_|naked_)?asm!\s*[({\[]", "inline assembly (R)"),
    (r"\b(?:core|std)::arch\b", "core::arch (R)"),
    (r"\bGlobalAlloc\b", "GlobalAlloc (R)"),
    (r"\bread_volatile\b", "read_volatile (R)"),
    (r"#\s*\[\s*link\s*\(", "#[link] (R)"),
    (r"\bextern\s+\"\s*system\s*\"", 'extern "system" (R)'),
    (r"\bextern\s+\"[^\"]*\"\s*fn\b", "functions that foreign code calls (R)"),
    (r"\bprocess::Command\b|\bprocess::\{[^}]*\bCommand\b", "starting a process (R)"),
    (r"\*\s*(?:const|mut)\s*\[(?![^\]]*;)", "a raw pointer to a slice (D)"),
    (r"\bslice_from_raw_parts", "a raw pointer to a slice (D)"),
    (r"\bimpl\b[^{};]*\bfor\s+dyn\b", "a trait implemented for a dyn (D)"),
    (r"\bfn\s+clone_from\b", "a written clone_from (D)"),
    (r"\b(?:Pin::new_unchecked|map_unchecked(?:_mut)?)\b", "unchecked Pin methods (D)"),
    (r"\bRefMut::filter_map\b", "RefMut::filter_map (D)"),
    (r"\binclude_str!\s*\(\s*(?!\s*\")", "include_str! of a computed path (D)"),
    (r"#!\s*\[\s*feature\s*\(", "nightly features"),
)]
ITERATOR_BLOCKED = {"fold": "its own Iterator::fold (D)"}
ITERATOR_PROOF = {n: f"its own Iterator::{n}, which owes a proof (D)" for n in ("count", "last", "nth", "nth_back")}

# Allowed, but known to be where proofs or lookups go wrong. (pattern, reason, points)
RISKS = [(re.compile(p), why, pts) for p, why, pts in (
    (r"\basync\b|\.await\b", "async code", 3),
    (r"\bdyn\s+[\w:]", "dyn traits", 1),
    (r"\bfor\s*<\s*'", "for<'a> bounds (P)", 3),
    (r"\btype\s+\w+\s*<\s*'", "generic associated types (D, P)", 3),
    (r"\bimpl\b[^{};]*\bfor\s+(?:str|\[)", "impls for str or slices (D)", 2),
    (r"\bthread_local!", "thread locals (D)", 2),
    (r"\bstatic\s+\w+\s*:", "statics (P)", 1),
    (r"\b(?:TypeId|type_name|dyn\s+Any)\b", "TypeId or type_name (D)", 3),
    (r"\bconst\s+\w+\s*:\s*Self\b", "constants of Self (D)", 2),
    (r"\bmem::discriminant\b", "mem::discriminant (D)", 1),
    (r"\bmacro_rules!", "macros (D)", 1),
    (r"\bstd::(?:net|os|env|fs|thread)\b", "system access", 2),
    (r"\bformat_args!", "format_args! (D)", 1),
    (r"\bpeekable\s*\(", "Peekable (D)", 1),
)]


def strip(src):
    """Blank out comments and the insides of literals, keeping every newline and the quotes."""
    out, i, n = [], 0, len(src)
    keep = lambda s: re.sub(r"[^\n]", " ", s)
    raw = re.compile(r'(?:b|c)?r(#*)"')
    char = re.compile(r"b?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^\\'\n])'", re.S)
    special = re.compile(r"""//|/\*|(?:b|c)?r#*"|"|b?'""")
    while i < n:
        m = special.search(src, i)
        if not m:
            out.append(src[i:])
            break
        j = m.start()
        out.append(src[i:j])
        two = src[j:j + 2]
        if two == "//":
            e = src.find("\n", j)
            e = n if e < 0 else e
            out.append(" " * (e - j))
        elif two == "/*":
            depth, e = 1, j + 2
            while e < n and depth:
                k = re.compile(r"/\*|\*/").search(src, e)
                if not k:
                    e = n
                    break
                depth += 1 if k.group() == "/*" else -1
                e = k.end()
            out.append(keep(src[j:e]))
        elif src[j] == '"':
            e = j + 1
            while e < n and src[e] != '"':
                e += 2 if src[e] == "\\" else 1
            e = min(n, e + 1)
            body = src[j + 1:e - 1]
            before = src[max(0, j - 24):j]
            # an ABI, a path or a condition's value is syntax here, so it stays
            out.append(src[j:e] if re.search(r"(?:\bextern\s*|include_str!\s*\(\s*|\b(?:path|feature|panic|target_\w+)\s*=\s*)$", before) else '"' + keep(body) + '"')
        elif (r := raw.match(src, j)) and not (j and (src[j - 1].isalnum() or src[j - 1] == "_")):
            end = '"' + r.group(1)
            e = src.find(end, r.end())
            e = n if e < 0 else e + len(end)
            out.append('"' + keep(src[j + 1:e - 1]) + '"')
        elif c := char.match(src, j):
            e = c.end()
            out.append("' '" + " " * (e - j - 3))
        else:                                   # a lifetime, or an identifier that ends in r
            e = j + 1
            out.append(src[j:e])
        i = e
    return "".join(out)


PAIRS = {"(": ")", "[": "]", "{": "}"}
ITEM = re.compile(r"\s*(?:pub\b(?:\s*\([^)]*\))?\s*)?(?:default\s+)?(?:unsafe|async|const|extern|fn|impl|struct|enum|trait|mod|use|"
                  r"type|static|macro_rules|union|let)\b")


def close(code, at):
    """The index after the bracket that matches the one at `at`."""
    stack = []
    for m in re.compile(r"[()\[\]{}]").finditer(code, at):
        c = m.group()
        if c in PAIRS:
            stack.append(PAIRS[c])
        elif stack:
            if stack.pop() != c:
                return len(code)
            if not stack:
                return m.end()
    return len(code)


def item_end(code, at):
    """The index after what an attribute that ends at `at` stands on: an item, a field, an arm or a statement."""
    while m := re.compile(r"\s*#\s*\[").match(code, at):
        at = close(code, m.end() - 1)
    is_item, i, marks = ITEM.match(code, at), at, re.compile(r"[()\[\]{};,]")
    while m := marks.search(code, i):
        c = m.group()
        if c == "{":
            return close(code, m.start())
        if c in PAIRS:
            i = close(code, m.start())
        elif c in ")]}":
            return m.start()                    # the end of what holds it
        elif c == ";" or not is_item:
            return m.end()
        else:
            i = m.end()
    return len(code)


VALUES = {"panic": {"abort"}, "target_arch": {"x86_64"}, "target_endian": {"little"}, "target_family": {"unix"},
          "target_has_atomic": {"8", "16", "32", "64", "ptr"}, "target_os": {"linux"}, "target_pointer_width": {"64"},
          "target_vendor": {"unknown"}, "target_abi": {""}, "target_env": {""}}
WORD = re.compile(r'\s*(?:([A-Za-z_]\w*)|"([^"]*)"|([(),=]))')


def holds(condition, features, tests):
    """Whether a condition holds, by Rattle's own table (C). None if it isn't one, as in a macro's rule."""
    words, i = [], 0
    condition = condition.strip()
    while i < len(condition):
        m = WORD.match(condition, i)
        if not m:
            return None
        words.append(m.group(1) or m.group(3) or '"' + (m.group(2) or ""))
        i = m.end()
    words.reverse()

    def one():
        name = words.pop()
        if words and words[-1] == "(":
            words.pop()
            parts = []
            while words[-1] != ")":
                parts.append(one())
                if words[-1] == ",":
                    words.pop()
            words.pop()
            return {"all": all(parts), "any": any(parts), "not": not all(parts)}[name]
        if words and words[-1] == "=":
            words.pop()
            value = words.pop()[1:]
            return value in features if name == "feature" else value in VALUES.get(name, ())
        return tests if name == "test" else name in ("debug_assertions", "unix", "true")

    try:
        value = one()
        return None if [w for w in words if w != ","] else value
    except (IndexError, KeyError):
        return None


ATTRIBUTE = re.compile(r"#\s*(!?)\s*\[\s*(cfg_attr|cfg|test|bench)\b")


def apply_conditions(code, features, tests):
    """Leave out what a false `cfg` marks, as Rattle does before anything else."""
    out, i = [], 0
    while m := ATTRIBUTE.search(code, i):
        out.append(code[i:m.start()])
        opening = code.index("[", m.start())
        end, kind, inner = close(code, opening), m.group(2), m.group(1)
        i = end
        body = code[m.end():end - 1].strip()
        if kind in ("test", "bench"):
            value = tests if not body else None
        elif not body.startswith("("):
            value = None
        elif kind == "cfg":
            value = holds(body[1:-1], features, tests)
        else:
            depth, cut = 0, len(body) - 1
            for k, c in enumerate(body):
                depth += (c == "(") - (c == ")")
                if c == "," and depth == 1:
                    cut = k
                    break
            if holds(body[1:cut], features, tests) is not False:
                out.append(f"#{inner}[{body[cut + 1:-1].strip()}]")
            continue
        if value is False:
            if inner:
                return ""                       # the whole file
            i = item_end(code, end)
    out.append(code[i:])
    return "".join(out)


MODULE = re.compile(r'((?:#\s*\[[^\]]*\]\s*)*)(?:pub(?:\s*\([^)]*\))?\s+)?\bmod\s+(?:r#)?(\w+)\s*;')


def reachable(stripped, root, features, tests):
    """{path: code} of the modules that this choice of conditions reaches from the root."""
    out, todo = {}, [root]
    while todo:
        path = todo.pop()
        if path in out or path not in stripped:
            continue
        code = out[path] = apply_conditions(stripped[path], features, tests)
        folder, name = posixpath.split(path)
        own = folder if path == root or name == "mod.rs" else posixpath.join(folder, name[:-3])
        for m in MODULE.finditer(code):
            given = re.search(r'\bpath\s*=\s*"([^"]+)"', m.group(1))
            if given:
                todo.append(posixpath.normpath(posixpath.join(folder, given.group(1))))
                continue
            # a file for a module inside an inline one is in a folder of that name, so any folder below may hold it
            here = [f"{own}/{m.group(2)}.rs", f"{own}/{m.group(2)}/mod.rs"]
            found = [p for p in here if p in stripped] or [
                p for p in stripped if p.startswith(own + "/") and p.endswith((f"/{m.group(2)}.rs", f"/{m.group(2)}/mod.rs"))]
            todo.extend(found)
    return out


def inspect(sources, absent=()):
    """sources: {path: code} after `reachable`. absent: crates that this build doesn't have."""
    blocked, proof, risks = {}, {}, {}
    unsafe_blocks = unsafe_fns = lines = 0
    for path in sorted(sources):
        code = sources[path]
        lines += sum(1 for ln in code.split("\n") if ln.strip())
        for pat, why in BLOCKED:
            if pat.search(code):
                blocked.setdefault(why, path)
        for name in absent:
            if re.search(rf"(?<![\w:])(?:::)?{name}::|\bextern\s+crate\s+{name}\b|\buse\s+(?:::)?{name}\s*[;:]", code):
                blocked.setdefault(f"needs the {name} crate", path)
        for m in re.finditer(r"\bimpl\b[^{};]*\b(?:DoubleEnded|ExactSize)?Iterator\s+for\b[^{;]*\{", code):
            body = code[m.start():close(code, m.end() - 1)]
            for name in re.findall(r"\bfn\s+(\w+)", body):
                if name in ITERATOR_BLOCKED:
                    blocked.setdefault(ITERATOR_BLOCKED[name], path)
                elif name in ITERATOR_PROOF:
                    proof.setdefault(ITERATOR_PROOF[name], path)
        unsafe_blocks += len(re.findall(r"\bunsafe\s*\{", code))
        unsafe_fns += len(re.findall(r"\bunsafe\s+(?:extern\s+\"[^\"]*\"\s*)?(?:fn|impl|trait)\b", code))
        for pat, why, pts in RISKS:
            if pat.search(code):
                risks[why] = pts
    if unsafe_blocks or unsafe_fns:
        proof[f"unsafe code: {unsafe_blocks} blocks, {unsafe_fns} unsafe items"] = ""
    points = sum(risks.values()) + min(8, lines // 400)
    has_functions = any(re.search(r"\bfn\s+\w", c) for c in sources.values())
    tier = "blocked" if blocked else "empty" if not has_functions else "needs_proof" if proof else "possible" if points >= 4 else "likely"
    reasons = [f"{w} in {p}" if p else w for w, p in list(blocked.items()) + list(proof.items())] + sorted(risks)
    return {"tier": tier, "points": points, "lines": lines, "reasons": reasons[:10]}


def look(files, info):
    """Both tiers of a crate's sources."""
    manifest = tomllib.loads(files["Cargo.toml"].decode("utf-8"))
    absent = {str(n).replace("-", "_") for t in ("dependencies", "dev-dependencies") for n in manifest.get(t) or {}}
    absent = sorted((absent | {"test"}) - {info["target"], "core", "std", "alloc"})
    stripped = {p: strip(b.decode("utf-8", errors="replace")) for p, b in files.items() if p.startswith("src/") and p.endswith(".rs")}
    features = set(info["features"])
    library = inspect(reachable(stripped, info["root"], features, False), absent)
    whole = inspect(reachable(stripped, info["root"], features, True), absent)
    return {**whole, "library": library["tier"], "library_points": library["points"], "library_lines": library["lines"],
            "library_reasons": library["reasons"]}


def prescan(archive, crate, version):
    try:
        _, info = build_module(archive, crate, version)
    except NotPortable as e:
        return refused("blocked", str(e))
    return look(read_archive(archive)[0], info)


def refused(tier, why):
    return {"tier": tier, "points": 0, "lines": 0, "reasons": [why], "library": tier, "library_points": 0, "library_lines": 0,
            "library_reasons": [why]}


def _one(row):
    from scanner.sources import CratesIO
    name, crate, version, downloads = row[:4]
    out = {"full_name": name, "crate": crate, "version": version, "downloads": downloads}
    for attempt in (1, 2):
        try:
            return {**out, **prescan(CratesIO.download(None, crate, version), crate, version)}
        except Exception as e:
            error = f"{type(e).__name__}: {e}"[:200]
    return {**out, **refused("error", error)}


def _batch(rows):
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(_one, rows))


def main(ready, out):
    rows = [json.loads(line) for line in open(ready, encoding="utf-8")]
    try:
        done = {json.loads(line)["full_name"] for line in open(out, encoding="utf-8")}
    except FileNotFoundError:
        done = set()
    todo = [r for r in rows if r[1] and r[2] and r[0] not in done]
    print(f"{len(rows)} ready, {len(done)} done, {len(todo)} to read", flush=True)
    batches, n = [todo[i:i + 40] for i in range(0, len(todo), 40)], len(done)
    with ProcessPoolExecutor(6) as pool, open(out, "a", encoding="utf-8", newline="\n") as f:
        for result in pool.map(_batch, batches):
            f.writelines(json.dumps(r) + "\n" for r in result)
            f.flush()
            n += len(result)
            if n % 2000 < 40:
                print(f"{n} read", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
