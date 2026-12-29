"""The collector of the dated record, the copy it hands out, and how the site takes a copy in. Nothing here uses the network."""
import json
import os
import pathlib
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from history import collect, db as record, pack  # noqa: E402
from history.db import Past, Unknown  # noqa: E402
from history.site import Answers, Taker, features  # noqa: E402
from tests.test_history import fill  # noqa: E402

NOW = 1_790_000_000


def repo(n, prs, more=None, **change):
    return {"databaseId": n, "nameWithOwner": f"x/r{n}", "isFork": False, "isPrivate": False, "createdAt": "2020-01-01T00:00:00Z", "primaryLanguage": None,
            "pullRequests": {"pageInfo": {"hasNextPage": bool(more), "endCursor": more}, "nodes": [{"number": k, "mergedAt": at, "updatedAt": at, "author": {"__typename": kind, "login": who, "databaseId": 100 + len(who)}} for k, at, who, kind in prs]}, **change}


class Fake:
    left = 500

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def ask(self, asks):
        self.asked += asks
        out = [self.pages[a] for a in asks]
        if "stop" in out:
            raise collect.Paused()
        return out


class Reading(unittest.TestCase):
    def test_addresses(self):
        good = {"https://github.com/a/b": "a/b", "git+https://github.com/a/b.git": "a/b", "git@github.com:a/b.c.git": "a/b.c", "https://github.com/a/b/tree/main/x#y": "a/b", "github:a/b": "a/b", "a/b": "a/b", "git+ssh://git@github.com/a/b.git": "a/b"}
        self.assertEqual({k: collect.address(k) for k in good}, good)
        for bad in (None, 5, "", "https://gitlab.com/a/b", "https://github.com/a", "https://github.com/sponsors/a", "https://evilgithub.com/a/b", "https://github.com.evil.test/a/b", "https://github.com/a/..", "x" * 500):
            self.assertIsNone(collect.address(bad), bad)

    def test_spans_give_back_every_release(self):
        rel = [(1, {"a", "b"}), (2, {"a"}), (2, {"a", "c"}), (5, set()), (7, {"a"})]
        got = collect.spans(rel)
        at = lambda t: {n for n, since, until in got if since <= t and (until is None or until > t)}
        self.assertEqual([at(t) for t in (0, 1, 2, 4, 5, 6, 7, 9)], [set(), {"a", "b"}, {"a", "c"}, {"a", "c"}, set(), set(), {"a"}, {"a"}])

    def test_bots(self):
        bot = lambda login, kind="User": collect.is_bot({"__typename": kind, "login": login})
        self.assertEqual([bot("x", "Bot"), bot("dependabot[bot]"), bot("my-bot"), bot("bors"), bot("abbot"), bot("Botond"), bot("robotics-fan"), bot("ghost", "Mannequin")], [True, True, True, True, False, False, False, True])


class Merging(unittest.TestCase):
    def setUp(self):
        self.db = record.create(":memory:")
        for i, name in enumerate(("one", "two", "three"), 1):
            self.db.execute("INSERT INTO package VALUES (?,'rust',?,0,'complete')", (i, name))
            self.db.execute("INSERT INTO source VALUES (?,?,NULL,'declared','waiting',0)", (i, f"x/r{i}"))
        self.wanted = {"rust": [["one", "x/r1"], ["two", "x/r2"], ["three", "x/r3"]]}

    def read(self, pages, pages_each=5, now=NOW):
        fake = Fake(pages)
        collect.merges(self.db, fake, self.wanted, 10, pages_each, log=lambda *a: None, now=now)
        return fake.asked

    def state(self):
        return {r[0]: r[1:] for r in self.db.execute("SELECT id, state, covered_from, seen_to, cursor, skipped FROM repo")}

    def test_reading_back_stopping_and_catching_up(self):
        none = {("x/r2", None): None, ("x/r3", None): repo(3, [], isFork=True)}
        first = repo(1, [(9, "2026-06-01T00:00:00Z", "ada", "User"), (8, "2026-05-01T00:00:00Z", "ci", "Bot")], "c1")
        self.read({("x/r1", None): first, ("x/r1", "c1"): "stop", **none})
        s = self.state()["1"]
        self.assertEqual(s, ("reading", collect.stamp("2026-05-01T00:00:00Z") + 1, NOW, "c1", 1))
        self.assertEqual(self.db.execute("SELECT state, COUNT(*) FROM source GROUP BY state").fetchall(), [("gone", 2), ("ok", 1)])
        # the next day: one new merge at the front, and the rest from where it stopped
        day = repo(1, [(10, "2026-09-29T00:00:00Z", "bo", "User"), (9, "2026-06-01T00:00:00Z", "ada", "User")], "z")
        rest = repo(1, [(7, "2021-05-01T00:00:00Z", "cyd", "User")])
        self.assertEqual(self.read({("x/r1", None): day, ("x/r1", "c1"): rest}, now=NOW + 9 * 10**6), [("x/r1", None), ("x/r1", "c1")])
        self.assertEqual(self.state()["1"], ("complete", collect.stamp("2020-01-01T00:00:00Z"), NOW + 9 * 10**6, None, 1))
        self.assertEqual([n for (n,) in self.db.execute("SELECT number FROM merge ORDER BY number")], [7, 9, 10])

    def test_a_repository_that_goes_private_is_dropped(self):
        ok = {("x/r2", None): None, ("x/r3", None): None}
        self.read({("x/r1", None): repo(1, [(1, "2026-06-01T00:00:00Z", "ada", "User")]), **ok})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM merge").fetchone(), (1,))
        self.read({("x/r1", None): repo(1, [], isPrivate=True)})
        self.assertEqual((self.db.execute("SELECT COUNT(*) FROM merge").fetchone(), self.state()["1"][0]), ((0,), "left out"))

    def test_no_answer_changes_nothing(self):
        self.read({("x/r1", None): False, ("x/r2", None): False, ("x/r3", None): False})
        self.assertEqual(self.db.execute("SELECT DISTINCT state FROM source").fetchall(), [("waiting",)])


