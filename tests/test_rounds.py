"""Rounds of the holders' vote: deadlines, one count, empty rounds, ties, and what's kept."""
import datetime
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scanner import rounds  # noqa: E402
from scanner.book import Book  # noqa: E402
from scanner.holders import Holders, No  # noqa: E402
from scanner.registry import Registry  # noqa: E402
from scanner.rounds import NOTICE, Rounds, Schedule  # noqa: E402
from tests.test_book import row  # noqa: E402

at = lambda *a, tz=datetime.timezone.utc: datetime.datetime(*a, tzinfo=tz).timestamp()


class Times(unittest.TestCase):
    def test_schedules(self):
        self.assertEqual(Schedule("daily 02:00 UTC").after(at(2026, 12, 31, 2)), at(2027, 1, 1, 2))
        week = Schedule("weekly fri 17:00 America/Los_Angeles")
        self.assertEqual(week.after(at(2027, 1, 1)), at(2027, 1, 2, 1))                    # Friday 17:00 there is Saturday 01:00 UTC
        self.assertEqual(week.after(at(2027, 3, 13, 12)), at(2027, 3, 20))                 # and 00:00 UTC once the clocks have changed
        for none in ("paused", "", "weekly 17:00 UTC", "daily 25:00 UTC"):
            self.assertIsNone(Schedule(none).after(0))


