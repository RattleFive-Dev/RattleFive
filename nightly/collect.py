# SPDX-License-Identifier: Apache-2.0
"""Puts a night's results where the repo keeps them.

    python3 -m nightly.collect sort PLAN PARTS OUT       crates, from the machines' results in PARTS
    python3 -m nightly.collect place OUT DAY             moves what is in OUT into the repo and adds it to the index

`sort` reads the crates' sources, so it runs without any right to change the repo. `place` only handles our own result files.
"""
import hashlib
import json
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
INDEX = "evidence/nightly/index.txt"
FOLDERS = {"rust": "evidence/nightly", "linked": "evidence/linked", "repaired": "evidence/repaired", "python": "quixote/results", "javascript": "hail/results"}
KEYS = {"rust": ("crate", "version", "group"), "linked": ("crate", "version", "group"), "repaired": ("crate", "version", "group"), "python": ("name", "version", "proved"), "javascript": ("name", "version", "proved")}


def sort(plan, parts, out):
    from compiler import sort_results
    plan, parts, out = pathlib.Path(plan), pathlib.Path(parts), pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    raw = {}
    for part in sorted(parts.iterdir()) if parts.is_dir() else []:
        setup = part / "logs/_setup.log"
        if not setup.is_file() or not (part / "results.jsonl").is_file() or "Build completed successfully" not in setup.read_text(encoding="utf-8"):
            print(f"{part.name}: Rattle's own example didn't build, so nothing there counts")
            shutil.rmtree(part)
            continue
        rows = [json.loads(x) for x in open(part / "results.jsonl", encoding="utf-8")]
        rows = [r for r in rows if not (r["status"] == "error" and (r["errors"] or [""])[0].startswith("download failed"))]      # these come up again
        (part / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        raw |= {(r["crate"], r["version"], r.get("tag", "")): r for r in rows}
    done = []
    if raw:
        sort_results.main(plan / "crates.jsonl", parts, out / "sorted.jsonl")
        done = [json.loads(x) for x in open(out / "sorted.jsonl", encoding="utf-8")]
        (out / "sorted.jsonl").unlink()
        for r in done:
            if goals := raw[r["crate"], r["version"], r.get("tag", "")].get("goals"):
                r["goals"] = [g[:300] for g in goals[:20]]
    done += [{**json.loads(x), "group": "no answer", "error": "crates.io's index has no checksum for it"} for x in open(plan / "gone.jsonl", encoding="utf-8")]
    stopped = json.loads((plan / "stopped.json").read_text("utf-8")) if (plan / "stopped.json").is_file() else {}
    for name, tag in (("rust", ""), ("linked", "-linked"), ("repaired", "-repaired")):
        some = [{k: v for k, v in r.items() if k != "tag"} for r in done if r.get("tag", "") == tag] + stopped.get(name, [])
        if some:
            (out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in some), encoding="utf-8", newline="\n")


def place(out, day, here=HERE):
    """Returns the paths that it added."""
    index, added = here / INDEX, []
    index.parent.mkdir(parents=True, exist_ok=True)
    for lang, folder in FOLDERS.items():
        file = pathlib.Path(out) / f"{lang}.jsonl"
        data = file.read_bytes() if file.is_file() else b""
        if not data.strip():
            continue
        for line in data.decode("utf-8").splitlines():
            row = json.loads(line)
            if not all(k in row for k in KEYS[lang]):
                sys.exit(f"{lang}: a row lacks something: {line[:200]}")
        n = 1
        while (to := here / folder / (f"{day}.jsonl" if n == 1 else f"{day}-{n}.jsonl")).exists():
            n += 1
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(data)
        path = to.relative_to(here).as_posix()
        with open(index, "a", encoding="ascii", newline="\n") as f:
            f.write(f"{path} {hashlib.sha256(data).hexdigest()}\n")
        added.append(path)
    if added:
        from history.counts import write
        write(here)
    print("\n".join(added) or "nothing new")
    return added


if __name__ == "__main__":
    {"sort": sort, "place": place}[sys.argv[1]](*sys.argv[2:])
