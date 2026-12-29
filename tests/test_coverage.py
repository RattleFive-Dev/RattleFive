"""The coverage tool, and that it counts just like the page and the agents do on the same lock files."""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import coverage  # noqa: E402

CARGO = '''version = 4
[[package]]
name = "mine"
version = "0.1.0"
dependencies = ["one"]
[[package]]
name = "one"
version = "1.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "ab"
[[package]]
name = "one"
version = "2.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
[[package]]
name = "constructor"
version = "1.0.0"
source = "sparse+https://index.crates.io/"
[[package]]
name = "two"
version = "1.0.0"
source = "git+https://github.com/x/two#ab"
[[package]]
name = "three"
version = "1.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
[[package]]
name = "four"
version = "1.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
'''
UV = '''version = 1
requires-python = ">=3.11"
[[package]]
name = "Typing_Extensions"
version = "4.1"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "mine"
version = "0.1"
source = { virtual = "." }
'''
POETRY = '''[[package]]
name = "six"
version = "1.16.0"
description = ""
optional = false
python-versions = "*"
[[package]]
name = "private"
version = "1.0"
python-versions = "*"
[package.source]
type = "legacy"
url = "https://example.test"
'''
NPM = json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "mine"}, "node_modules/@x/three": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/@x/three/-/three-1.0.0.tgz"},
                  "node_modules/a/node_modules/b": {"version": "2.0.0"}, "node_modules/c": {"version": "1.0.0", "resolved": "git+ssh://git@github.com/x/c.git"}, "node_modules/l": {"link": True}}})
REQ = "# mine\nsix==1.16.0\nrequests>=2 ; python_version > '3'\ntyping_extensions === 4.1\n-e .\n-r other.txt\n"
INDEX = {"rev": "abc", "until": 1798500000, "rust": {"one": {"1.0.0": ["rattle"]}, "three": {"1.0.0": ["linked"]}, "four": {"1.0.0": ["repaired"]}}, "python": {"typing-extensions": {"4.1": ["quixote"]}, "six": {"1.15.0": ["quixote"]}}, "javascript": {"@x/three": {"1.0.0": ["hail"]}}}
FILES = {"Cargo.lock": CARGO, "uv.lock": UV, "poetry.lock": POETRY, "package-lock.json": NPM, "requirements.txt": REQ, "\r\n": CARGO.replace("\n", "\r\n"), "example": (ROOT / "web" / "example.lock").read_text("utf-8")}
COUNTS = {"Cargo.lock": (1, 5, 2), "uv.lock": (1, 1, 1), "poetry.lock": (0, 1, 1), "package-lock.json": (1, 2, 1), "requirements.txt": (1, 3, 1), "\r\n": (1, 5, 2)}


class Counts(unittest.TestCase):
    def test_what_counts(self):
        for name, want in COUNTS.items():
            m = coverage.measure(*coverage.read_lock(FILES[name]), INDEX)
            self.assertEqual((m["checked"], m["total"], m["left_out"]), want, name)
        m = coverage.measure(*coverage.read_lock(CARGO), INDEX)
        self.assertEqual((m["linked_only"], m["repaired_copy_only"], m["percent"], m["unchecked"]), (1, 1, 20.0, ["constructor 1.0.0", "one 2.0.0"]))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_counts_the_same(self):
        js = """const fs=require("fs"),r=process.argv[1];const readLock=new Function(fs.readFileSync(r+"/web/lock.js","utf8")+";return readLock")(),{makeEvidence}=require(r+"/web/evidence.js"),e=makeEvidence({});
        const d=JSON.parse(fs.readFileSync(0,"utf8"));console.log(JSON.stringify(Object.fromEntries(Object.entries(d.files).map(([k,t])=>{const m=e.measure(readLock(t),d.index);return [k,[m.language,m.checked,m.total,m.linked_only,m.repaired_copy_only,m.left_out,m.rows.map(x=>x.name+" "+x.version).sort()]]}))))"""
        out = subprocess.run(["node", "-e", js, str(ROOT)], input=json.dumps({"files": FILES, "index": INDEX}), capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        page = json.loads(out.stdout)
        for name, text in FILES.items():
            lang, packages, left = coverage.read_lock(text)
            m = coverage.measure(lang, packages, left, INDEX)
            self.assertEqual(page[name], [lang, m["checked"], m["total"], m["linked_only"], m["repaired_copy_only"], left, sorted(f"{n} {v}" for n, v in packages)], name)

    def test_how_it_ends(self):
        with tempfile.TemporaryDirectory() as d:
            put = lambda n, t: str((pathlib.Path(d, n).write_text(t, "utf-8"), pathlib.Path(d, n))[1])
            lock, index, empty, bad = put("Cargo.lock", CARGO), put("i.json", json.dumps(INDEX)), put("e.json", json.dumps({"lockfileVersion": 3, "packages": {}})), put("bad.txt", "[x]\na=1\n")

            def run(*a):
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    return coverage.main(list(a)), out.getvalue()
            self.assertEqual([run(lock, "--index", index)[0], run(lock, "--index", index, "--at-least", "20")[0], run(lock, "--index", index, "--at-least", "20.1")[0], run(bad, "--index", index)[0], run(lock, "--index", index + "x")[0], run(lock, "--index", bad)[0]], [0, 0, 1, 2, 3, 3])
            svg = os.path.join(d, "b.svg")
            code, said = run(empty, "--index", index, "--badge", svg, "--at-least", "50")
            self.assertEqual(code, 0)
            self.assertIn("N/A", said)
            text = pathlib.Path(svg).read_text("utf-8")
            self.assertIn("N/A", text)
            self.assertIn("as of 2026-12-28", text)


if __name__ == "__main__":
    unittest.main()
