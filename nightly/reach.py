# SPDX-License-Identifier: Apache-2.0
"""Has Quixote or Hail try each package in a list. No package's code is run.

    python3 -m nightly.reach python LIST.jsonl OUT.jsonl [minutes]
    python3 -m nightly.reach javascript LIST.jsonl OUT.jsonl [minutes]

Each package is downloaded with the newest releases of what it needs and tried in a process of its own, with a time limit. Packages that
couldn't be downloaded because of the connection are left out, so they come up again on another night, and so are the ones there was no time for.
"""
import hashlib
import json
import os
import pathlib
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent.parent
SECONDS, WORKERS = 150, 4
MODULES, CHARACTERS = 40, 600_000                    # the same limits as in the first run of Quixote


def no(name, version, why, **more):
    return {"name": name, "version": version, "proved": False, "prover": False, "checker": False, **more, "stops": [why[:300]]}


def python(name, version):
    from quixote import archive, checker, many, prover, pypi, world
    try:
        found, _ = pypi.with_needs(name, version)
        wheels = [world.Wheel(d) for d, _ in found[:1]]
        for d, _ in found[1:]:
            try:
                wheels.append(world.Wheel(d))
            except archive.Unreadable:               # the prover refuses whatever imports it
                pass
    except (pypi.NotFound, archive.Unreadable) as e:
        return no(name, version, str(e), tried=False)
    w, modules = wheels[0], world.join(wheels)
    names = w.importable(modules)
    every = many.closure(names, modules, MODULES) if len(names) <= MODULES else ()
    if not names:
        return no(name, version, "has no Python modules", tried=False)
    if len(names) > MODULES or len(every) > MODULES or sum(len(modules[n][0] or "") for n in every) > CHARACTERS:
        return no(name, version, "it's larger than we try for now", tried=False)
    one = prover.prove(modules, names)
    two = checker.check(modules, list(one))
    say = lambda some: [f"{n}, line {line}: {why}" for n, v in some.items() for why, line in v]
    a, b = say(one), say(two)
    return {"name": name, "version": w.version, "sha256": found[0][1], "proved": not (w.stops or a or b), "prover": not a, "checker": not b, "modules": len(one), "lines": sum(len((modules[n][0] or "").splitlines()) for n in names),
            "functions": sum((modules[n][0] or "").count("def ") for n in names), "uses": sorted({n.split(".")[0] for n in one} - {n.split(".")[0] for n in names}), "stops": (w.stops + (a or b))[:5]}


def javascript(name, version):
    from hail import archive, npm, run
    from hail.package import Package, World
    try:
        found, _ = npm.with_needs(name, version)
        first, world = Package(found[0]), World(found)
        job = world.job(first.name)
    except (npm.NotFound, archive.Unreadable, ValueError, KeyError, TypeError) as e:
        return no(name, version, str(e) or "its files couldn't be read", tried=False)
    if not job or not job["start"]:
        return no(name, version, "it's too large, or has parts that aren't JavaScript" if not job else "it has no JavaScript that other code can load", tried=False)
    one = run.prove([job])[job["name"]]
    a = run.stops(job, one, {})[0]
    b = [] if a else run.stops(job, one, run.check([job], {job["name"]: one})[job["name"]])[1]
    return {"name": name, "version": first.version, "sha256": hashlib.sha256(found[0]).hexdigest(), "proved": not a and not b, "prover": not a, "checker": None if a else not b, "files": len(one["result"]),
            "lines": sum(job["files"][f]["source"].count("\n") + 1 for f in one["result"] if f in job["files"]), "functions": one["functions"], "stops": (a or b)[:5]}


ONE = {"python": python, "javascript": javascript}


def alone(lang, row, until):
    """One package in a process of its own. None means that it should come up again on another night."""
    if time.time() > until:
        return None
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")}
    p = subprocess.Popen([sys.executable, "-m", "nightly.reach", "one", lang, row["name"], row["version"]], cwd=HERE, env={**keep, "PYTHONIOENCODING": "utf-8"},
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=os.name == "posix")
    try:
        said, wrong = p.communicate(timeout=SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL) if os.name == "posix" else p.kill()
        p.communicate()
        return no(row["name"], row["version"], f"it took longer than {SECONDS} seconds", tried=False)
    if p.returncode == 0:
        r = json.loads(said.decode("utf-8").splitlines()[-1])
        if r["version"] == row["version"]:
            return {**r, "name": row["name"]}
        return no(row["name"], row["version"], f"its files say that they are version {r['version']}", tried=False)
    if p.returncode == 3:                            # the connection
        return None
    print(row["name"], row["version"], wrong.decode("utf-8", "replace")[-300:], file=sys.stderr, flush=True)
    return no(row["name"], row["version"], "the check itself failed", tried=False)


def main(lang, listing, out, minutes=60):
    rows = [json.loads(x) for x in open(listing, encoding="utf-8")]
    start, until = time.time(), time.time() + float(minutes) * 60
    with ThreadPoolExecutor(WORKERS) as pool:
        got = [r for r in pool.map(lambda r: alone(lang, r, until), rows) if r]
    got.sort(key=lambda r: r["name"].lower())
    pathlib.Path(out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in got), encoding="utf-8", newline="\n")
    print(f"{lang}: {len(rows)} listed, {len(got)} answered, {sum(r.get('tried', True) for r in got)} tried, {sum(r['proved'] for r in got)} proved, {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "one":
        sys.path[:0] = [str(HERE / "quixote"), str(HERE / "hail")]
        try:
            print(json.dumps(ONE[sys.argv[2]](*sys.argv[3:5])))
        except OSError as e:
            print(e, file=sys.stderr)
            sys.exit(3)
    else:
        main(*sys.argv[1:])
