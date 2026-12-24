import io
import unittest
import zipfile

from quixote.__main__ import answer
from quixote.world import Wheel
from tests import attacks


def pack(name, files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for p, s in {f"{name}-1.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n\nText", **files}.items():
            z.writestr(p, s)
    return Wheel(out.getvalue())


class Quixote(unittest.TestCase):
    def test_every_attack_is_refused_by_both_programs(self):
        wrong, tried, plain = attacks.run()
        self.assertEqual(wrong, 0)
        self.assertGreaterEqual(tried, 181)
        self.assertEqual(plain, 6)

    def test_proves_a_plain_package(self):
        r = answer([pack("a", {"a/__init__.py": "from .b import f\n", "a/b.py": "import math\ndef f(x): return math.sqrt(x)\n"})])
        self.assertTrue(r["proved"])
        self.assertEqual((r["name"], r["version"], r["modules"]), ("a", "1.0", ["a", "a.b"]))

    def test_follows_what_a_package_imports(self):
        a = {"a.py": "import b\ndef f(): return b.g()\n"}
        self.assertTrue(answer([pack("a", a), pack("b", {"b.py": "def g(): return 1\n"})])["proved"])
        for world in ([pack("a", a), pack("b", {"b.py": "import socket\ndef g(): return socket.socket()\n"})], [pack("a", a)]):
            r = answer(world)
            self.assertFalse(r["proved"])
            self.assertTrue(r["prover"] and r["checker"])

    def test_refuses_code_that_it_cannot_see(self):
        fine = {"a.py": "x = 1\n"}
        for more in ({"a.pth": "import a\n"}, {"a-1.0.data/purelib/z.py": "import os\n"}, {"a-1.0.data/platlib/z.so": ""}, {"z.so": ""}, {"z.pyc": ""}, {"z.py": b"\xff\xfe"}):
            self.assertFalse(answer([pack("a", {**fine, **more})])["proved"], more)
        self.assertFalse(answer([pack("a", {})])["proved"])


if __name__ == "__main__":
    unittest.main()
