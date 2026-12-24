"""Proves every package in a folder of npm archives as far as it can, and writes down what stands in the way of the others. Nothing is run.

    python -m hail.many FOLDER OUT.jsonl
"""
import json
import pathlib
import sys
import time

from . import checker, run
from .package import World


def main(folder, out):
    t, version = time.time(), checker.node()
    w = World(f.read_bytes() for f in sorted(folder.glob("*.tgz")))
    names = list(dict.fromkeys(w.order))
    jobs = {n: w.job(n) for n in names}
    large = sum(j is None for j in jobs.values())
    jobs = sorted((j for j in jobs.values() if j and j["start"]), key=lambda j: sum(len(f["source"]) for f in j["files"].values()))
    print(f"{len(names)} packages, {len(jobs)} to try, {large} too large, {len(names) - large - len(jobs)} without code, {time.time() - t:.0f}s, Node {version}", flush=True)
    first = run.prove(jobs, 4)
    second = run.check([j for j in jobs if not run.stops(j, first[j["name"]], {})[0]], first, 3)
    rows = []
    for j in jobs:
        n, one = j["name"], first[j["name"]]
        a, b = run.stops(j, one, second.get(n, {}))
        rows.append({"name": n, "version": j["version"], "sha256": w.packages[n].sha256, "proved": not a and not b, "prover": not a, "checker": not b if n in second else None, "files": len(one["result"]),
                     "lines": sum(j["files"][f]["source"].count("\n") + 1 for f in one["result"] if f in j["files"]), "functions": one["functions"], "stops": (a or b)[:5]})
    rows.sort(key=lambda r: r["name"].lower())
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    good = [r for r in rows if r["proved"]]
    print(f"{len(rows)} tried, {len(good)} proved, {sum(r['functions'] > 0 for r in good)} of them with functions, {time.time() - t:.0f}s")
    print("passed by the prover and refused by the checker:", sum(r["prover"] and not r["checker"] for r in rows))


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
