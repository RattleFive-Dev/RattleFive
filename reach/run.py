"""Reads one package in a process of its own, so that a file made to crash or stall a reader can't take the site down with it.

    python -I reach/run.py python|javascript wheel|source < archive > answer.json
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from reach import archive, javascript, kinds, python                         # noqa: E402
from scanner.rules import PATTERNS                                           # noqa: E402

READERS = {"python": python, "javascript": javascript}
AT_INSTALL = {"exfil": "Its install code names an address that's often used to steal data", "shell_dl": "Its install code downloads something and runs it",
              "creds": "Its install code names files that hold passwords or wallets"}


def danger(found, path, text):
    """Known-bad patterns, looked for only in code that runs when the package is installed."""
    for rule, _, pattern, _, _ in PATTERNS:
        m = pattern.search(text) if rule in AT_INSTALL else None
        if m:
            found.flag(AT_INSTALL[rule], path, text.count("\n", 0, m.start()) + 1)


def read(lang, wheel, data):
    found, module = kinds.Found(), READERS[lang]
    try:
        size = module.package(found, archive.read(data, module.wanted), wheel, danger)
    except archive.Unreadable as e:
        return {"result": "unclear", "note": str(e), "reach": {}, "flags": [], "uses": [], "files": 0, "lines": 0}
    reach = {k: found.reach[k] for k in kinds.KINDS if k in found.reach}
    return {"result": kinds.result_of(reach, found.flags, found.packages), "note": "", "reach": reach, "flags": found.flags, "uses": sorted(found.packages)[:80], **size}


def main():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (640 << 20, 640 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (100, 100))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.nice(19)                                                          # everything else on the machine goes first
        with open("/proc/self/oom_score_adj", "w") as f:                     # and if memory runs out, this is what stops
            f.write("1000")
    except (ImportError, OSError):                                           # Windows has no such limits; the caller's time limit still holds
        pass
    sys.stdout.write(json.dumps(read(sys.argv[1], sys.argv[2] == "wheel", sys.stdin.buffer.read())))


if __name__ == "__main__":
    main()
