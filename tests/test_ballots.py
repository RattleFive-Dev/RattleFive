"""The ballots besides Rust packages, what the night brings back for them, and the projects that holders propose and choose."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402
from nightly import plan  # noqa: E402
from reach.store import Store  # noqa: E402
from scanner import ballots, projects  # noqa: E402
from scanner.ballots import parse  # noqa: E402
from scanner.holders import Holders  # noqa: E402
from scanner.nightly import LINE, Nightly  # noqa: E402
from scanner.projects import Projects  # noqa: E402
from tests.test_holders import Base  # noqa: E402

ALL = "linked:2 repaired:1 python:2 javascript:1 project:1"
GOOD = {"title": "Look at the parsers", "kind": "research", "summary": "Read every parser that people use.", "done": "A report that anyone can read.", "goal": 5, "unit": "SOL"}


class Side(Base):
    def setUp(self):
        super().setUp()
        self.store = Store(self.reg)
        for lang, name in (("python", "Pack_age"), ("python", "idna-x"), ("python", "bad"), ("javascript", "@a/b")):
            self.store.save(lang, {"name": name, "version": "2.0"}, {"result": "flagged" if name == "bad" else "closed", "gained": []}, 9, 1)
        self.projects = Projects(self.reg, clock=lambda: self.now)
        self.reg.db.execute("DELETE FROM rounds")                     # so that the first round opens with the ballots
        with mock.patch.dict(os.environ, {"RATTLE5_BALLOTS": ALL}):
            self.h = Holders(self.reg, self.book, balance=self.balance, clock=lambda: self.now, store=self.store, projects=self.projects)
        self.h.rounds.fingerprint = lambda c, v: "a" * 64

    def everything(self):
        """One vote on each ballot, by two wallets."""
        self.h.tried.add(("two", self.book.records["a/two"]["version"]))
        id = self.projects.add(GOOD)
        self.reg.db.execute("INSERT INTO prechecks (full_name, version, tier, detail, checked_at) VALUES ('a/three', ?, 'blocked', '{}', 0)", (self.book.records["a/three"]["version"],))
        self.reg.db.execute("INSERT INTO repairs VALUES ('a/three', ?, 1, 2, 'likely', '{}', 'x', 0)", (self.book.records["a/three"]["version"],))
        self.reg.changed("a/three")
        _, a = self.enter()
        _, b = self.enter()
        for c, key in ((a, "one"), (a, "linked:two"), (a, "repaired:three"), (b, "python:pack-age"), (b, "javascript:@a/b"), (b, "project:" + id)):
            self.h.vote(c, key, True)
        return a, id


class Ballots(Side):
    def test_the_setting(self):
        self.assertEqual(parse("", 20), {"rust": 20})
        self.assertEqual(parse("python:5 nonsense linked:0 rust:99 project:1", 20), {"rust": 20, "python": 5, "project": 1})

    def test_an_open_round_gains_nothing(self):
        with mock.patch.dict(os.environ, {"RATTLE5_BALLOTS": "python:9"}):
            again = Holders(self.reg, self.book, balance=self.balance, clock=lambda: self.now, store=self.store, projects=self.projects)
        self.assertEqual(list(again.open_ballots()), ["rust", "linked", "repaired", "python", "javascript", "project"])

    def test_off_unless_it_is_turned_on(self):
        plain = Holders(self.reg, self.book, balance=self.balance, clock=lambda: self.now, store=self.store)
        self.reg.db.execute("UPDATE rounds SET ballots=''")
        _, c = self.enter()
        self.refused(409, self.h.vote, c, "python:idna-x", True)
        self.refused(409, plain.find, "idna", "python")
        self.assertEqual(plain.show("")["ballots"], [{"lane": "rust", "top": 20}])

    def test_three_votes_for_all_of_them_together(self):
        a, _ = self.everything()
        self.assertIn("all 3 votes", self.refused(409, self.h.vote, a, "python:idna-x", True))
        self.assertEqual(self.h.show(a)["me"]["left"], 0)

    def test_only_what_fits_a_ballot(self):
        _, c = self.enter()
        for key, status in (("python:bad", 409), ("python:nothing", 404), ("linked:one", 409), ("repaired:one", 409), ("project:x", 404), ("linked:nothing", 404)):
            self.refused(status, self.h.vote, c, key, True)

    def test_a_round_picks_for_each_and_the_night_answers(self):
        _, id = self.everything()
        self.over()
        self.h.close()
        got = {(p["lane"], p["name"]): p for p in self.h.rounds.one(1)["picks"]}
        self.assertEqual({k: p["place"] for k, p in got.items()}, {("rust", "one"): 1, ("linked", "two"): 1, ("repaired", "three"): 1, ("python", "Pack_age"): 1, ("javascript", "@a/b"): 1, ("project", id): 1})
        self.assertEqual(got["project", id]["state"], "chosen")
        self.assertEqual(self.projects.one(id)["state"], "chosen")
        self.assertEqual(self.projects.one(id)["rounds"], [1])
        v = self.book.records["a/two"]["version"]
        self.assertEqual([self.h.rounds.queue(x) for x in ("rust", "linked", "python")], [[("one", self.book.records["a/one"]["version"])], [("two", v)], [("Pack_age", "2.0")]])
        files, logged = {}, []
        n = Nightly(self.reg, self.book, self.store, self.h, SimpleNamespace(log=lambda *a: logged.append(a[0])), "c", read=lambda p: files[p], clock=lambda: self.now, sleep=lambda s: None)
        work = n.work()
        self.assertEqual((work["linked"], work["python"][0], work["repaired"][0][0]), ([["two", v]], ["Pack_age", "2.0"], "three"))
        import hashlib
        files["evidence/linked/2027-01-20.jsonl"] = json.dumps({"crate": "two", "version": v, "group": "verified", "compiler": "passed", "sha256": "a" * 64, "needs": ["x 1.0.0"]}).encode()
        files["quixote/results/2027-01-20.jsonl"] = json.dumps({"name": "Pack_age", "version": "2.0", "proved": True, "prover": True, "checker": True, "sha256": "b" * 64}).encode()
        files["evidence/nightly/index.txt"] = "".join(f"{p} {hashlib.sha256(d).hexdigest()}\n" for p, d in list(files.items())).encode()
        n.look()
        state = {p["lane"]: p["state"] for p in self.h.rounds.one(1)["picks"]}
        self.assertEqual((state["linked"], state["python"], state["rust"]), ("verified", "proved", "queued"))
        self.assertEqual(self.book.records["a/two"]["result"], "waiting")               # a linked pass isn't a verified crate
        self.assertEqual(self.h.ballots.of("two")[0]["needs"], ["x 1.0.0"])
        self.assertFalse(self.h.ballots.waits("linked:two"))
        self.assertTrue(LINE.fullmatch("evidence/repaired/2027-01-20-2.jsonl " + "0" * 64))

    def test_the_plan_for_the_machines(self):
        class P:
            def together(self, c, v):
                if c == "no":
                    raise plan.NotPortable("needs a macro")
                return [{"crate": "x", "version": "1.0.0", "sha256": "0"}]
        rows, stopped = plan.sides({"linked": [["yes", "1.0.0"], ["no", "1.0.0"]], "repaired": [["fix", "1.0.0"]]}, checksum=lambda c, v: "s", planner=P())
        self.assertEqual([(r["crate"], r["tag"], bool(r.get("with")), bool(r.get("repaired"))) for r in rows], [("fix", "-repaired", False, True), ("yes", "-linked", True, False)])
        self.assertEqual(stopped["linked"][0]["group"], "needs more")


class Funding(Side):
    def test_a_proposal_is_read_before_it_shows(self):
        w, _ = self.enter()
        self.assertIsNone(self.projects.propose(w.address, GOOD))
        self.assertEqual(self.projects.all(), [])
        id = self.projects.all(projects.STATES)[0]["id"]
        self.projects.move(id, "open")
        self.assertEqual(self.projects.all()[0]["title"], GOOD["title"])
        self.assertNotIn(w.address, json.dumps(self.reg.db.execute("SELECT * FROM projects").fetchall()))

    def test_what_is_refused(self):
        w, _ = self.enter()
        for bad in ({"title": "short"}, {"summary": "Send it to https://example.com now"}, {"done": "Pay " + w.address + " please"}, {"goal": 0}, {"goal": float("nan")}, {"goal": True}, {"unit": "USD"}, {"kind": "party"}, {"title": 5}, {"goal": 1e12}):
            self.assertIsInstance(self.projects.propose("w", {**GOOD, **bad}), str, bad)
        self.assertEqual([self.projects.propose("w", GOOD) is None for _ in range(3)], [True, True, False])

    def test_no_address_and_no_amount_until_payments_are_on(self):
        w, _ = self.enter()
        id = self.projects.add(GOOD)
        with self.assertRaises(ValueError):
            self.projects.set_pool(id, w.address)
        with mock.patch.dict(os.environ, {"RATTLE5_PAYMENTS": "on"}):
            with self.assertRaises(ValueError):
                self.projects.move(id, "funding")
            self.projects.set_pool(id, w.address)
            self.projects.move(id, "funding")
            self.projects.balance = lambda a, u: 2.5
            self.projects.look()
            p = self.projects.all()[0]
            self.assertEqual((p["pool"], p["held"]), (w.address, 2.5))
            self.now += 10_000
            self.projects.balance = mock.Mock(side_effect=OSError)
            self.projects.look()
            self.assertEqual(self.projects.all()[0]["held"], 2.5)
        p = self.projects.all()[0]
        self.assertEqual((p["pool"], p["held"]), (None, None))
        self.assertNotIn(w.address, json.dumps(self.h.funding()))

    def test_nothing_here_can_make_a_payment(self):
        for f in ("scanner/projects.py", "web/holders.js"):
            text = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f), encoding="utf-8").read()
            for word in ("signTransaction", "sendTransaction", "signAndSend", "signAllTransactions", "secret_key", "secretKey"):
                self.assertNotIn(word, text)

    def test_the_pages(self):
        for on, status in ((set(), 404), ({"funding"}, 200)):
            past = SimpleNamespace(on=on, past=None, get=lambda *a: None)
            worker = SimpleNamespace(public=False, book=self.book, asked=None, log=print)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(SimpleNamespace(), self.reg, worker, self.h, self.store, None, past))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            at = f"http://127.0.0.1:{srv.server_port}/api/"
            def ask(path, body=None, cookie=""):
                try:
                    with urllib.request.urlopen(urllib.request.Request(at + path, body and json.dumps(body).encode(), {"Content-Type": "application/json", "Cookie": "r5holder=" + cookie}), timeout=10) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            _, c = self.enter()
            self.assertEqual(ask("funding")[0], status)
            self.assertEqual(ask("holder/propose", GOOD, c)[0], status)
        self.assertEqual(ask("holder/propose", GOOD)[0], 401)
        self.assertEqual([r["key"] for r in ask("holder/find?q=idna&ballot=python")[1]["rows"]], ["python:idna-x"])
        self.assertEqual(ask("holder/find?q=x&ballot=what")[0], 409)


if __name__ == "__main__":
    unittest.main()
