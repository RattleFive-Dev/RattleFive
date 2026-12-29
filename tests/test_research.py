import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

from history import counts
from research import bench, jobs, report
from review import again

LOG = {"kind": "linked", "name": "tabwriter", "version": "1.3.0"}
SAY = lambda code: [sys.executable, "-c", code]


class Jobs(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.now, self.file = 1_800_000_000.0, pathlib.Path(t.name) / "jobs.db"
        self.j = jobs.Jobs(self.file, lambda: self.now)

    def one(self, key):
        return next(r for r in self.j.all() if r["id"] == key)

    def test_the_same_inputs_are_the_same_job(self):
        self.assertEqual(self.j.add("atlas", LOG), self.j.add("atlas", dict(reversed(LOG.items()))))
        self.assertEqual(len(self.j.all()), 1)

    def test_what_a_job_takes(self):
        for role, inputs in (("atlas", {**LOG, "more": "x"}), ("atlas", {**LOG, "name": "../../etc"}), ("atlas", {**LOG, "name": "a b"}), ("atlas", {**LOG, "kind": "x"}), ("atlas", {**LOG, "version": 1}), ("atlas", None),
                             ("wizard", {}), ("mnemosyne", {"when": "2026-13"}), ("mnemosyne", {"when": "2099-01"}), ("mnemosyne", {"when": "2099"})):
            with self.assertRaises(jobs.Refused):
                self.j.add(role, inputs)
        for seconds in (0, 99999):
            with self.assertRaises(jobs.Refused):
                self.j.add("atlas", LOG, seconds)

    def test_a_role_that_nobody_fills(self):
        key = self.j.add("euclid", {"name": "log", "version": "0.4.29"})
        self.assertEqual((self.one(key)["status"], self.one(key)["reason"]), ("unavailable", jobs.WHY["nobody"]))
        self.assertIsNone(self.j.take("a", True))
        self.assertFalse(self.j.notebook()["roles"]["euclid"])

    def test_the_network_is_off_unless_allowed(self):
        self.j.add("socrates", {"tool": "quixote", "name": "base58", "version": "2.2.0"})
        self.assertIsNone(self.j.take("a"))
        self.assertEqual(self.j.take("a", True)["role"], "socrates")

    def test_one_that_went_quiet_is_taken_over_three_times_at_most(self):
        key = self.j.add("atlas", LOG)
        for n in range(1, 4):
            self.assertEqual(self.j.take(f"w{n}")["tries"], n)
            self.assertIsNone(self.j.take("other"))                       # it's taken
            self.now += jobs.LEASE + 1
            self.assertEqual(jobs.Jobs(self.file, lambda: self.now).all()[0]["status"], "running")      # a restart changes nothing
        self.assertIsNone(self.j.take("w4"))
        self.assertEqual((self.one(key)["status"], self.one(key)["reason"]), ("failed", jobs.WHY["tries"]))
        self.assertFalse(self.j.end(key, "w1", {"late": True}))           # an old holder can't write any more

    def test_a_beat_keeps_it_and_cancelling_ends_it(self):
        key = self.j.add("atlas", LOG)
        self.j.take("a")
        for _ in range(5):
            self.now += jobs.LEASE - 1
            self.assertTrue(self.j.beat(key, "a"))
        self.assertTrue(self.j.cancel(key))
        self.assertFalse(self.j.beat(key, "a"))
        self.assertFalse(self.j.end(key, "a", {}))
        self.assertFalse(self.j.cancel(key))

    def test_nobody_vouches_for_their_own_work(self):
        self.assertEqual([r for r, end in jobs.ROLES.items() if end == "checked"], ["socrates"])
        j = jobs.Jobs(self.file, lambda: self.now, can=set(jobs.ROLES))
        key = j.add("davinci", {"crate": "log", "version": "0.4.29", "sha256": "0" * 64})
        j.take("a")
        j.end(key, "a", {"status": "checked", "proved": True})            # whatever it says about itself
        self.assertEqual(self.one(key)["status"], "proposed")

    def run_one(self, code, seconds=20):
        key = self.j.add("atlas", LOG, seconds)
        j = jobs.Jobs(self.file)                                          # the real clock
        jobs.work(j, j.take("a"), "a", SAY(code))
        return self.one(key)

    def test_how_a_job_can_end(self):
        self.assertEqual(self.run_one("import sys; print(sys.stdin.read())")["artifact"], LOG)

    def test_too_slow(self):
        r = self.run_one("import time; time.sleep(30)", 1)
        self.assertEqual((r["status"], r["reason"]), ("failed", jobs.WHY["time"]))
        self.assertLess(r["spent"], 10)

    def test_too_much(self):
        self.assertEqual(self.run_one("print('x' * (3 << 20))")["reason"], jobs.WHY["large"])

    def test_one_that_breaks_comes_up_again_and_says_nothing_of_its_own(self):
        r = self.run_one("import sys; sys.stderr.write('secret'); sys.exit(1)")
        self.assertEqual(r["status"], "waiting")
        self.assertNotIn("secret", json.dumps(self.j.notebook()))

    def test_no_secrets_reach_it(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t0ken"}):
            r = self.run_one("import os, json; print(json.dumps({'has': 'GITHUB_TOKEN' in os.environ}))")
        self.assertEqual(r["artifact"], {"has": False})

    def test_atlas_on_our_own_results(self):
        got = jobs.atlas(LOG)
        self.assertEqual((len(got["found"]), got["same_files"]), (2, True))


class Counts(unittest.TestCase):
    def test_the_figures_that_were_published(self):
        """evidence/COUNTS.md explains these. They have to go on adding up."""
        days = counts.by_day()
        self.assertEqual(days["2026-12-23"]["versions_passed"], 8652)
        until = [r for r in counts.rows("rattle") if r[3] <= "2026-12-23"]
        self.assertEqual(len({r[0] for r in until if r[2]}), days["2026-12-23"]["packages_passed"])
        text = (counts.HERE / "evidence/COUNTS.md").read_text("utf-8")
        for n in ("6,750", "8,652", "8,370"):
            self.assertIn(n, text)

    def test_the_file_and_the_readme_are_up_to_date(self):
        now = counts.count()
        self.assertEqual(json.loads((counts.HERE / "evidence/counts.json").read_text("utf-8")), {"counts": now, "rust_by_day": counts.by_day()})
        self.assertIn(counts.block(now), (counts.HERE / "README.md").read_text("utf-8"))

    def test_reports(self):
        self.assertIn("| Rust crates, each checked by itself |", report.month("2026-12"))
        self.assertIn("Nothing was checked.", report.month("2020-01"))
        files = report.year("2026")["files"]
        self.assertIn("evidence/rattle-2026-12-22.jsonl", [f["file"] for f in files])
        self.assertEqual(sum(f["lines"] for f in files if f["file"] == "evidence/rattle-2026-12-22.jsonl"), 400)

    def test_comparing_a_result_with_the_published_one(self):
        old, _ = again.recorded("quixote", "base58", "2.2.0")
        self.assertTrue(old["proved"])
        self.assertEqual(again.compare(old, dict(old)), {})
        self.assertEqual(again.compare(old, {**old, "checker": False}), {"checker": [True, False]})
        self.assertEqual(again.recorded("quixote", "nothing-like-this", "1"), (None, None))


class Bench(unittest.TestCase):
    SALT, HASH = "s" * 32, "a" * 64

    def test_scores(self):
        tasks = [{"id": str(i), "family": "lists" if i < 5 else "numbers", "question": f"q{i}"} for i in range(7)]
        sealed = bench.seal("one", tasks, 60, "c" * 40, self.SALT)
        r = lambda i, ok=True, **m: {"task": str(i), "answer_sha256": self.HASH, "checker": "x", "passed": ok, **m}
        answers = [{"task": "0", "seconds": 5, "first": r(0), "second": r(0)}, {"task": "1", "seconds": 5, "first": r(1), "second": r(1, answer_sha256="b" * 64)}, {"task": "2", "seconds": 61, "first": r(2), "second": r(2)},
                   {"task": "3", "seconds": 5, "first": r(3, False), "second": r(3, False)}, {"task": "4", "seconds": 5, "first": r(9), "second": r(9)}, {"task": "5", "seconds": 5, "first": r(5)}]
        got = bench.score(sealed, tasks, self.SALT, answers)
        self.assertEqual({k: got["families"]["lists"][k] for k in ("solved", "unknown", "invalid")}, {"solved": 1, "unknown": 2, "invalid": 2})
        self.assertEqual(got["families"]["numbers"]["unknown"], 2)
        self.assertEqual([x["reason"] for x in got["not_solved"]], ["the second run differed", "ran out of time", "the checker said no", "changed the exercise", "gave no answer", "gave no answer"])
        with self.assertRaises(ValueError):
            bench.score(sealed, [{**tasks[0], "question": "easier"}, *tasks[1:]], self.SALT, answers)

    def test_offers_of_time_are_off_and_bounded(self):
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.dict(os.environ, {"RATTLE5_FEATURES": "all"}), self.assertRaises(bench.Off):
                bench.Pledges(f"{t}/p.db", ["a"])
            with mock.patch.dict(os.environ, {"RATTLE5_FEATURES": "all sponsorship"}):
                p = bench.Pledges(f"{t}/p.db", ["a"])
            for task, minutes in (("b", 5), ("a", 0), ("a", 601), ("a", 1.5), ("a", True)):
                with self.assertRaises(ValueError):
                    p.offer(task, minutes)
            one, two = p.offer("a", 10), p.offer("a", 20)
            self.assertTrue(p.use(one, 4))
            self.assertFalse(p.use(one, 7))
            self.assertTrue(p.use(one, 6))
            self.assertFalse(p.cancel(one))                               # used up
            self.assertTrue(p.cancel(two))
            self.assertFalse(p.use(two, 1))
            self.assertEqual(p.totals(), {"a": {"offers": 2, "minutes_offered": 30, "minutes_used": 10.0, "minutes_left": 0}})


if __name__ == "__main__":
    unittest.main()
