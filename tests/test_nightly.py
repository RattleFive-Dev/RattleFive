"""The nightly run: what the site hands out, what it takes back, the holders' count, and the files in between. Nothing here uses the network."""
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nightly import collect, plan, reach  # noqa: E402
from reach.proved import Proved  # noqa: E402
from reach.store import Store  # noqa: E402
from scanner import nightly  # noqa: E402
from scanner.book import Book  # noqa: E402
from scanner.holders import Holders, No  # noqa: E402
from scanner.registry import Registry  # noqa: E402
from tests.test_book import row  # noqa: E402

NIGHT = 1_800_000_000 - 1_800_000_000 % 86400
lines = lambda rows: "".join(json.dumps(r) + "\n" for r in rows).encode()


class Base(unittest.TestCase):
    def setUp(self):
        self.now, self.repo, self.told = NIGHT, {}, []
        self.reg = Registry(":memory:")
        self.addCleanup(self.reg.db.close)
        for i, name in enumerate(("alpha", "beta", "gamma", "delta")):
            self.reg.save(row(f"a/{name}", crate=name, downloads=1000 - i))
        self.start()

    def start(self):
        self.book = Book(self.reg)
        self.store = Store(self.reg, Proved(tempfile.mkdtemp()))
        self.holders = Holders(self.reg, self.book, balance=lambda w: self.held(w), clock=lambda: self.now)
        self.holders.rounds.fingerprint = lambda c, v: None
        worker = mock.Mock()
        worker.log = lambda text, *a: self.told.append(text)
        self.night = nightly.Nightly(self.reg, self.book, self.store, self.holders, worker, "c" * 40, read=self.read, clock=lambda: self.now, sleep=lambda s: None)

    held = staticmethod(lambda w: 20_000)

    def test_the_numbers_come_along(self):
        body = (pathlib.Path(__file__).parent.parent / "evidence/counts.json").read_bytes()
        self.repo[nightly.INDEX] = b""
        self.night.look()                                                  # there's no such file yet, which is fine
        self.assertIsNone(self.reg.get_meta("counts"))
        for bad in (b"{", b"[]", body.replace(b"Python packages, by Quixote", b"<img>"), body.replace(b'"attempts": ', b'"attempts": -')):
            self.repo["evidence/counts.json"] = bad
            self.night.look()
            self.assertIsNone(self.reg.get_meta("counts"))
        self.repo["evidence/counts.json"] = body
        self.night.look()
        self.assertEqual(self.reg.get_meta("counts"), json.loads(body)["counts"])

    def read(self, path):
        if path not in self.repo:
            raise urllib.error.HTTPError(path, 404, "no", {}, None)
        return self.repo[path]

    def put(self, path, rows, sha=None):
        self.repo[path] = lines(rows)
        self.repo[nightly.INDEX] = self.repo.get(nightly.INDEX, b"") + f"{path} {sha or hashlib.sha256(self.repo[path]).hexdigest()}\n".encode()

    def result(self, name):
        return self.book.records[self.book.known("crate", name)[0]]["result"]

    def crate(self, name, group, compiler="passed", **more):
        return {"crate": name, "version": self.book.records[self.book.known("crate", name)[0]]["version"], "group": group, "compiler": compiler, "error": "", "features": [], "left_out": [], "seconds": 2.0, **more}

    def package(self, name, version="2.0", result="closed", downloads=5):
        self.store.save("python", {"name": name, "version": version}, {"result": result, "gained": [], "reach": {}, "needs": [], "lines": 1}, downloads, 1)


