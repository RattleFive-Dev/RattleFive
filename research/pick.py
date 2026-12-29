# SPDX-License-Identifier: Apache-2.0
"""Picks published proofs at random and lines them up to be tried again. The same seed picks the same ones.

    python -m research.pick --db PATH --most 20 --seed TEXT
"""
import argparse
import json
import random

from research.jobs import HERE, Jobs, Refused


def pick(jobs, most, seed, root=HERE):
    added = []
    for tool in ("quixote", "hail"):
        rows = sorted({(r["name"], r["version"]) for f in (root / tool / "results").glob("*.jsonl") for r in map(json.loads, f.read_text("utf-8").splitlines()) if r.get("proved") is True})
        for name, version in random.Random(f"{seed} {tool}").sample(rows, min(most, len(rows))):
            try:
                added.append(jobs.add("socrates", {"tool": tool, "name": name, "version": version}))
            except Refused:                      # a name that the jobs don't take
                pass
    return added


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--db", required=True)
    a.add_argument("--most", type=int, default=20)
    a.add_argument("--seed", required=True)
    o = a.parse_args()
    print(len(pick(Jobs(o.db), max(1, min(o.most, 200)), o.seed)), "lined up")
