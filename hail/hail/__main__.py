"""Checks one package:

    python -m hail ms                 the newest release on npm, and what it needs
    python -m hail ms@2.1.3           one release
    python -m hail one.tgz other.tgz  archives on this computer: the first is checked, and the others are what it needs

Add --json for an answer that programs can read. It ends with 0 when the package is proved, 1 when it isn't, and 2 when it couldn't be read.
"""
import json
import pathlib
import sys

from . import archive, checker, npm, run
from .package import Package, World


def main(args):
    as_json, args = "--json" in args, [a for a in args if a != "--json"]
    if not args or args[0].startswith("-"):
        print(__doc__.strip())
        return 2
    checker.node()
    missing = []
    try:
        if args[0].endswith(".tgz"):
            found = [pathlib.Path(a).read_bytes() for a in args]
        else:
            at = args[0].rfind("@")
            name, version = (args[0][:at], args[0][at + 1:]) if at > 0 else (args[0], None)
            found, missing = npm.with_needs(name, version)
        first = Package(found[0])
        w = World(found)
        job = w.job(first.name)
        if not job or not job["start"]:
            raise npm.NotFound("it's too large, or has parts that aren't JavaScript" if not job else "it has no JavaScript that other code can load")
    except (npm.NotFound, archive.Unreadable, OSError, ValueError, KeyError, TypeError) as e:
        print(f"{args[0]}: couldn't be read: {e}", file=sys.stderr)
        return 2
    one = run.prove([job])[job["name"]]
    a, b = run.stops(job, one, run.check([job], {job["name"]: one})[job["name"]])
    proved, read = not a and not b, [f"{p.name} {p.version}" for p in w.packages.values()]
    if as_json:
        print(json.dumps({"name": first.name, "version": first.version, "proved": proved, "files": sorted(one["result"]), "prover": a, "checker": b, "read": read, "not_read": missing}, indent=1))
        return not proved
    print(f"{first.name} {first.version}: {'proved' if proved else 'not proved'}")
    if proved:
        print("Loading it in Node, and calling anything in it, can't use the network, files, other programs or environment variables\n(apart from NODE_ENV), unless the code calling it hands it something that can. Two separate programs agree.")
        print(f"Files: {len(one['result'])}. Read: {', '.join(read)}.")
    else:
        for who, some in (("prover", a), ("checker", b)):
            if some:
                print(f"The {who} stopped at:")
                print(*("  " + s for s in some[:8]), sep="\n")
                if len(some) > 8:
                    print(f"  and {len(some) - 8} more")
        if missing:
            print("Not read:", ", ".join(missing))
        print("This doesn't mean that anything is wrong with it. Most packages have good reasons to reach outside.")
    return not proved


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