class Receipts(unittest.TestCase):
    def test_numbers_stay_when_a_file_grows(self):
        with tempfile.TemporaryDirectory() as d:
            root, db = pathlib.Path(d), record.create(":memory:")
            f = root / "evidence" / "nightly" / "2026-12-29.jsonl"
            f.parent.mkdir(parents=True)
            row = lambda n, g: json.dumps({"crate": n, "version": "1.0.0", "group": g, "sha256": "ab"}) + "\n"
            f.write_text(row("b", "verified"))
            collect.checks(db, root, log=lambda *a: None)
            had = db.execute("SELECT id FROM proof").fetchall()
            f.write_text(row("a", "turned down") + row("b", "verified"))
            collect.checks(db, root, log=lambda *a: None)
            got = db.execute("SELECT p.name, f.id, f.answer, f.file, f.at FROM proof f JOIN package p ON p.id=f.package ORDER BY p.name").fetchall()
            self.assertEqual([(r[0], r[2], r[3]) for r in got], [("a", "turned down", "evidence/nightly/2026-12-29.jsonl#L1"), ("b", "verified", "evidence/nightly/2026-12-29.jsonl#L2")])
            self.assertEqual(had[0][0], got[1][1])
            self.assertEqual(got[1][4], collect.stamp("2026-12-29T00:00:00Z"))


class Site(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dir = pathlib.Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.asked = self.dir / "asked.txt"
        self.asked.write_text("")
        self.past = Past(self.dir / "site", self.asked)
        self.addCleanup(lambda: self.past.db and self.past.db.close())
        fill(self.dir / "h.db")
        self.files, self.said = {}, []
        self.publish()
        self.taker = Taker(self.past, lambda *a: self.said.append(a[0]), self.read)

    def publish(self):
        pack.pack(self.dir / "h.db", self.dir / "out")
        self.files = {n: (self.dir / "out" / n).read_bytes() for n in ("history.json", "history.db.gz")}

    def read(self, name, to=None, most=0):
        if to is None:
            return self.files[name]
        pathlib.Path(to).write_bytes(self.files[name])
        return pack.hashlib.sha256(self.files[name]).hexdigest()

    def test_taking_a_copy_in(self):
        self.assertTrue(self.taker.look())
        rev = self.past.rev
        self.assertFalse(self.taker.look())
        self.assertEqual(sorted(p.name for p in (self.dir / "site").iterdir()), ["history.db", "taken.json"])
        self.files["history.json"] = json.dumps({"sha256": "0" * 64}).encode()          # half replaced
        self.assertRaises(ValueError, self.taker.look)
        self.assertEqual(self.past.rev, rev)

    def test_someone_who_asks_is_gone_within_the_hour_and_stays_gone(self):
        self.taker.leave_out()
        self.taker.look()
        old = self.past.rev
        self.assertEqual(self.past.account("11", month="")["login"], "Ada")
        self.asked.write_text("account 11\n")
        self.taker.leave_out()
        self.assertNotEqual(self.past.rev, old)
        self.assertRaises(Unknown, self.past.account, "11", month="")
        self.taker.had = None
        (self.dir / "site" / "taken.json").unlink()
        self.taker.look()                                                             # a new copy that still has the account
        self.assertRaises(Unknown, self.past.account, "11", month="")
        self.assertNotIn(b"Ada", (self.dir / "site" / "history.db").read_bytes())
        self.asked.unlink()                                                           # if the list can't be read, nothing new is taken in
        self.taker.had = None
        (self.dir / "site" / "taken.json").unlink()
        self.assertRaises(OSError, self.taker.look)

    def test_parts_that_are_off_answer_nothing(self):
        self.taker.look()
        self.assertEqual(features("all"), ["people", "history", "receipts", "research", "watches", "walks"])
        self.assertEqual(features(""), [])
        some = Answers(self.past, ["receipts"])
        self.assertIsNone(some.get("/api/people/summary", {}))
        self.assertEqual(some.get("/api/history/package", {"language": ["rust"], "name": ["one"]})[0], 200)
        every = Answers(self.past, features("all"))
        ask = lambda path, **q: every.get(path, {k: [v] for k, v in q.items()})
        self.assertEqual([ask("/api/people/summary", limit="999")[0], ask("/api/people/summary", other="1")[0], ask("/api/people/account/x")[0], ask("/api/proofs/zz")[0], ask("/api/history/frame", month="2025-13")[0], ask("/api/history/frame", rev="000000000000")[0]], [400, 400, 404, 404, 400, 410])
        self.assertEqual(ask("/api/history/frame", month="2025-12", rev=self.past.rev)[::2], (200, True))
        self.assertIs(self.past.manifest(), self.past.manifest())


if __name__ == "__main__":
    unittest.main()
