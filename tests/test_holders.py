import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402
from scanner import asked, holders  # noqa: E402
from scanner.book import Book  # noqa: E402
from scanner.holders import ALPHABET, MINT, Holders, No, balance_of, key_of  # noqa: E402
from scanner.registry import Registry  # noqa: E402
from tests.test_book import proof, row  # noqa: E402


class Wallet:
    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        n, text = int.from_bytes(raw, "big"), ""
        while n:
            n, d = divmod(n, 58)
            text = ALPHABET[d] + text
        self.address = "1" * (len(raw) - len(raw.lstrip(b"\0"))) + text

    def sign(self, text):
        return self.key.sign(text.encode()).hex()


class Base(unittest.TestCase):
    def setUp(self):
        self.now, self.held, self.reads = 1_800_000_000.0, {}, 0
        self.reg = Registry(":memory:")
        for i, c in enumerate(["one", "two", "three", "four", "five"]):
            self.reg.save(row(f"a/{c}", crate=c, downloads=100 - i))
        self.reg.save(row("a/bad", "flagged", crate="bad"))
        self.book = Book(self.reg)
        self.h = Holders(self.reg, self.book, balance=self.balance, clock=lambda: self.now)
        self.h.rounds.fingerprint = lambda c, v: None

    def balance(self, wallet):
        self.reads += 1
        held = self.held.get(wallet, 0)
        if held is None:
            raise OSError("down")
        return held

    def enter(self, wallet=None, held=10_000):
        w = wallet or Wallet()
        self.held[w.address] = held
        s = self.h.start(w.address, w.address)
        return w, self.h.finish(w.address, s["code"], w.sign(s["text"]))

    def over(self):
        """Move on to just after the deadline."""
        self.now = self.h.rounds.now()["closes_at"]

    def refused(self, status, act, *args):
        with self.assertRaises(No) as e:
            act(*args)
        self.assertEqual(e.exception.status, status, e.exception)
        return str(e.exception)


