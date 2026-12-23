# SPDX-License-Identifier: Apache-2.0
"""Sorts a batch's results into the groups that the README counts, so a weak pass is never counted as verified.

    python3 compiler/sort_results.py LIST.jsonl RESULTS_FOLDER OUT.jsonl

RESULTS_FOLDER holds one folder per machine, each with results.jsonl and logs. Every crate is downloaded again, checked
against its hash, and read as text. The groups:

    verified         passed with all its default features, and has functions of its own
    turned down      refused, and nothing says that our build file was the cause
    partial          passed with some default features left out, because they need another crate
    no functions     passed, but has nothing of its own to prove, or is switched off on 64-bit Linux, where this runs
    bundled program  passed, but points to files that ship beside the code, which nothing checked
    needs more       refused, or not set up, for lack of another crate, a setting or an optional feature
    no answer        stopped, or the build broke
"""
import collections, hashlib, json, pathlib, re, sys, time, tomllib
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from rattle_stage import prescan  # noqa: E402
from scanner.scan import read_archive  # noqa: E402
from scanner.sources import CratesIO  # noqa: E402

SETUP = re.compile(r"the build gives no variable of this name|compile_error!|lacks `const_eval = True`")
FN = re.compile(r"\bfn\s+\w+[^;{]*\{")
PLACE = re.compile(r"^error: (.*)\n\s*--> job/(\S+?):(\d+):\d+", re.M)


def left_out(manifest, used):
    """The default features, and what they turn on, that the build didn't have."""
    table, seen, todo = manifest.get("features", {}), set(), []
    todo += table.get("default", [])
    while todo:
        f = todo.pop()
        if f not in seen and "?/" not in f:
            seen.add(f)
            todo += table.get(f, [])
    return sorted(f for f in seen if f not in used)


def test_lines(source):
    """The line ranges under #[cfg(test)] or #[test], found by matching braces."""
    lines, out = source.splitlines(), []
    for i, line in enumerate(lines):
        if re.match(r"\s*#\[(cfg\(test\)|cfg\(all\(test|test\])", line):
            depth, opened = 0, False
            for j in range(i + 1, len(lines)):
                depth += lines[j].count("{") - lines[j].count("}")
                opened |= "{" in lines[j]
                if (opened and depth <= 0) or (not opened and lines[j].rstrip().endswith(";")):
                    break
            else:
                j = len(lines) - 1
            out.append((i + 1, j + 1))
    return out


def functions(sources):
    """Functions with a body, outside comments and test modules."""
    n = 0
    for text in sources.values():
        text = re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", text), flags=re.S)
        n += len(FN.findall(re.split(r"#\[cfg\(test\)\]\s*(?:pub\s+)?mod\b", text)[0]))
    return n


def points_to_files(source):
    """Whether real code, not a comment, an attribute or a macro's template, builds a path to files beside the crate."""
    source = re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", source), flags=re.S)
    kept, depth, inside = [], 0, False
    for line in source.splitlines():
        if not inside and re.match(r"\s*(?:pub(?:\([^)]*\))?\s+)?macro_rules!", line):
            inside, depth, opened = True, 0, False
        if inside:
            depth += sum(line.count(c) for c in "{([") - sum(line.count(c) for c in "})]")
            opened |= any(c in line for c in "{[")
            inside = not (opened and depth <= 0)
        elif not line.lstrip().startswith("#"):
            kept.append(line)
    return bool(re.search(r'\benv!\s*\(\s*"CARGO_MANIFEST_DIR"', "\n".join(kept)))


def switched_off(root):
    """Whether the whole crate is only for some other system."""
    gate = re.search(r"^\s*#!\[cfg\((.*)\)\]\s*$", root, re.M)
    return bool(gate) and "not(" not in gate[1] and "any(" not in gate[1] and bool(
        re.search(r'\bwindows\b|target_os = "(?!linux")|target_arch = "(?!x86_64")|target_family = "(?!unix")', gate[1]))


