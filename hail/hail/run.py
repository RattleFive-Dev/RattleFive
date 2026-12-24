"""Puts jobs from package.py through both programs."""
import json
import os
import pathlib
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor

from . import checker

HERE = pathlib.Path(__file__).parent


def prove(jobs, workers=1):
    """{name: {"functions": n, "result": {file: [[why, line], ...]}}}"""
    out = {}
    with tempfile.TemporaryDirectory(prefix="hail") as t:
        running = []
        for i in range(workers):
            a, b = os.path.join(t, f"{i}.in"), os.path.join(t, f"{i}.out")
            pathlib.Path(a).write_text("".join(json.dumps(j) + "\n" for j in jobs[i::workers]), encoding="utf-8")
            running.append((b, subprocess.Popen(["node", "--expose-internals", str(HERE / "prove_all.cjs"), a, b])))
        for b, p in running:
            if p.wait():
                raise SystemExit("the prover stopped")
            for line in pathlib.Path(b).read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                out[r["name"]] = r
    return out


def _second(a):
    job, used, names = a
    return job["name"], checker.check({k: job["files"][k] for k in used}, job["start"], job["leads"], names)


def check(jobs, first, workers=1):
    """{name: {file: [why, ...]}}, for the files that the prover followed"""
    names = checker.global_names()
    todo = [(j, [f for f in first[j["name"]]["result"] if f in j["files"]], names) for j in jobs]
    if workers == 1:
        return dict(map(_second, todo))
    with ProcessPoolExecutor(workers) as ex:
        return dict(ex.map(_second, todo, chunksize=4))


def stops(job, one, two):
    """Everything that stands in the way of one package, in words. Empty means proved."""
    out = [f"runs a script when it's installed ({k})" for k in job["installs"]]
    out += [f"{f}{f', line {line}' if line else ''}: {why}" for f, v in one["result"].items() for why, line in v]
    return out, [f"{f}: {why}" for f, v in two.items() for why in v]