class SignIn(Base):
    def test_addresses(self):
        self.assertEqual(key_of("1" * 32), b"\0" * 32)
        self.assertEqual(len(key_of(MINT)), 32)
        for bad in ("", None, 5, "0" * 40, MINT[:-3], MINT + "11", "z" * 44, "../" * 12, ["a"]):
            self.assertIsNone(key_of(bad))
        for _ in range(50):
            w = Wallet()
            self.assertEqual(key_of(w.address), w.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))

    def test_the_text_names_the_site_and_says_what_it_is(self):
        w = Wallet()
        text = self.h.start("v", w.address)["text"]
        self.assertTrue(text.startswith(f"rattlefive.com wants you to sign in with your Solana account:\n{w.address}\n\n"))
        self.assertIn("This is not a transaction", text)
        self.assertIn("\nURI: https://rattlefive.com\n", text)

    def test_only_the_wallets_own_signature_works_once_and_in_time(self):
        w, other = Wallet(), Wallet()
        self.held = {w.address: 50_000, other.address: 0}
        s = self.h.start("v", w.address)
        self.refused(400, self.h.finish, w.address, s["code"], other.sign(s["text"]))
        self.refused(400, self.h.finish, w.address, s["code"], w.sign(s["text"]))              # one try for each text
        s = self.h.start("v", w.address)
        self.refused(400, self.h.finish, other.address, s["code"], other.sign(s["text"]))
        s = self.h.start("v", w.address)
        self.refused(400, self.h.finish, w.address, s["code"], w.sign(s["text"] + " "))
        for junk in ("", "zz", None, 7, "00" * 64, "00" * 63):
            s = self.h.start(str(junk), w.address)
            self.refused(400, self.h.finish, w.address, s["code"], junk)
        s = self.h.start("late", w.address)
        self.now += holders.SIGN_WITHIN + 1
        self.refused(400, self.h.finish, w.address, s["code"], w.sign(s["text"]))
        self.assertEqual(self.reads, 0)                                                        # Solana is only asked about proven wallets
        s = self.h.start("late", w.address)
        cookie = self.h.finish(w.address, s["code"], w.sign(s["text"]))
        self.assertEqual(self.h.who(cookie)["wallet"], w.address)
        self.refused(400, self.h.finish, w.address, s["code"], w.sign(s["text"]))
        self.now += holders.STAY + 1
        self.assertIsNone(self.h.who(cookie))

    def test_the_minimum(self):
        w = Wallet()
        self.held[w.address] = 9_999
        s = self.h.start("v", w.address)
        self.assertIn("9,999", self.refused(403, self.h.finish, w.address, s["code"], w.sign(s["text"])))
        self.enter(held=10_000)

    def test_solana_down_and_too_many_starts(self):
        w = Wallet()
        self.held[w.address] = None
        s = self.h.start("v", w.address)
        self.refused(503, self.h.finish, w.address, s["code"], w.sign(s["text"]))
        for _ in range(holders.STARTS - 1):
            self.h.start("v", w.address)
        self.refused(429, self.h.start, "v", w.address)
        self.h.start("someone else", w.address)
        self.now += 601
        self.h.start("v", w.address)

    def test_the_balance_is_added_up_over_accounts_of_the_right_token(self):
        account = lambda amount, mint=MINT, owner="W": {"account": {"data": {"parsed": {"info": {"mint": mint, "owner": owner, "tokenAmount": {"amount": amount, "decimals": 6}}}}}}
        answer = {"result": {"value": [account("9999999999"), account("4500001"), account("500000"), account("900000000000", "other"), account("900000000000", owner="X")]}}

        def urlopen(req, timeout):
            self.assertEqual(json.loads(req.data)["params"][1], {"mint": MINT})
            return mock.MagicMock(__enter__=lambda s: mock.Mock(read=lambda n: json.dumps(answer).encode()))
        with mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(balance_of("W"), 10_005)                   # 9999.999999 + 4.500001 + 0.5: rounded once, at the end
            answer = {"error": {"code": 429}}
            self.assertRaises(KeyError, balance_of, "W")


    def test_reading_keeps_to_what_solanas_servers_allow(self):
        now, log, refuse = [100.0], [], [30]

        def read(wallet):
            log.append(now[0])
            now[0] += 0.2
            if len(log) in refuse:
                raise urllib.error.HTTPError("", 429, "", {}, None)
            return 7
        r = holders.Reader(read, lambda: now[0], lambda s: now.__setitem__(0, now[0] + s))
        self.assertEqual([r("W") for _ in range(40)], [7] * 40)
        for t in log:
            self.assertLessEqual(sum(t <= x < t + 10 for x in log), 9)
        self.assertLess(log[8] - log[0], 2)                 # the first few don't wait
        refuse[:] = range(1000)
        self.assertRaises(urllib.error.HTTPError, r, "W")
        self.assertEqual(r.waiting, 0)
        r.waiting = holders.MOST_READS
        self.refused(503, r, "W")
        with mock.patch.dict(os.environ, {"RATTLE5_SOLANA_RPC": "https://own"}):
            self.assertEqual(holders.Reader(read).window, 1.0)


