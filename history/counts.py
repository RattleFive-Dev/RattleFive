# SPDX-License-Identifier: Apache-2.0
"""One place that counts what has been checked, so that the site, the README and anything we write say the same.

    python -m history.counts                counts the result files in this repo and prints them
    python -m history.counts --write        writes evidence/counts.json and the block in the README. The nightly run does this

It counts what the files say, with these words:

    attempts    times that a version went through a check, reruns too
    versions    different versions, however often each was tried
    packages    different names, however many versions of each

A number about today's newest versions can only come from the site, which knows what is newest. /api/counts has both.
"""
import collections
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
START, END = "<!-- counts: written by history/counts.py -->", "<!-- /counts -->"
# The first four crates were run by hand on 22 December 2026, before results were kept in files: Actions run 51084152849
BY_HAND = [("adler2", "2.0.1", "verified"), ("equivalent", "1.0.3", "verified"), ("rand_core", "0.10.1", "turned down"), ("itoa", "1.0.19", "turned down")]
KINDS = {"rattle": ("rust", ["evidence/rattle-*.jsonl", "evidence/nightly/*.jsonl"]), "linked": ("rust", ["evidence/linked/*.jsonl"]), "repaired": ("rust", ["evidence/repaired/*.jsonl"]),
         "quixote": ("python", ["quixote/results/*.jsonl"]), "hail": ("javascript", ["hail/results/*.jsonl"])}
WORDS = {"rattle": "Rust crates, each checked by itself", "linked": "Rust crates, checked together with the ones they need", "repaired": "Our edited copies of Rust crates", "quixote": "Python packages, by Quixote", "hail": "JavaScript packages, by Hail"}


def rows(kind, root=HERE):
    """(name, version, whether it passed, day) for every attempt. A package that Quixote or Hail couldn't start on isn't one."""
    if kind == "rattle":
        for name, version, group in BY_HAND:
            yield name, version, group == "verified", "2026-12-22"
    for pattern in KINDS[kind][1]:
        for file in sorted(root.glob(pattern)):
            day = re.search(r"\d{4}-\d\d-\d\d", file.name)
            for line in file.read_text("utf-8").splitlines() if day else ():
                r = json.loads(line)
                if r.get("tried") is False or r.get("group") == "no answer":
                    continue
                good = r["proved"] is True and r["prover"] is True and r["checker"] is True if "proved" in r else r["group"] == "verified"
                yield r.get("crate") or r["name"], r["version"], good, day[0]


def count(root=HERE):
    out = {}
    for kind in KINDS:
        every = list(rows(kind, root))
        good = [r for r in every if r[2]]
        out[kind] = {"language": KINDS[kind][0], "what": WORDS[kind], "until": max((r[3] for r in every), default=None), "attempts": len(every), "versions": len({r[:2] for r in every}), "packages": len({r[0] for r in every}),
                     "versions_passed": len({r[:2] for r in good}), "packages_passed": len({r[0] for r in good})}
    return out


def valid(data):
    """The counts from a counts.json, or None if it isn't one. The site reads it from the repo, so nothing but known words and numbers gets through."""
    try:
        got = {k: v for k, v in json.loads(data)["counts"].items() if k in KINDS}
        for v in got.values():
            if v["language"] not in ("rust", "python", "javascript") or v["what"] not in WORDS.values() or v["until"] is not None and not re.fullmatch(r"\d{4}-\d\d-\d\d", v["until"]):
                return None
            if any(type(v[k]) is not int or v[k] < 0 for k in ("attempts", "versions", "packages", "versions_passed", "packages_passed")):
                return None
        return got if len(got) == len(KINDS) else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def by_day(root=HERE):
    """What had passed by the end of each day, for Rust crates checked by themselves."""
    seen, out = set(), {}
    days = collections.defaultdict(set)
    for name, version, good, day in rows("rattle", root):
        if good:
            days[day].add((name, version))
    for day in sorted(days):
        seen |= days[day]
        out[day] = {"versions_passed": len(seen), "packages_passed": len({n for n, _ in seen})}
    return out


def block(counts):
    lines = [START, "", "| | Until | Versions tried | Versions passed | Packages passed |", "|---|---|---|---|---|"]
    lines += [f"| {c['what']} | {c['until']} | {c['versions']:,} | {c['versions_passed']:,} | {c['packages_passed']:,} |" for c in counts.values() if c["attempts"]]
    return "\n".join([*lines, "", END])


def write(root=HERE):
    counts = count(root)
    (root / "evidence/counts.json").write_text(json.dumps({"counts": counts, "rust_by_day": by_day(root)}, indent=1) + "\n", encoding="utf-8", newline="\n")
    readme = root / "README.md"
    if readme.is_file():
        text = readme.read_text("utf-8")
        if text.count(START) == 1 and text.count(END) == 1:
            i, j = text.index(START), text.index(END) + len(END)
            readme.write_text(text[:i] + block(counts) + text[j:], encoding="utf-8", newline="\n")
    return counts


if __name__ == "__main__":
    print(json.dumps(write() if "--write" in sys.argv else count(), indent=1))
