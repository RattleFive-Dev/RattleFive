"""The map's data. Run: python -m unittest tests.test_atlas"""
import gzip
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from reach.store import Store  # noqa: E402
from scanner import atlas  # noqa: E402
from scanner.book import Book  # noqa: E402
from scanner.registry import Registry  # noqa: E402


class AtlasTests(unittest.TestCase):
    def setUp(self):
        reg = Registry(":memory:")
        self.store = Store(reg)
        self.save("python", "Flask", "3.1", "reaches", 50, ["click", "Jinja_2", "not-read", "flask"])
        self.save("python", "click", "8.1", "closed", 90, [])
        self.save("python", "jinja.2", "3.0", "leans", 70, ["click"])
        self.save("javascript", "click", "1.0", "closed", None, [])
        self.atlas = atlas.Atlas(Book(reg), self.store)

    def save(self, lang, name, version, result, downloads, needs):
        self.store.save(lang, {"name": name, "version": version}, {"result": result, "gained": [], "reach": {}, "lines": 7, "needs": needs}, downloads, 2)

    def test_links_join_only_packages_on_the_map(self):
        d = self.atlas.draw()["python"]
        self.assertEqual(d["names"], ["click", "jinja.2", "Flask"])          # most downloaded first
        self.assertEqual(d["u"], [[], [0], [0, 1]])                          # names are matched the way PyPI does, and a package never uses itself
        self.assertEqual(d["m"], [0, 0, 1])                                  # one that we haven't read is counted, not drawn
        self.assertEqual([d["results"][int(c)] for c in d["r"]], ["closed", "leans", "reaches"])

    def test_languages_dont_mix(self):
        d = self.atlas.draw()
        self.assertEqual((d["javascript"]["names"], d["javascript"]["u"], d["javascript"]["d"]), (["click"], [[]], [None]))
        self.assertEqual(d["rust"]["names"], [])

    def test_proved_is_only_for_the_very_release(self):
        with mock.patch.object(atlas, "PROVED") as p:
            p.read_text.return_value = json.dumps({"python": {"click": "8.1", "Flask": "3.0"}})
            self.assertEqual(self.atlas.draw()["python"]["p"], [0])
            p.read_text.side_effect = OSError
            self.assertEqual(self.atlas.draw()["python"]["p"], [])

    def test_one_drawing_is_shared(self):
        first = self.atlas.gzipped()
        self.save("python", "new", "1", "closed", 1, [])
        self.assertIs(self.atlas.gzipped(), first)
        self.assertEqual(json.loads(gzip.decompress(first))["python"]["names"][0], "click")
        self.atlas.made -= atlas.KEEP + 1
        self.assertIn("new", json.loads(gzip.decompress(self.atlas.gzipped()))["python"]["names"])


if __name__ == "__main__":
    unittest.main()