class SiteTests(Base):
    def test_before_the_first_night(self):
        self.night.look()
        self.assertEqual([n for n, _ in self.night.work()["rust"]], ["alpha", "beta", "gamma", "delta"])

    def test_results_come_in_once_and_only_what_passed_counts(self):
        self.put("evidence/nightly/2026-12-30.jsonl", [self.crate("alpha", "verified"), self.crate("beta", "turned down", "refused", error="error: no"), self.crate("gamma", "partial", left_out=["std"]), self.crate("delta", "needs more", "refused")])
        self.night.look()
        self.assertEqual([self.result(n) for n in ("alpha", "beta", "gamma", "delta")], ["verified", "turned_down", "passed", "waiting"])
        self.night.look()
        self.assertEqual(self.reg.db.execute("SELECT COUNT(*) FROM proofs").fetchone()[0], 3)
        self.now += 100
        self.assertEqual(self.night.work()["rust"], [])                     # delta had no clear answer, so it isn't sent again
        self.start()                                                        # and that outlives a restart
        self.assertEqual(self.night.work()["rust"], [])

    def test_a_result_that_does_not_add_up_changes_nothing(self):
        self.put("evidence/nightly/2026-12-30.jsonl", [self.crate("alpha", "verified", "refused"), {**self.crate("beta", "verified"), "version": "9.9.9"}, self.crate("gamma", "splendid")])
        self.night.look()
        self.assertEqual({self.result(n) for n in ("alpha", "beta", "gamma")}, {"waiting"})

    def test_a_file_has_to_match_its_hash_and_its_place(self):
        self.put("evidence/nightly/2026-12-30.jsonl", [self.crate("alpha", "verified")], sha="0" * 64)
        with self.assertRaises(ValueError):
            self.night.look()
        self.repo.clear()
        self.put("evidence/../other/2026-12-30.jsonl", [self.crate("alpha", "verified")])
        self.night.look()
        self.assertEqual(self.result("alpha"), "waiting")

    def test_a_new_release_is_proved_again(self):
        for name, result, n in (("one", "closed", 5), ("two", "reaches", 90), ("three", "closed", 50), ("bad", "flagged", 99)):
            self.package(name, result=result, downloads=n)
        both = dict(prover=True, checker=True)
        self.assertEqual(self.store.to_prove("python", 9), [["three", "2.0"], ["one", "2.0"], ["two", "2.0"]])
        self.put("quixote/results/2026-12-30.jsonl", [{"name": "one", "version": "2.0", "proved": True, **both}, {"name": "two", "version": "2.0", "proved": True, "prover": True, "checker": False}])
        self.night.look()
        self.assertEqual(self.store.one("python", "one")["proved"], {"by": "Quixote", "on": "2026-12-30"})
        self.assertIsNone(self.store.one("python", "two")["proved"])        # its two programs didn't agree
        self.assertEqual(self.store.to_prove("python", 9), [["three", "2.0"]])
        self.package("one", "2.1", downloads=1)
        self.assertIsNone(self.store.one("python", "one")["proved"])
        self.assertEqual(self.store.to_prove("python", 9), [["one", "2.1"], ["three", "2.0"]])
        self.start()
        self.assertEqual(self.store.to_prove("python", 9), [["one", "2.1"], ["three", "2.0"]])

    def vote(self, wallet, crate):
        self.reg.db.execute("INSERT INTO votes VALUES (?,?,?,?)", (self.holders.round, wallet, crate, self.now))

    def over(self):
        self.now = self.holders.rounds.now()["closes_at"]

    def test_a_round_is_counted_once_after_its_deadline(self):
        self.vote("w1", "delta")
        self.night.count()
        self.assertEqual(self.holders.round, 1)
        self.over()
        self.night.count()
        self.night.count()
        self.assertEqual(self.holders.round, 2)
        self.assertEqual(self.night.work()["rust"][0], ["delta", "1.0.0"])          # what holders picked goes first
        self.assertEqual(self.night.status()["picks_waiting"], 1)

    def test_a_balance_that_cannot_be_read(self):
        self.vote("w1", "beta")
        self.over()
        self.held = mock.Mock(side_effect=OSError("down"))
        with self.assertRaises(No):
            self.night.count()
        self.assertEqual(self.holders.round, 1)
        self.held = lambda w: 20_000
        self.night.count()
        self.assertEqual(self.holders.round, 2)

    def test_a_pick_keeps_its_version_and_its_answer(self):
        self.vote("w1", "delta")
        self.over()
        self.night.count()
        self.reg.save(row("a/delta", crate="delta", version="2.0.0", downloads=5))         # a newer release comes out before the night
        self.book.update("a/delta")
        self.now += 100
        self.assertEqual(self.night.work()["rust"][0], ["delta", "1.0.0"])
        bad = {**self.crate("delta", "no answer", "error"), "version": "1.0.0"}
        self.put("evidence/nightly/2026-12-30.jsonl", [bad])
        self.night.look()
        self.assertEqual(self.holders.rounds.one(1)["picks"][0]["state"], "queued")        # no answer isn't an answer
        self.put("evidence/nightly/2026-12-31.jsonl", [{**bad, "group": "verified", "compiler": "passed", "sha256": "a" * 64}])
        self.night.look()
        p = self.holders.rounds.one(1)["picks"][0]
        self.assertEqual((p["version"], p["state"], [r["answer"] for r in p["runs"]]), ("1.0.0", "verified", ["no answer", "verified"]))
        self.assertEqual(self.result("delta"), "waiting")                                  # 2.0.0 gets nothing from it
        self.assertEqual(self.book.other_releases("delta")[0]["result"], "verified")
        self.reg.set_meta("nightly_done", [])                                              # the same files again change nothing
        self.night.look()
        self.assertEqual(len(self.holders.rounds.one(1)["picks"][0]["runs"]), 2)

    def test_status_tells_late_from_idle(self):
        self.assertEqual(self.night.status()["delay"], "")
        self.reg.set_meta("nightly_took", self.now - 31 * 3600)
        self.assertIn("more than a day", self.night.status()["delay"])
        self.assertGreater(self.night.status()["next_run"], self.now)


class JobTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.at = pathlib.Path(t.name)

    def test_the_plan_takes_only_real_names(self):
        work = {"rust": [["a-b", "1.0.0"], ["x; rm -rf /", "1"], ["gone", "1.0.0"], ["../x", "1"], ["c", "1 2"], [1, 2]], "python": [["ok", "1.0"], ["--flag", "1"]], "javascript": [["@s/pkg", "1.0.0-beta.1"], ["@s/../x", "1"]]}
        with mock.patch.object(plan, "ask", lambda: work), mock.patch.object(plan, "published", lambda c, v: None if c == "gone" else "f" * 64), mock.patch("builtins.print") as said:
            plan.main(self.at)
        got = lambda n: [json.loads(x) for x in open(self.at / f"{n}.jsonl", encoding="utf-8")]
        self.assertEqual(got("crates"), [{"crate": "a-b", "version": "1.0.0", "sha256": "f" * 64, "limit": 90}])
        self.assertEqual((got("gone"), got("javascript")), ([{"crate": "gone", "version": "1.0.0"}], [{"name": "@s/pkg", "version": "1.0.0-beta.1"}]))
        self.assertEqual(got("python"), [{"name": "ok", "version": "1.0"}])
        self.assertEqual(said.call_args[0][0], "[0]")
        self.assertEqual([plan.machines(n) for n in (0, 1, 100, 101, 9999)], [0, 1, 1, 2, 16])

    def test_a_machine_whose_setup_failed_does_not_count(self):
        (self.at / "plan").mkdir()
        good, lost, bad = ({"crate": c, "version": "1.0.0", "sha256": "f" * 64, "status": s, "errors": e, "goals": ["g"], "features": [], "seconds": 1} for c, s, e in (("good", "open_goals", ["error: x"]), ("lost", "error", ["download failed: x"]), ("bad", "refused", ["no"])))
        (self.at / "plan/crates.jsonl").write_bytes(lines([good, lost, bad]))
        (self.at / "plan/gone.jsonl").write_bytes(lines([{"crate": "gone", "version": "1.0.0"}]))
        for i, (rows, said) in enumerate((([good, lost], "INFO: Build completed successfully"), ([bad], "ERROR"))):
            (self.at / f"parts/crates-{i}/logs").mkdir(parents=True)
            (self.at / f"parts/crates-{i}/logs/_setup.log").write_text(said)
            (self.at / f"parts/crates-{i}/results.jsonl").write_bytes(lines(rows))
        seen = lambda _, folder, out: pathlib.Path(out).write_bytes(lines([{"crate": r["crate"], "version": r["version"], "group": "turned down"} for p in pathlib.Path(folder).iterdir() for r in map(json.loads, open(p / "results.jsonl"))]))
        with mock.patch("compiler.sort_results.main", seen), mock.patch("builtins.print"):
            collect.sort(self.at / "plan", self.at / "parts", self.at / "out")
        rows = [json.loads(x) for x in open(self.at / "out/rust.jsonl")]
        self.assertEqual([(r["crate"], r["group"], r.get("goals")) for r in rows], [("good", "turned down", ["g"]), ("gone", "no answer", None)])

    def test_what_is_placed_is_what_the_site_reads(self):
        out = self.at / "out"
        out.mkdir()
        (out / "rust.jsonl").write_bytes(lines([{"crate": "a", "version": "1", "group": "verified"}]))
        (out / "python.jsonl").write_bytes(lines([{"name": "é", "version": "1", "proved": False}]))
        (out / "javascript.jsonl").write_bytes(b"")
        with mock.patch("builtins.print"):
            first, second = collect.place(out, "2026-12-30", self.at), collect.place(out, "2026-12-30", self.at)
        self.assertEqual((first, second), (["evidence/nightly/2026-12-30.jsonl", "quixote/results/2026-12-30.jsonl"], ["evidence/nightly/2026-12-30-2.jsonl", "quixote/results/2026-12-30-2.jsonl"]))
        for line in (self.at / nightly.INDEX).read_text().splitlines():
            m = nightly.LINE.fullmatch(line)
            self.assertEqual(hashlib.sha256((self.at / m[1]).read_bytes()).hexdigest(), m[4])
            self.assertEqual(m[3], "2026-12-30")
        self.assertEqual(len(Proved(self.at).tried), 1)

    def test_a_package_that_takes_too_long_or_loses_its_connection(self):
        with mock.patch.object(reach, "SECONDS", 0.01):
            self.assertIn("took longer", reach.alone("python", {"name": "x", "version": "1"}, float("inf"))["stops"][0])
        lost = mock.Mock(returncode=3, communicate=lambda timeout=None: (b"", b""))
        with mock.patch.object(reach.subprocess, "Popen", return_value=lost):
            self.assertIsNone(reach.alone("python", {"name": "x", "version": "1"}, float("inf")))
        self.assertIsNone(reach.alone("python", {"name": "x", "version": "1"}, 0))


if __name__ == "__main__":
    unittest.main()
