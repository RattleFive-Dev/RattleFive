"""Rattle Repair, step one: small source edits that take away a blocker without changing what the code computes.

    python -m rattle_stage.repair PRESCAN.jsonl OUT.jsonl

Nothing here compiles or runs a crate. A repaired crate is only a candidate: the precheck reads it again, and
the verdict is Rattle's. Every edit is kept as a diff. The rules:

  clone_from      a written `clone_from` goes, so the provided one is used. Same value; it may allocate more.
  fold            an impl's own `Iterator::fold` goes, so the provided one, which calls `next`, is used.
                  The same if the author's version agrees with `next`, as the trait asks. It may be slower.
  include_bytes   `include_bytes!("file")` becomes the file's bytes, written out.
  include_str     `concat!(env!("CARGO_MANIFEST_DIR"), "/file")` becomes the plain relative path.
"""
import difflib, hashlib, io, json, posixpath, re, sys, tarfile
from concurrent.futures import ProcessPoolExecutor

from rattle_stage.prescan import close, prescan, strip
from scanner.scan import read_archive

RULES = 1               # raise it when the edits change, and every repair is tried again
MAX_BYTES = 16_384              # of one included file: written out, it is about five times as long
LITERAL = r'"((?:[^"\\\n]|\\["\\])*)"'
BYTES = re.compile(r"\b(?:(?:core|std)::)?include_bytes!\s*[({\[]\s*" + LITERAL + r"\s*,?\s*[)}\]]")
MANIFEST = re.compile(r'(\binclude_(?:str|bytes)!\s*\(\s*)concat!\s*\(\s*env!\s*\(\s*"CARGO_MANIFEST_DIR"\s*\)\s*,\s*' + LITERAL + r"\s*,?\s*\)")
MACRO = re.compile(r"\bmacro_rules!\s*\w+\s*[({\[]")
METHOD = r"(?:pub(?:\([^)]*\))?\s+)?(?:default\s+)?fn\s+{}\b"
OVERRIDES = (("clone_from", re.compile(r"\bimpl\b[^{};]*\bClone\s+for\b[^{;]*\{"), "clone"),
             ("fold", re.compile(r"\bimpl\b[^{};]*\bIterator\s+for\b[^{;]*\{"), "next"))


def _start(src, code, at, floor):
    """Back over the attributes and doc comments that belong to the method at `at`."""
    at = src.rfind("\n", floor, at) + 1 or at
    while at > floor:
        before = src.rfind("\n", floor, at - 1) + 1
        line = src[before:at].strip()
        if before <= floor or not (line.startswith("///") or re.fullmatch(r"#\[[^\n]*\]", line)):
            break
        at = before
    return at


def _body(code, start, end, name):
    m = re.compile(METHOD.format(name)).search(code, start, end)
    brace = code.find("{", m.end(), end) if m else -1
    return (m.start(), close(code, brace)) if brace >= 0 else None


def without_overrides(src):
    done = []
    for name, impl, user in OVERRIDES:
        code, cuts = strip(src), []
        macros = [(m.start(), close(code, m.end() - 1)) for m in MACRO.finditer(code)]      # a cut there can break the macro
        for m in impl.finditer(code):
            end = close(code, m.end() - 1)
            own, uses = _body(code, m.end(), end, name), _body(code, m.end(), end, user)
            if own and not any(a <= own[0] < b for a, b in macros) and not (uses and re.search(rf"\b{name}\b", code[slice(*uses)])):      # the provided one calls `user`
                cuts.append((_start(src, code, own[0], m.end()), own[1]))
        for a, b in reversed(cuts):
            src = src[:a].rstrip(" \t") + src[b:].lstrip(" \t").removeprefix("\n")
            done.append(name)
    return src, done