class RoundTests(unittest.TestCase):
    def setUp(self):
        self.now, self.held, self.reads = at(2026, 12, 29, 9), {}, 0
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "r.db")
        self.reg = Registry(self.path)
        self.reg.db.execute("PRAGMA synchronous=OFF")            # the disk is the slow part of these tests
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.reg.db.close)
        for i in range(25):
            self.reg.save(row(f"a/c{i:02}", crate=f"c{i:02}", downloads=100 - i))
        self.h = self.open()

    def open(self, reg=None):
        reg = reg or self.reg
        clock = lambda: self.now
        return Holders(reg, Book(reg), balance=self.balance, clock=clock, rounds=Rounds(reg, Schedule("weekly fri 17:00 America/Los_Angeles"), clock, lambda c, v: "f" * 64))

    def balance(self, w):
        self.reads += 1
        if self.held.get(w, 10_000) is None:
            raise OSError("down")
        return self.held.get(w, 10_000)

    def vote(self, wallet, crate, when=None):
        self.reg.db.execute("INSERT INTO votes VALUES (?,?,?,?)", (self.h.round, wallet, crate, when or self.now))
        self.reg.db.commit()

    def over(self):
        self.now = self.h.rounds.now()["closes_at"]

    def test_the_first_deadline_gives_notice_and_does_not_move(self):
        first = self.h.rounds.now()
        self.assertGreaterEqual(first["closes_at"], self.now + NOTICE)
        self.assertEqual((first["status"], first["voting"]), ("open", True))
        other = Rounds(self.reg, Schedule("daily 02:00 UTC"), lambda: self.now)            # a new schedule is for the rounds after this one
        self.assertEqual(other.now()["closes_at"], first["closes_at"])
        self.over()
        self.h.close()
        self.assertEqual(other.now()["closes_at"], first["closes_at"] + 7 * 86400)

    def test_counting_daily_as_before_needs_no_notice(self):
        for rule, longest in (("daily 02:00 UTC", 0), ("daily 03:00 UTC", NOTICE)):
            reg = Registry(":memory:")
            self.addCleanup(reg.db.close)
            closes = Rounds(reg, Schedule(rule), lambda: self.now).now()["closes_at"]
            self.assertTrue(self.now + longest < closes <= self.now + longest + 86400, rule)

    def test_paused_and_started_again(self):
        reg = Registry(":memory:")
        self.addCleanup(reg.db.close)
        self.assertEqual({k: v for k, v in Rounds(reg, Schedule("paused"), lambda: self.now).now().items() if k in ("status", "voting", "closes_at")}, {"status": "paused", "voting": False, "closes_at": None})
        self.assertGreaterEqual(Rounds(reg, Schedule(), lambda: self.now).now()["closes_at"], self.now + NOTICE)

    def test_an_empty_round_is_closed_and_kept(self):
        with self.assertRaises(No):
            self.h.close()
        self.over()
        self.assertEqual(self.h.close(), {"round": 1, "voters": 0, "dropped": 0, "picks": []})
        kept = self.h.rounds.one(1)
        self.assertEqual((kept["reason"], kept["picks"], kept["votes"], self.h.round), ("Nobody voted.", [], 0, 2))
        with self.assertRaises(No):
            self.h.close()
        self.assertEqual(self.h.rounds.past()["total"], 1)

    def test_one_nineteen_twenty_and_twenty_one(self):
        for n in (1, 19, 20, 21):
            for i in range(n):
                self.vote(f"w{i}", f"c{i:02}", self.now + n - i)                            # the last one voted for came first
            r = self.h.round
            self.over()
            self.h.close()
            got = self.h.rounds.one(r)
            self.assertEqual(len(got["picks"]), min(n, 20))
            self.assertEqual([p["name"] for p in got["picks"]][:2], [f"c{n - 1:02}", f"c{n - 2:02}"][:min(n, 2)])           # the same number of votes: whichever got its first vote earlier
            self.assertEqual(got["left_out"], [{"name": "c00", "votes": 1, "lane": "rust", "why": "below the top 20"}] if n == 21 else [])
            self.assertEqual([p["place"] for p in got["picks"]], list(range(1, min(n, 20) + 1)))

    def test_balances_that_fell_or_cannot_be_read(self):
        self.vote("gone", "c01")
        self.vote("stays", "c02")
        self.vote("gone", "c02")
        self.held = {"gone": 9_999, "stays": None}
        self.over()
        with self.assertRaises(No):
            self.h.close()
        now = self.h.rounds.now()
        self.assertEqual((now["status"], now["voting"], now["round"], len(self.h._rows("SELECT * FROM votes"))), ("delayed", False, 1, 3))
        self.held["stays"] = 10_000
        self.h.close()
        got = self.h.rounds.one(1)
        self.assertEqual(([(p["name"], p["votes"]) for p in got["picks"]], got["voters"], got["dropped"]), ([("c02", 1)], 2, 1))
        self.assertEqual(got["left_out"], [{"name": "c01", "lane": "rust", "why": "its voters hold too little now"}])
        said = "\n".join(self.reg.db.iterdump())
        self.assertNotIn("stays", said)                                                     # no wallet is left anywhere
        self.assertNotIn("'gone'", said)

    def test_many_closers_count_once(self):
        self.vote("w", "c03")
        self.over()
        others = [self.open(Registry(self.path)) for _ in range(4)]
        got, no = [], []

        def go(h):
            try:
                got.append(h.close())
            except (No, sqlite3.OperationalError) as e:
                no.append(e)
        some = [threading.Thread(target=go, args=(h,)) for h in others]
        [t.start() for t in some]
        [t.join() for t in some]
        self.assertEqual((len(got), len(no)), (1, 3))
        self.assertEqual((self.h._rows("SELECT COUNT(*) FROM picks")[0][0], self.h.round), (1, 2))
        [h.reg.db.close() for h in others]

    def test_a_count_that_was_cut_off_is_taken_over_later(self):
        self.vote("w", "c03")
        self.over()
        self.assertTrue(self.h.rounds.take())
        self.assertFalse(self.h.rounds.take())
        self.now += rounds.LEASE + 1
        self.assertEqual(len(self.open().close()["picks"]), 1)

    def test_nothing_is_half_done(self):
        self.vote("w", "c03")
        self.over()
        self.reg.db.execute("INSERT INTO rounds (id, zone, rules, status) VALUES (2, 'UTC', '', 'open')")          # opening the next round will fail
        self.reg.db.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.h.close()
        self.assertEqual((self.h.round, self.h._rows("SELECT COUNT(*) FROM picks"), self.h._rows("SELECT COUNT(*) FROM votes"), self.h.rounds.now()["status"]), (1, [(0,)], [(1,)], "delayed"))

    def test_no_votes_after_the_deadline(self):
        self.over()
        self.reg.db.execute("DELETE FROM votes")
        from scanner.holders import OPEN
        n = self.reg.db.execute(f"INSERT OR IGNORE INTO votes SELECT ?,?,?,? WHERE {OPEN}", (1, "w", "c01", self.now, 1, self.now)).rowcount
        self.assertEqual(n, 0)

    def test_old_picks_are_kept_when_the_tables_change(self):
        reg = Registry(":memory:")
        self.addCleanup(reg.db.close)
        reg.db.executescript("CREATE TABLE picks (round INTEGER, crate TEXT, version TEXT, votes INTEGER, at REAL, PRIMARY KEY (round, crate)); INSERT INTO picks VALUES (3, 'x', '1.0', 4, 5.0)")
        reg.set_meta("holder_round", 4)
        r = Rounds(reg, Schedule(), lambda: self.now)
        self.assertEqual((r.number, r.one(3)["picks"][0]["name"], r.one(3)["voters"], r.one(3)["opens_at"]), (4, "x", None, None))
        self.assertIn("not recorded", r.one(3)["reason"])

    def test_a_dry_run_changes_nothing_and_names_nobody(self):
        self.vote("wallet-one", "c05")
        before = list(self.reg.db.iterdump())
        got = self.h.preview()
        self.assertEqual(got["picks"], [{"crate": "c05", "version": "1.0.0", "votes": 1}])
        self.assertNotIn("wallet-one", json.dumps(got))
        self.assertEqual(before, list(self.reg.db.iterdump()))

    def test_other_files_never_answer_a_pick(self):
        self.vote("w", "c05")
        self.over()
        self.h.close()
        r = {"crate": "c05", "version": "1.0.0", "group": "verified", "compiler": "passed", "sha256": "0" * 64}
        self.h.rounds.answer(r, "one")
        self.h.rounds.answer({**r, "version": "1.0.1", "sha256": "f" * 64}, "two")
        self.assertEqual([(p["state"], len(p["runs"])) for p in self.h.rounds.one(1)["picks"]], [("queued", 1)])
        self.h.rounds.answer({**r, "sha256": "f" * 64}, "three")
        self.assertEqual(self.h.rounds.queue(), [])


