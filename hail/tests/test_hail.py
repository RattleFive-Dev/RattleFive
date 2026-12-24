import io
import json
import tarfile
import unittest

from hail import run
from hail.package import World, fits
from tests import attacks


def pack(name, files, **more):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for p, s in {"package.json": json.dumps({"name": name, "version": "1.0.0", "main": "index.js", **more}), **files}.items():
            i = tarfile.TarInfo("package/" + p)
            i.size = len(s.encode())
            t.addfile(i, io.BytesIO(s.encode()))
    return out.getvalue()


def answer(*archives):
    w = World(archives)
    job = w.job(w.order[0])
    one = run.prove([job])[job["name"]]
    a, b = run.stops(job, one, run.check([job], {job["name"]: one})[job["name"]])
    return a, b


class Hail(unittest.TestCase):
    def test_every_attack_is_refused_by_both_programs(self):
        wrong, tried, plain = attacks.run()
        self.assertEqual(wrong, 0)
        self.assertGreaterEqual(tried, 248)
        self.assertEqual(plain, 12)

    def test_follows_what_a_package_loads(self):
        good, bad = pack("b", {"index.js": "exports.x = 1"}), pack("b", {"index.js": "exports.x = require('fs')"})
        a = pack("a", {"index.js": "'use strict'; exports.y = () => require('b').x + 1"}, dependencies={"b": "^1.0.0"})
        self.assertEqual(answer(a, good), ([], []))
        self.assertTrue(all(answer(a, bad)))
        self.assertTrue(all(answer(a)))

    def test_refuses_an_install_script(self):
        self.assertTrue(answer(pack("a", {"index.js": "exports.x = 1"}, scripts={"postinstall": "node x.js"}))[0])

    def test_reads_ranges_like_npm(self):
        for v, wanted, yes in (("1.2.3", "^1.0.0", True), ("2.0.0", "^1.0.0", False), ("0.2.5", "^0.2.1", True), ("0.3.0", "^0.2.1", False), ("1.2.9", "~1.2.3", True), ("1.3.0", "~1.2.3", False), ("3.1.0", ">=2 <4", True), ("4.0.0", "2 || 4", True)):
            self.assertEqual(fits(v, wanted), yes, (v, wanted))


if __name__ == "__main__":
    unittest.main()
