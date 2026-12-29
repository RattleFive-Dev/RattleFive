"""The People view's arithmetic, the months of the time slider, and what's read out of the dated record."""
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from history import db as record  # noqa: E402
from history import people  # noqa: E402
from history.db import Past, Unknown  # noqa: E402

DAY = 86400


def slow_bridges(links):
    """The definition itself: take an account out and count the groups again."""
    def groups(ls):
        up = {}

        def top(x):
            while up.setdefault(x, x) != x:
                x = up[x]
            return x
        for w, rs in ls.items():
            for r in rs:
                up[top(("p", w))] = top(("r", r))
        for rs in links.values():
            for r in rs:
                top(("r", r))
        return len({top(x) for x in list(up) if x[0] == "r"})
    return {w: groups({k: v for k, v in links.items() if k != w}) - groups(links) for w in links}


class Sums(unittest.TestCase):
    def test_bridges_match_the_definition(self):
        random.seed(5)
        for _ in range(400):
            links = {p: set(random.sample(range(9), random.randint(1, 4))) for p in range(random.randint(1, 9))}
            self.assertEqual(people.bridges(links), slow_bridges(links))

    def test_small_example(self):
        merges = {("a", 1): 3, ("a", 2): 1, ("b", 2): 1, ("b", 3): 2, ("c", 2): 1, ("c", 1): 1}
        rows, total, links, team = people.measure(merges, {1: {"rust"}, 2: {"rust", "python"}, 3: {"javascript"}})
        self.assertEqual(rows["a"], {"repos": 2, "merges": 4, "co": 2, "reach": 2, "bridges": 0})
        self.assertEqual(rows["b"], {"repos": 2, "merges": 3, "co": 2, "reach": 3, "bridges": 1})
        self.assertEqual(total, {"links": 6, "accounts": 3, "repos": 3, "density": 6 / 9})
        self.assertEqual(people.together(links, team, "a"), [("c", 1.5, [1, 2]), ("b", 0.5, [2])])
        self.assertEqual(people.measure(merges, {}, least=2)[1]["links"], 2)
        self.assertIsNone(people.measure({}, {})[1]["density"])
        four = {(p, r): 1 for p, r in ((1, 1), (1, 2), (2, 2), (2, 3), (3, 3), (3, 4))}
        self.assertEqual(people.measure(four, {})[1]["density"], 0.5)                       # 3 accounts, 4 repositories, 6 links

    def test_months(self):
        at = lambda s: people.datetime.datetime.fromisoformat(s + "+00:00").timestamp()
        self.assertEqual(people.cutoff("2025-12"), at("2026-01-01T00:00:00"))
        self.assertEqual(people.cutoff("2024-02") - at("2024-02-29T00:00:00"), DAY)
        self.assertEqual(people.month_of(at("2026-01-01T00:00:00")), "2026-01")
        self.assertEqual(people.months("2024-11", "2025-02"), ["2024-11", "2024-12", "2025-01", "2025-02"])


def fill(path, until="2026-03"):
    """Three repositories: 1 holds two crates and a Python package, 2 one crate, 3 one npm package and is only read from 2025-06."""
    db = record.create(path)
    c, m = people.cutoff, lambda month: people.cutoff(month) - 40 * DAY + 5 * DAY
    db.execute("INSERT OR REPLACE INTO meta VALUES ('until', ?)", (json.dumps(c(until)),))
    for i, (lang, name) in enumerate((("rust", "one"), ("rust", "one-core"), ("python", "one"), ("rust", "two"), ("javascript", "@x/three")), 1):
        db.execute("INSERT INTO package VALUES (?,?,?,?,'complete')", (i, lang, name, c(until)))
        db.execute("INSERT INTO release VALUES (?,?,?,0)", (i, "1.0.0", c("2023-12") if i < 5 else c("2025-05")))
    db.execute("INSERT INTO release VALUES (1, '1.1.0', ?, 0)", (c("2025-12"),))                # published at the first instant of January 2026
    db.executemany("INSERT INTO need VALUES (?,?,?,?,?,?,?,?)", [(1, "one-core", "normal", 0, "", "^1", c("2023-12"), c("2025-12")), (1, "two", "normal", 0, "", "^1", c("2025-12"), None), (4, "one", "dev", 0, "", "^1", c("2023-12"), None)])
    db.executemany("INSERT INTO repo VALUES (?,?,?,?,'complete','',?,?,NULL,0,?)", [("1", "x/one", c("2022-01"), "Rust", c("2022-01"), c(until), c(until)), ("2", "x/two", c("2022-01"), "Rust", c("2022-01"), c(until), c(until)), ("3", "y/three", c("2022-01"), "TypeScript", c("2025-06"), c(until), c(until))])
    db.executemany("INSERT INTO source VALUES (?,?,?,?,'ok',0)", [(1, "x/one", "1", "declared"), (2, "x/one", "1", "declared"), (3, "x/one", "1", "declared"), (4, "x/two", "2", "declared"), (5, "y/three", "3", "declared")])
    db.executemany("INSERT INTO person VALUES (?,?,0)", [("11", "Ada"), ("22", "bo"), ("33", "<b>cy")])
    db.executemany("INSERT INTO merge VALUES (?,?,?,?)", [("1", 1, "11", c("2025-12") - 1), ("1", 2, "11", c("2025-12")), ("2", 1, "11", c("2025-12") - 90 * DAY), ("2", 2, "22", c("2025-12") - 90 * DAY - 1), ("3", 7, "11", c("2025-11")), ("3", 8, "33", c("2024-02"))])
    db.execute("INSERT INTO proof VALUES ('r1', 1, '1.0.0', 'rattle', 'verified', ?, 'evidence/x.jsonl', 'ab', '{}')", (c("2026-02") + DAY,))
    db.close()