def group(result, log, files, tier):
    """(group, notes) for one result. `tier` is the precheck's estimate for the library without its tests."""
    manifest = tomllib.loads(files["Cargo.toml"].decode("utf-8"))
    sources = {p: b.decode("utf-8", "replace") for p, b in files.items() if p.startswith("src/") and p.endswith(".rs")}
    missing, status = left_out(manifest, result["features"]), result["status"]
    notes = {"left_out": missing}
    if status == "not_portable":
        return "needs more", notes
    if status == "error":
        return "no answer", notes
    if status == "verified":
        name = re.search(r"Target //job:(\S+) up-to-date", log)
        said = re.sub(rf"(?:job:|bazel-bin/job/){re.escape(name[1])}\b", "", log) if name else log  # a crate's name can hold these words
        if not name or f"bazel-bin/job/{name[1]}.tests.theorem" not in log or re.search(r"\baxiom|unproved|error:", said):
            return "no answer", notes  # a pass has to name its theorem and nothing it takes on trust
        root = (manifest.get("lib") or {}).get("path", "src/lib.rs")
        if tier == "empty" or not functions(sources) or switched_off(sources.get(root, "")):
            return "no functions", notes
        if any(map(points_to_files, sources.values())):
            return "bundled program", notes
        return ("partial" if missing else "verified"), notes
    if missing or any(SETUP.search(e) for e in result["errors"]):
        return "needs more", notes
    places = [(e, p, int(n)) for e, p, n in PLACE.findall(log)]
    in_tests = [any(a <= n <= b for a, b in test_lines(sources.get(p, ""))) for _, p, n in places]
    notes["only_tests_refused"] = bool(places) and all(in_tests)
    if notes["only_tests_refused"] and all(e.startswith("nothing named") for e, _, _ in places):
        gated = " ".join(re.findall(r'#\[cfg\([^\n]*feature[^\n]*\)\]\s*(?:pub(?:\([^)]*\))?\s+)?(?:mod|fn|use|struct)\s+[^\n;{]*', "\n".join(sources.values())))
        names = {n for e, _, _ in places for n in re.findall(r"`(\w+)`", e)}
        if names & set(re.findall(r"\w+", gated)):
            return "needs more", notes  # its tests need an optional feature
    return "turned down", notes


def download(crate, version):
    """The crate's archive. One dropped connection shouldn't lose a sort of thousands."""
    for wait in (2, 8, 20, None):
        try:
            return CratesIO.download(None, crate, version)
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def main(listing, folder, out):
    known = {(r["crate"], r["version"]): r["sha256"] for r in map(json.loads, open(listing, encoding="utf-8"))}
    results = []
    for part in sorted(pathlib.Path(folder).iterdir()):
        if (part / "results.jsonl").is_file():
            if "Build completed successfully" not in (part / "logs/_setup.log").read_text(encoding="utf-8"):
                sys.exit(f"{part.name}: Rattle's own example didn't build, so nothing there counts")
            results += [(json.loads(line), part) for line in open(part / "results.jsonl", encoding="utf-8")]

    def one(item):
        r, part = item
        data = download(r["crate"], r["version"])
        if not known[(r["crate"], r["version"])] == r["sha256"] == hashlib.sha256(data).hexdigest():
            raise ValueError(f"{r['crate']}: hashes differ")
        log = part / f"logs/{r['crate']}-{r['version']}.log"
        text = log.read_text(encoding="utf-8") if log.is_file() else ""
        g, notes = group(r, text, read_archive(data)[0], prescan.prescan(data, r["crate"], r["version"])["library"])
        return {"crate": r["crate"], "version": r["version"], "sha256": r["sha256"], "group": g,
                "compiler": "passed" if r["status"] == "verified" else r["status"], "error": (r["errors"] or [""])[0][:300],
                "features": r["features"], **notes, "seconds": r["seconds"]}

    with ThreadPoolExecutor(8) as pool:
        rows = {(x["crate"], x["version"]): x for x in pool.map(one, results)}
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(rows[k], ensure_ascii=False) + "\n" for k in known if k in rows)
    print(len(rows), "of", len(known), dict(collections.Counter(x["group"] for x in rows.values())))


if __name__ == "__main__":
    main(*sys.argv[1:])
