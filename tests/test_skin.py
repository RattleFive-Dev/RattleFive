"""The front page's snake, and what a new visitor is told first. Run: python -m unittest tests.test_skin"""
import gzip
import json
import pathlib
import sys
import threading
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import server  # noqa: E402
from scanner import skin  # noqa: E402


def book(**many):
    records = {}
    for result, n in many.items():
        for i in range(n):
            records[f"{result}{i}"] = {"name": f"{result}{i}", "result": result, "source": "github" if result == "held" and i == 0 else "crates", "lines": i, "downloads": i or None}
    return SimpleNamespace(records=records, lock=threading.Lock())


class SkinTests(unittest.TestCase):
    def test_same_mix_most_downloaded_first(self):
        d = skin.Skin(book(verified=1000, held=8990, flagged=10)).draw()
        self.assertEqual(d["counts"], {"verified": 1000, "passed": 0, "turned_down": 0, "waiting": 0, "held": 8990, "flagged": 10})
        self.assertEqual({k: len(v) for k, v in d["scales"].items() if v}, {"verified": 300, "held": 2697, "flagged": 3})
        self.assertEqual(d["scales"]["verified"][0], ["verified999", 999, 999])

    def test_only_crates_get_a_scale(self):
        names = [n for n, _, _ in skin.Skin(book(held=3)).draw()["scales"]["held"]]
        self.assertEqual(names, ["held2", "held1"])

    def test_an_empty_registry(self):
        self.assertEqual(sum(skin.Skin(book()).draw()["counts"].values()), 0)

    def test_one_answer_is_shared(self):
        s = skin.Skin(book(verified=2)); first = s.gzipped()
        s.book.records.clear()
        self.assertIs(s.gzipped(), first)
        s.made -= skin.KEEP + 1
        self.assertEqual(json.loads(gzip.decompress(s.gzipped()))["counts"]["verified"], 0)


class HubTests(unittest.TestCase):
    def test_a_long_run_of_log_lines_doesnt_hide_the_state(self):
        hub = server.Hub()
        hub.emit("stats", {"state": "scanning"}); hub.emit("repo", {"full_name": "old"}); hub.emit("repo", {"full_name": "a/b"}); hub.emit("file", {"path": "src/lib.rs"})
        for i in range(700):
            hub.emit("log", {"text": f"skip {i}"})
        _, backlog = hub.subscribe()
        self.assertEqual([e["kind"] for e in backlog[:3]], ["stats", "repo", "file"])
        self.assertEqual(backlog[1]["full_name"], "a/b")
        self.assertEqual(len(backlog), 503)
        self.assertEqual([e["id"] for e in backlog], sorted(e["id"] for e in backlog))

    def test_nothing_is_sent_twice(self):
        hub = server.Hub()
        hub.emit("stats", {"state": "scanning"}); hub.emit("log", {"text": "x"})
        self.assertEqual([e["id"] for e in hub.subscribe()[1]], [1, 2])


if __name__ == "__main__":
    unittest.main()
