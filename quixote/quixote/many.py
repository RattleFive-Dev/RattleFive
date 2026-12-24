"""Proves every package in a folder of wheels as far as it can, and writes down what stands in the way of the others. Nothing is run.

    python -m quixote.many FOLDER OUT.jsonl [most modules a package may have]

Where two packages need the same one, they get the same release of it: the one in the folder. Files come first in the order of their names.
"""
import collections
import concurrent.futures as cf
import hashlib
import json
import pathlib
import re
import sys
import time

from . import archive, checker, prover, world as worlds

IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+(\([^)]*\)|[^\n#;]*)|import[ \t]+([^\n#;]*))", re.M)


def brings(name, world, known={}):
    """Roughly which modules a module brings in. Only used to choose what to try: the prover works it out properly."""
    if name not in known:
        text, package = world[name]; out = set()
        for dots, mod, names, plain in IMPORT.findall(text or ""):
            if plain:
                full = [w.split()[0] for w in plain.split(",") if w.split()]
            else:
                base = name.split("."); base = base[:len(base) - len(dots) + (1 if package else 0)] if dots else []
                top = ".".join([*base, *([mod] if mod else [])]); full = [top] + [f"{top}.{w.split()[0]}" for w in names.strip("()").split(",") if w.split()]
            for f in full:
                parts = f.split("."); out |= {".".join(parts[:i]) for i in range(1, len(parts) + 1)} & world.keys()
        known[name] = out
    return known[name]


def closure(names, world, most):
    seen, todo = set(), list(names)
    while todo and len(seen) <= most:
        n = todo.pop()
        if n not in seen: seen.add(n); todo += brings(n, world)
    return seen


def one(job):
    """One package with every module of everything it may bring in. Both programs, start to finish."""
    name, names, world = job
    t = time.time(); r = prover.prove(world, names); needs = dict(prover.NEEDS); c = checker.check(world, list(r))
    return name, names, r, c, needs, {n: len((world[n][0] or "").splitlines()) for n in r}, round(time.time() - t, 1)


def main(folder, out, most=40):
    t0, wheels = time.time(), []
    for f in sorted(folder.glob("*.whl")):
        data = f.read_bytes()
        try:
            w = worlds.Wheel(data)
        except archive.Unreadable:
            continue
        w.sha256 = hashlib.sha256(data).hexdigest()
        wheels.append(w)
    world, jobs, large, by = worlds.join(wheels), [], 0, {}
    tops = collections.defaultdict(dict)
    for n, m in world.items():
        tops[n.split(".")[0]][n] = m
    for i, w in enumerate(wheels):
        names = w.importable(world)
        every = closure(names, world, most) if len(names) <= most else ()
        size = sum(len(world[n][0] or "") for n in every)
        if len(names) > most or len(every) > most or size > 600_000:
            large += 1
        elif names:
            jobs.append((size, i, names, {k: v for t in {n.split(".")[0] for n in every} for k, v in tops[t].items()}))
    jobs.sort(key=lambda j: j[0])
    print(f"{len(wheels)} packages, {len(jobs)} to try, {large} too large for now, {time.time() - t0:.0f}s", flush=True)
    with cf.ProcessPoolExecutor(4) as ex:
        waiting, todo = set(), iter(jobs)
        while True:
            while len(waiting) < 8 and (j := next(todo, None)):          # a few at a time, since each one carries its sources along
                waiting.add(ex.submit(one, j[1:]))
            if not waiting:
                break
            done, waiting = cf.wait(waiting, return_when=cf.FIRST_COMPLETED)
            for f in done:
                i, names, r, c, needs, lines, _ = f.result()
                w, stops, second = wheels[i], {n: v for n, v in r.items() if v}, {n: v for n, v in c.items() if v}
                by[i] = {"name": w.name, "version": w.version, "sha256": w.sha256, "proved": not (stops or second or w.stops), "prover": not stops, "checker": not second, "modules": len(r), "lines": sum(lines[n] for n in names),
                         "functions": sum((world[n][0] or "").count("def ") for n in names), "uses": sorted({n.split(".")[0] for n in r} - {n.split(".")[0] for n in names}),
                         "stops": (w.stops + [f"{n}, line {line}: {why}" for some in (stops, second if not stops else {}) for n, v in some.items() for why, line in v])[:5]}
    rows = sorted(by.values(), key=lambda r: r["name"].lower())
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    good = [r for r in rows if r["proved"]]
    print(f"{len(rows)} tried, {len(good)} proved, {sum(r['functions'] > 0 for r in good)} of them with functions, {time.time() - t0:.0f}s")
    print("the two programs disagree on", sum(r["prover"] != r["checker"] for r in rows))


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), *(int(a) for a in sys.argv[3:4]))