class Back(unittest.TestCase):
    def test_to_the_program_before_and_forward_again(self):
        import sqlite3
        from scanner import rounds
        with tempfile.TemporaryDirectory() as t:
            reg = Registry(f"{t}/a.db")
            Rounds(reg)
            reg.db.executescript("CREATE TABLE IF NOT EXISTS votes (round INTEGER, wallet TEXT, crate TEXT, at REAL, PRIMARY KEY (round, wallet, crate));")
            add = "INSERT INTO picks (round, crate, version, votes, at, place, sha256, state) VALUES (1, ?, '1.0.0', 2, 5, 1, 'ff', 'verified')"
            reg.db.executemany(add, [("alpha",), ("python:beta",)])
            reg.db.execute("INSERT INTO votes VALUES (1, 'w', 'python:beta', 1)")
            reg.db.commit()
            db = sqlite3.connect(f"{t}/a.db", isolation_level=None)
            with self.assertRaises(ValueError):                            # the old program would count that vote as one for a Rust package
                rounds.back(db)
            db.execute("DELETE FROM votes")
            rounds.back(db)
            with self.assertRaises(ValueError):
                rounds.back(db)
            db.execute("INSERT INTO picks VALUES (?,?,?,?,?)", (2, "gamma", "1.0.0", 1, 9))         # as the old program does it
            self.assertEqual(db.execute("SELECT crate FROM picks ORDER BY crate").fetchall(), [("alpha",), ("gamma",)])
            db.close()
            reg.set_meta("holder_round", 3)
            Rounds(reg)
            self.assertEqual(reg.db.execute("SELECT id, status FROM rounds ORDER BY id").fetchall(), [(1, "closed"), (2, "closed"), (3, "open")])
            self.assertEqual(reg.db.execute("SELECT crate, sha256, state FROM picks ORDER BY crate").fetchall(), [("alpha", "ff", "verified"), ("gamma", None, "queued"), ("python:beta", "ff", "verified")])
            reg.db.close()


if __name__ == "__main__":
    unittest.main()
