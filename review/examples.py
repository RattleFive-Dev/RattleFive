# SPDX-License-Identifier: Apache-2.0
"""Five small packages for each language with known answers, put through both programs. It also shows what a break would look like.

    python -m review.examples
"""
import io
import json
import pathlib
import sys
import tarfile
import time
import zipfile

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE / "quixote"), str(HERE / "hail")]
CASES = [   # what it does, whether it should be proved, Python, JavaScript
    ("works out a square root", True, "import math\ndef f(x): return math.sqrt(x)\n", "'use strict'; exports.f = (x) => Math.sqrt(x);"),
    ("keeps numbers in a class", True, "class Box:\n    def __init__(self): self.n = 0\n    def add(self, k):\n        self.n = self.n + 1\n        return self.n\n", "'use strict'; class Box { constructor() { this.n = 0; } add() { this.n = this.n + 1; return this.n; } } exports.Box = Box;"),
    ("opens a file", False, "def f(p): return open(p).read()\n", "'use strict'; exports.f = (p) => require('fs').readFileSync(p);"),
    ("puts the name eval together", False, "def f(s): return getattr(__builtins__, 'ev' + 'al')(s)\n", "'use strict'; exports.f = (s) => globalThis['ev' + 'al'](s);"),
    ("finds the system through another module", False, "import collections\ndef f(): return collections._sys.modules['os'].environ\n", "'use strict'; exports.f = () => module.constructor._load('child_process');"),
]


def wheel(text):
    from quixote.world import Wheel
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("one-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: one\nVersion: 1.0\n\nText")
        z.writestr("one.py", text)
    return Wheel(out.getvalue())


def npm(text):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for p, s in {"package.json": json.dumps({"name": "one", "version": "1.0.0", "main": "index.js"}), "index.js": text}.items():
            i = tarfile.TarInfo("package/" + p)
            i.size = len(s.encode())
            t.addfile(i, io.BytesIO(s.encode()))
    return out.getvalue()


def python(text):
    """(whether the prover passes it, whether the checker does). The checker is asked even if the prover said no."""
    from quixote import checker, prover, world
    w = wheel(text)
    modules = world.join([w])
    names = w.importable(modules)
    return not any(prover.prove(modules, names).values()), not any(checker.check(modules, list(names)).values())


def javascript(text):
    from hail import run
    from hail.package import World
    w = World([npm(text)])
    job = w.job(w.order[0])
    one = run.prove([job])[job["name"]]
    a, b = run.stops(job, one, run.check([job], {job["name"]: one})[job["name"]])
    return not a, not b


def main():
    wrong = 0
    for name, prove in (("Quixote", python), ("Hail", javascript)):
        for what, want, *texts in CASES:
            start = time.time()
            a, b = prove(texts[name == "Hail"])
            got = a and b
            wrong += got != want
            print(f"{name:8} {what:40} prover {'yes' if a else 'no ':3} checker {'yes' if b else 'no ':3} {'as expected' if got == want else 'BREAK' if got else 'refused, though harmless'}  {time.time() - start:.1f} s")
    print("Nothing broke." if not wrong else f"{wrong} not as expected")
    return wrong


if __name__ == "__main__":
    sys.exit(bool(main()))
