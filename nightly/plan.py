# SPDX-License-Identifier: Apache-2.0
"""Asks the site what is waiting and writes tonight's lists.

    python3 -m nightly.plan FOLDER [most crates] [most packages of each language]

FOLDER gets crates.jsonl, for compiler/batch.py, with the SHA-256 that crates.io publishes for each one, and python.jsonl and
javascript.jsonl, for nightly/reach.py. The last line printed is how many machines the crates need, for the workflow.
"""
import collections
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from rattle_stage.evidence import published
from rattle_stage.linked import NotPortable
from rattle_stage.together import Planner

SITE = "https://rattlefive.com/api/nightly"
CRATE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+!_-]{0,99}")
PACKAGE = re.compile(r"(?:@[A-Za-z0-9~][A-Za-z0-9._~-]{0,100}/)?[A-Za-z0-9~_][A-Za-z0-9._~-]{0,212}")
EACH, MACHINES, SECONDS = 100, 16, 90          # crates for one machine, the most machines, and the limit for one crate


def ask():
    for wait in (5, 30, 90, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(SITE, headers={"User-Agent": "rattle5-nightly"}), timeout=60) as r:
                return json.loads(r.read(5_000_000))
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def checksum(crate, version):
    """The crate's hash, or None if crates.io's index doesn't have it."""
    for wait in (2, 8, None):
        try:
            return published(crate, version)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 451):
                return None
            if wait is None:
                raise
        except OSError:
            if wait is None:
                raise
        time.sleep(wait)


def pairs(rows, name):
    """The rows that are what they should be: the site's answer is only data here."""
    return [(n, v) for n, v in rows if isinstance(n, str) and isinstance(v, str) and name.fullmatch(n) and VERSION.fullmatch(v)]


HERE = pathlib.Path(__file__).resolve().parent.parent
TOGETHER = 300                                  # the limit in seconds for crates that are checked together


def passed(here=HERE):
    """The releases that Rattle has verified, from the results in this repository."""
    out = set()
    for file in [*here.glob("evidence/rattle-*.jsonl"), *here.glob("evidence/nightly/*.jsonl")]:
        for line in open(file, encoding="utf-8"):
            r = json.loads(line)
            if r.get("group") == "verified":
                out.add((r["crate"], r["version"]))
    return out


def sides(work, checksum=checksum, planner=None):
    """(rows for the machines, rows that couldn't be set up, by kind) for the crates that holders want checked with others or as a repaired copy."""
    rows, stopped = [], collections.defaultdict(list)
    for lane in ("repaired", "linked"):
        for c, v in pairs(work.get(lane) or [], CRATE)[:100]:
            row = {"crate": c, "version": v, "sha256": checksum(c, v), "limit": TOGETHER, "tag": "-" + lane}
            if not row["sha256"]:
                stopped[lane].append({"crate": c, "version": v, "group": "no answer", "error": "crates.io's index has no checksum for it"})
            elif lane == "repaired":
                rows.append({**row, "repaired": True})
            else:
                planner = planner or Planner(passed())
                try:
                    rows.append({**row, "with": planner.together(c, v)})
                except NotPortable as e:
                    stopped[lane].append({"crate": c, "version": v, "sha256": row["sha256"], "group": "needs more", "error": str(e)[:300]})
                except OSError as e:                     # the connection, not the crate: it comes up again
                    print(f"{c} {v}: {type(e).__name__}", file=sys.stderr)
    return rows, stopped


def machines(n):
    return min(MACHINES, -(-n // EACH))


def main(folder, crates=1600, packages=800):
    out = pathlib.Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    work = ask()
    wanted = pairs(work["rust"], CRATE)[:int(crates)]
    with ThreadPoolExecutor(8) as pool:
        sums = list(pool.map(lambda c: checksum(*c), wanted))
    rows = [{"crate": c, "version": v, "sha256": s, "limit": SECONDS} for (c, v), s in zip(wanted, sums) if s]
    more, stopped = sides(work)
    rows = more + rows
    (out / "stopped.json").write_text(json.dumps(stopped), encoding="utf-8")
    gone = [{"crate": c, "version": v} for (c, v), s in zip(wanted, sums) if not s]
    for name, some in (("crates", rows), ("gone", gone), *((lang, [{"name": n, "version": v} for n, v in pairs(work[lang], PACKAGE)[:int(packages)]]) for lang in ("python", "javascript"))):
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in some), encoding="utf-8", newline="\n")
        print(len(some), name, file=sys.stderr)
    print(json.dumps(list(range(machines(len(rows))))))


if __name__ == "__main__":
    main(*sys.argv[1:])