class Voting(Base):
    def test_what_has_been_run_without_an_answer_isnt_on_the_ballot(self):
        self.h.tried = {("two", "1.0.0"), ("three", "0.9.0")}
        w, c = self.enter()
        self.assertIn("run that one already", self.refused(409, self.h.vote, c, "two", True))
        self.h.vote(c, "three", True)                       # another release of it was run, not this one
        self.assertEqual([r["name"] for r in self.h.find("")["rows"]], ["one", "three", "four", "five"])
        why = lambda q: (self.h.find(q)["named"] or {}).get("why")
        self.assertEqual([why(q) for q in ("one", "two", "bad", "nope", "https://crates.io/crates/nope", "a b", "")], [None, "tried", "flagged", "missing", "missing", None, None])
        self.assertGreater(len(Holders(self.reg, self.book).tried), 100)        # the list that ships

    def test_three_votes_and_only_for_what_waits(self):
        w, c = self.enter()
        for crate in ("one", "two", "TWO", "three"):
            self.h.vote(c, crate, True)
        self.refused(409, self.h.vote, c, "four", True)
        self.refused(409, self.h.vote, c, "bad", True)
        self.refused(404, self.h.vote, c, "nothing", True)
        self.refused(401, self.h.vote, "", "one", True)
        self.refused(401, self.h.vote, "x" * 43, "one", True)
        self.h.vote(c, "two", False)
        self.h.vote(c, "four", True)
        seen = self.h.show(c)
        self.assertCountEqual(seen["me"]["mine"], ["one", "three", "four"])
        self.assertEqual(seen["me"]["left"], 0)
        self.assertEqual({v["name"]: v["votes"] for v in seen["votes"]}, {"one": 1, "three": 1, "four": 1})

    def test_signing_in_twice_gives_no_more_votes(self):
        w, c = self.enter()
        _, again = self.enter(w)
        self.h.vote(c, "one", True)
        self.h.vote(again, "one", True)
        self.assertEqual(self.h.show("")["votes"][0]["votes"], 1)
        self.assertEqual(self.h.show(again)["me"]["left"], 2)

    def test_what_others_see_names_no_wallet(self):
        w, c = self.enter()
        self.h.vote(c, "one", True)
        self.assertNotIn(w.address, json.dumps(self.h.show("")))
        self.assertIsNone(self.h.show("")["me"])

    def test_a_vote_is_free_again_once_the_package_has_its_answer(self):
        w, c = self.enter()
        for crate in ("one", "two", "three"):
            self.h.vote(c, crate, True)
        self.reg.record_proof(proof("a/one", "one", "verified"))
        self.assertEqual(self.h.show(c)["me"]["left"], 1)
        self.h.vote(c, "four", True)

    def test_a_balance_that_fell_ends_it(self):
        w, c = self.enter()
        self.held[w.address] = 3
        self.h.vote(c, "one", True)                         # read a moment ago
        self.now += holders.READ_AGAIN + 1
        self.assertIn("now holds 3", self.refused(403, self.h.vote, c, "two", True))
        self.assertIsNone(self.h.who(c))

    def test_counting(self):
        (a, ca), (b, cb), (d, cd) = self.enter(), self.enter(), self.enter()
        for c, crate in ((ca, "two"), (cb, "two"), (cd, "three"), (cd, "one"), (ca, "four")):
            self.now += 1
            self.h.vote(c, crate, True)
        self.held[d.address] = 0                            # voted, then moved the tokens on
        self.assertIn("isn't over", self.refused(409, self.h.close))
        self.over()
        got = self.h.close()
        self.assertEqual(got, {"round": 1, "voters": 3, "dropped": 1, "picks": [{"crate": "two", "version": "1.0.0", "votes": 2}, {"crate": "four", "version": "1.0.0", "votes": 1}]})
        self.assertEqual(self.h._rows("SELECT COUNT(*) FROM votes"), [(0,)])
        self.reg.record_proof(proof("a/two", "two", "verified"))
        seen = self.h.show("")
        self.assertEqual((seen["round"], seen["votes"]), (2, []))
        self.assertEqual([(p["name"], p["state"]) for p in seen["past"][0]["picks"]], [("two", "queued"), ("four", "queued")])       # its own receipt comes from the night's results
        again = Holders(self.reg, self.book, balance=self.balance)              # after a restart
        self.assertEqual((again.round, again.rounds_of("two"), again.rounds_of("one")), (2, [{"round": 1, "version": "1.0.0", "state": "queued", "votes": 2}], []))

    def test_counting_changes_nothing_when_a_balance_cant_be_read(self):
        (a, ca), (b, cb) = self.enter(), self.enter()
        self.h.vote(ca, "one", True)
        self.h.vote(cb, "two", True)
        self.held[b.address] = None
        self.over()
        self.refused(503, self.h.close)
        seen = self.h.show("")
        self.assertEqual((self.h.round, len(seen["votes"]), seen["status"]), (1, 2, "delayed"))
        self.assertIn("All votes are kept", seen["reason"])
        self.held[b.address] = 10_000
        self.assertEqual(len(self.h.close()["picks"]), 2)
        self.refused(409, self.h.close)

    def test_votes_at_the_same_moment(self):
        w, c = self.enter()
        crates, results = ["one", "two", "three", "four", "five"], []

        def go(crate):
            try:
                self.h.vote(c, crate, True)
                results.append(crate)
            except No:
                pass
        threads = [threading.Thread(target=go, args=(x,)) for x in crates]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((len(results), self.h.show(c)["me"]["left"]), (3, 0))


