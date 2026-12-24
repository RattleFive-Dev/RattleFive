"""Checks one package:

    python -m quixote base58              the newest release on PyPI, and what it needs
    python -m quixote base58==2.1.1       one release
    python -m quixote one.whl other.whl   wheels on this computer: the first is checked, and the others are what it needs

Add --json for an answer that programs can read. It ends with 0 when the package is proved, 1 when it isn't, and 2 when it couldn't be read.
"""
import json
import pathlib
import sys

from . import archive, checker, prover, pypi, world


def answer(wheels):
    """The first wheel's answer. Proved needs both programs to agree and nothing about the wheel itself to stand in the way."""
    first, modules = wheels[0], world.join(wheels)
    names = first.importable(modules)
    one = prover.prove(modules, names)
    two = checker.check(modules, list(one))
    stops = {"prover": [f"{n}{f', line {line}' if line else ''}: {why}" for n, v in one.items() for why, line in v], "checker": [f"{n}{f', line {line}' if line else ''}: {why}" for n, v in two.items() for why, line in v]}
    return {"name": first.name, "version": first.version, "proved": bool(names) and not (first.stops or stops["prover"] or stops["checker"]), "modules": sorted(one), "wheel": first.stops or ([] if names else ["has no Python modules"]), **stops}


def main(args):
    as_json, args = "--json" in args, [a for a in args if a != "--json"]
    if not args or args[0].startswith("-"):
        print(__doc__.strip())
        return 2
    missing = []
    try:
        if args[0].endswith(".whl"):
            found = [pathlib.Path(a).read_bytes() for a in args]
        else:
            name, _, version = args[0].partition("==")
            some, missing = pypi.with_needs(name, version or None)
            found = [data for data, _ in some]
        wheels = [world.Wheel(d) for d in found]
    except (pypi.NotFound, archive.Unreadable, OSError) as e:
        print(f"{args[0]}: couldn't be read: {e}", file=sys.stderr)
        return 2
    r = answer(wheels)
    r["read"] = [f"{w.name} {w.version}" for w in wheels]
    if as_json:
        print(json.dumps({**r, "not_read": missing}, indent=1))
        return not r["proved"]
    print(f"{r['name']} {r['version']}: {'proved' if r['proved'] else 'not proved'}")
    if r["proved"]:
        print("Importing it, and calling anything in it, can't use the network, files, other programs or environment variables,\nunless the code calling it hands it something that can. Two separate programs agree.")
        print(f"Modules: {len(r['modules'])}. Read: {', '.join(r['read'])}.")
    else:
        for who in ("wheel", "prover", "checker"):
            if r[who]:
                print(f"{'The wheel' if who == 'wheel' else 'The ' + who + ' stopped at'}:")
                print(*("  " + s for s in r[who][:8]), sep="\n")
                if len(r[who]) > 8:
                    print(f"  and {len(r[who]) - 8} more")
        if missing:
            print("Not read:", ", ".join(missing))
        print("This doesn't mean that anything is wrong with it. Most packages have good reasons to reach outside.")
    return not r["proved"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