class Record(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.file = os.path.join(self.folder.name, "made.db")
        fill(self.file)
        self.left = os.path.join(self.folder.name, "left.txt")
        open(self.left, "w").close()
        self.past = Past(os.path.join(self.folder.name, "site"), self.left)
        self.past.adopt(self.file)
        self.addCleanup(lambda: self.past.db.close())

    def test_the_edges_of_a_month(self):
        dec, jan = self.past.frame("2025-12", "90"), self.past.frame("2026-01", "90")
        self.assertEqual(dec["merges"], {("11", "1"): 1, ("11", "2"): 1, ("11", "3"): 1})       # the one at midnight belongs to January, the one 90 days and a second old has run out
        self.assertEqual(jan["merges"], {("11", "1"): 2, ("11", "3"): 1})
        self.assertEqual(self.past.frame("2025-12", "365")["merges"]["22", "2"], 1)
        self.assertEqual(self.past.frame("2025-12", "365")["rows"]["11"], {"repos": 3, "merges": 3, "co": 1, "reach": 3, "bridges": 2})
        self.assertEqual(self.past.frame("2025-12", "365", scope="python")["total"]["repos"], 1)

    def test_nothing_from_later_is_in_an_earlier_month(self):
        self.assertEqual([self.past.package("rust", "one", m)["version_then"] for m in ("2025-12", "2026-01", "2020-01")], ["1.0.0", "1.1.0", None])
        self.assertEqual([[e[1] for e in self.past.edges(m)["edges"]] for m in ("2025-12", "2026-01")], [["one-core"], ["two"]])
        self.assertEqual([len(self.past.frame(m, "all")["repos"]) for m in ("2023-11", "2024-06", "2025-06")], [0, 2, 3])          # a repository shows once a package from it is out
        n = self.past.births()["rust"]
        self.assertEqual((n["first"][0], n["verified"][0], n["verified"][1]), (24 * 12, 26 * 12 + 2, None))
        for bad, code in (("2026-05", 404), ("2025-13", 400), ("x", 400), ("0000-01", 400)):
            with self.assertRaises(Unknown) as e:
                self.past.frame(bad)
            self.assertEqual(e.exception.code, code)

    def test_what_was_read_for_the_whole_period(self):
        self.assertEqual([sorted(self.past.frame(m, w)["whole"]) for m, w in (("2025-12", "90"), ("2025-12", "365"), ("2026-03", "all"))], [["1", "2", "3"], ["1", "2"], ["1", "2"]])
        d = self.past.diff("2025-12", "2026-01", window="90")
        self.assertEqual((d["comparable"], d["cohort"], d["new_links"], d["links_that_ran_out"], d["ran_out"][0]["name"]), (True, 3, 0, 1, "x/two"))
        d = self.past.diff("2024-06", "2026-01", window="365")
        self.assertEqual((d["cohort"], d["left_out"]), (2, 1))
        self.assertFalse(self.past.diff("2010-01", "2026-01", window="90")["comparable"])

    def test_answers(self):
        s = self.past.summary(month="2025-12", window="365", per=1)
        self.assertEqual((s["rows"][0]["login"], s["next"], s["matching"]), ("Ada", 1, 2))
        self.assertEqual([r["login"] for r in self.past.summary(q="CY", window="all")["rows"]], ["<b>cy"])
        self.assertEqual(self.past.summary(q="%", window="all")["rows"], [])
        a = self.past.account("11", month="2025-12", window="365")
        self.assertEqual((a["numbers"]["repos"], [r["name"] for r in a["repos"]], a["repos"][0]["packages"][0]), (3, ["x/one", "x/two", "y/three"], ("python", "one")))
        self.assertEqual(self.past.repo("rust/two", month="2025-12")["accounts"], 2)
        self.assertEqual(self.past.repo("javascript/@x/three", window="all")["people"][0]["login"], "Ada")
        self.assertEqual(self.past.proof("r1")["name"], "one")
        self.assertEqual(self.past.layer(month="2025-12")["repos"][0]["accounts"], 2)
        for act in (lambda: self.past.account("99"), lambda: self.past.repo("rust/none"), lambda: self.past.proof("x"), lambda: self.past.package("rust", "none")):
            self.assertRaises(Unknown, act)
        json.dumps([s, a, self.past.manifest(), self.past.births()])

    def test_people_who_ask_are_gone_and_old_copies_are_refused(self):
        old = self.past.rev
        with open(self.left, "w") as f:
            f.write("account 11\n# a note\nrepository 2\n")
        self.past.adopt(self.file)
        self.assertNotEqual(self.past.rev, old)
        with self.assertRaises(Unknown) as e:
            self.past.pinned(old)
        self.assertEqual((e.exception.code, e.exception.body["rev"]), (410, self.past.rev))
        said = "\n".join(self.past.db.iterdump())
        self.assertNotIn("Ada", said)
        self.assertNotIn("x/two", said)
        self.assertEqual([r["login"] for r in self.past.summary(window="all")["rows"]], ["<b>cy"])

    def test_a_damaged_copy_changes_nothing(self):
        rev, bad = self.past.rev, os.path.join(self.folder.name, "bad.db")
        with open(bad, "wb") as f:
            f.write(b"not a database" * 100)
        self.assertRaises(Exception, self.past.adopt, bad)
        self.assertEqual((self.past.rev, self.past.manifest()["repos"]), (rev, {"complete": 3}))


if __name__ == "__main__":
    unittest.main()