class Line(unittest.TestCase):
    def test_holders_go_first_and_visitors_keep_their_own_limit(self):
        a = asked.Asked()
        for i in range(6):
            self.assertEqual(a.submit("v", "crate", f"v{i}")[0], 202)
        self.assertEqual(a.submit("v", "crate", "v6")[0], 429)
        for i in range(30):
            self.assertEqual(a.submit("W", "crate", f"h{i}", holder=True)[0], 202)
        self.assertIn("limit for one holder", a.submit("W", "crate", "h30", holder=True)[1]["error"])
        self.assertEqual(a.submit("u", "crate", "u0")[0], 202)                  # a full holders' line doesn't close the other one
        self.assertEqual((a.show("crate:h0")["place"], a.show("crate:v0")["place"]), (1, 31))
        a.submit("W", "crate", "v3", holder=True)                               # already waiting: moves up, and costs nothing
        self.assertEqual(a.show("crate:v3")["place"], 1)
        self.assertEqual([a.next()["name"] for _ in range(2)], ["v3", "h0"])


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.worker = mock.Mock(book=self.book, public=True, asked=asked.Asked())
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.Hub(), self.reg, self.worker, self.h))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, path, body=None, cookie="", ctype="application/json", auth=""):
        headers = {"Cookie": f"other=1; r5holder={cookie}"} if cookie else {}
        if auth:
            headers["Authorization"] = auth
        if body is not None:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}{path}", None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read()), r.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers.get("Set-Cookie")

    def test_the_whole_way(self):
        w = Wallet()
        self.held[w.address] = 12_345
        _, s, _ = self.call("/api/holder/start", {"wallet": w.address})
        code, seen, header = self.call("/api/holder/finish", {"wallet": w.address, "code": s["code"], "signature": w.sign(s["text"])})
        self.assertEqual((code, seen["me"]["held"], seen["me"]["left"]), (200, 12_345, 3))
        for part in ("HttpOnly", "SameSite=Strict", "Secure", "Path=/api/"):
            self.assertIn(part, header)
        cookie = header.split("=", 1)[1].split(";")[0]
        self.assertEqual(self.call("/api/holder/vote", {"crate": "one", "on": True}, cookie)[1]["votes"][0]["name"], "one")
        self.assertEqual(self.call("/api/holder/vote", {"crate": "one", "on": True})[0], 401)
        self.assertEqual(self.call("/api/holder/vote", {"crate": "one", "on": "yes"}, cookie)[0], 400)
        self.assertEqual(self.call("/api/holder/vote", {"crate": "one", "on": True}, cookie, "text/plain")[0], 415)
        self.assertEqual(self.call("/api/holder/votes", cookie=cookie)[1]["me"]["mine"], ["one"])
        self.assertIsNone(self.call("/api/holder/votes")[1]["me"])
        code, got, _ = self.call("/api/holder/check", {"crates": ["one", "new-a", "new-b"]}, cookie)
        self.assertEqual((code, got), (200, {"lined": ["new-a", "new-b"]}))
        self.assertEqual(self.call("/api/holder/check", {"crates": ["x"] * 31}, cookie)[0], 400)
        self.assertEqual(self.call("/api/holder/check", {"crates": ["new-c"]})[0], 401)
        self.call("/api/check", {"target": "plain-visitor"})
        self.assertEqual(self.call("/api/check", {"target": "new-d"}, cookie)[1]["place"], 3)       # ahead of the visitor
        code, seen, header = self.call("/api/holder/leave", {}, cookie)
        self.assertIn("Max-Age=0", header)
        self.assertIsNone(self.call("/api/holder/votes", cookie=cookie)[1]["me"])

    def test_only_the_token_closes_a_round(self):
        w, c = self.enter()
        self.h.vote(c, "one", True)
        token = "t" * 40
        with mock.patch.dict(os.environ, {"RATTLE5_INTAKE_TOKEN": token}):
            self.assertEqual(self.call("/api/holder/close", {"x": 1})[0], 401)
            self.assertEqual(self.call("/api/holder/close", {"x": 1}, c)[0], 401)
            self.assertEqual(self.h.round, 1)
            self.assertEqual(self.call("/api/holder/close", {"x": 1}, auth="Bearer " + token)[0], 409)          # not before its deadline, even for us
            self.over()
            self.assertEqual(self.call("/api/holder/close", {"x": 1}, auth="Bearer " + token)[1]["picks"][0]["crate"], "one")
        self.assertEqual(self.call("/api/crate?crate=one")[1]["picked"][0]["round"], 1)
        self.assertEqual(self.call("/api/crate?crate=two")[1]["picked"], [])

    def test_junk(self):
        for what in ("start", "finish", "vote", "check"):
            for body in ([], 5, {}, {"wallet": 5, "code": [], "signature": {}, "crate": None, "crates": "x"}):
                self.assertIn(self.call("/api/holder/" + what, body)[0], (400, 401))
        self.assertEqual(self.call("/api/holder/other", {"a": 1})[0], 404)
        self.assertEqual(self.call("/api/holder/leave", {"a": 1})[0], 200)


if __name__ == "__main__":
    unittest.main()