def with_files_inlined(path, src, files):
    done, folder = [], posixpath.dirname(path)

    def relative(m):
        done.append("include_str")
        return f'{m.group(1)}"{posixpath.relpath(m.group(2).lstrip("/"), folder)}"'

    def literal(m):
        blob = files.get(posixpath.normpath(posixpath.join(folder, m.group(1))))
        if blob is None or len(blob) > MAX_BYTES or not live[m.start()].strip():
            return m.group()
        done.append("include_bytes")
        return "(&[" + ", ".join([f"{blob[0]}u8", *map(str, blob[1:])]) + "])" if blob else "(&[0u8; 0])"

    src = MANIFEST.sub(relative, src)
    live = strip(src)                                    # blank where a comment is
    return BYTES.sub(literal, src), done


def repair(files):
    """({path: new text}, [rules used]) for the sources that change."""
    changed, used = {}, []
    for path in sorted(p for p in files if p.startswith("src/") and p.endswith(".rs")):
        try:
            old = files[path].decode("utf-8")
        except UnicodeDecodeError:
            continue
        new, a = without_overrides(old)
        new, b = with_files_inlined(path, new, files)
        if new != old:
            changed[path] = new
            used += a + b
    return changed, used


def pack(files, folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(files):
            info = tarfile.TarInfo(f"{folder}/{path}")
            info.size = len(files[path])
            tar.addfile(info, io.BytesIO(files[path]))
    return buf.getvalue()


def diff(files, changed):
    return "".join("".join(difflib.unified_diff(files[p].decode("utf-8").splitlines(True), changed[p].splitlines(True), f"a/{p}", f"b/{p}"))
                   for p in sorted(changed))


def copy(archive, crate, version):
    """(the repaired copy as an archive, what identifies it), or (None, {}) if there is nothing to edit."""
    files = read_archive(archive)[0]
    changed, used = repair(files)
    if not changed:
        return None, {}
    data = pack({**files, **{p: t.encode("utf-8") for p, t in changed.items()}}, f"{crate}-{version}")
    whole = hashlib.sha256("".join(f"{p}\n{hashlib.sha256(b).hexdigest()}\n" for p, b in sorted(read_archive(data)[0].items())).encode()).hexdigest()
    return data, {"repaired_sha256": whole, "patch_sha256": hashlib.sha256(diff(files, changed).encode("utf-8")).hexdigest(), "rules": sorted(set(used))}


def attempt(archive, crate, version):
    before, files = prescan(archive, crate, version), read_archive(archive)[0]
    changed, used = repair(files)
    out = {"crate": crate, "version": version, "original_sha256": hashlib.sha256(archive).hexdigest(),
           "rules": sorted(set(used)), "edits": len(used), "before": before["tier"], "before_reasons": before["reasons"]}
    if not changed:
        return {**out, "after": before["tier"], "after_reasons": before["reasons"], "diff": ""}
    after = prescan(pack({**files, **{p: t.encode("utf-8") for p, t in changed.items()}}, f"{crate}-{version}"), crate, version)
    patch = diff(files, changed)
    return {**out, "after": after["tier"], "after_reasons": after["reasons"], "diff": patch,
            "diff_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest()}


FIXABLE = ("a written clone_from", "its own Iterator::fold", "include_bytes!", "include_str! of a computed path")


def _one(row):
    from scanner.sources import CratesIO
    try:
        return {"full_name": row["full_name"], "downloads": row["downloads"],
                **attempt(CratesIO.download(None, row["crate"], row["version"]), row["crate"], row["version"])}
    except Exception as e:
        return {"full_name": row["full_name"], "crate": row["crate"], "error": f"{type(e).__name__}: {e}"[:200]}


def main(prescanned, out):
    rows = [json.loads(line) for line in open(prescanned, encoding="utf-8")]
    rows = [r for r in rows if r["tier"] == "blocked" and any(f in why for f in FIXABLE for why in r["reasons"])]
    with ProcessPoolExecutor(6) as pool, open(out, "w", encoding="utf-8", newline="\n") as f:
        for r in pool.map(_one, rows, chunksize=4):
            f.write(json.dumps(r) + "\n")
    print(len(rows), "tried")


if __name__ == "__main__":
    main(*sys.argv[1:3])
