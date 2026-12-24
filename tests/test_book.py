import io
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402
from scanner import asked, sources  # noqa: E402
from scanner.book import Book, result_of  # noqa: E402
from scanner.registry import Registry  # noqa: E402


def row(full, status="ready", crate=None, version="1.0.0", downloads=10, lines=50, **more):
    m = {"rs_lines": lines, "src_lines": lines, "unsafe": 0, **more}
    if crate:
        m.update(source="crates", crate=crate, version=version, downloads=downloads)
    return {"full_name": full, "url": "https://github.com/" + full.split(" › ")[0], "sha": "", "license": "MIT", "stars": 1, "status": status,
            "severity": "high" if status == "flagged" else None, "reasons": ["why"], "findings": [], "metrics": m}


def proof(full, crate, status, errors=()):
    return {"full_name": full, "crate": crate, "version": "1.0.0", "rung": "R1", "status": status, "errors": list(errors), "seconds": 4.0}


class BookTests(unittest.TestCase):
    def setUp(self):
        self.reg = Registry(":memory:")
        for r in (row("a/one", crate="one", downloads=5, lines=90), row("b/two › two-x", crate="two-x", downloads=900, lines=150),
                  row("c/three", "flagged"), row("d/four", crate="four", lines=5000, downloads=7), row("e/five", "unverifiable")):
            self.reg.save(r)
        self.book = Book(self.reg)

    def names(self, **ask):
        return [r["name"] for r in self.book.find(**ask)["rows"]]

    def test_results(self):
        self.assertEqual(result_of("ready", "crates", None, "likely"), "waiting")
        self.assertEqual(result_of("ready", "crates", None, None), "waiting")
        self.assertEqual(result_of("ready", "crates", None, "blocked"), "held")
        self.assertEqual(result_of("ready", None, None, None), "held")              # Rattle is only given published crates
        self.assertEqual(result_of("unverifiable", "crates", "refused", "likely"), "turned_down")
        self.assertEqual(result_of("unverifiable", "crates", "not_portable", "likely"), "held")
        self.assertEqual(result_of("ready", "crates", "uncounted", "likely"), "passed")

    def test_order_filters_and_counts(self):
        self.assertEqual(self.names(), ["two-x", "four", "one", "c/three", "e/five"])                   # no downloads: last
        self.assertEqual(self.names(desc=False)[:3], ["one", "four", "two-x"])
        self.assertEqual(self.names(result="flagged"), ["c/three"])
        self.assertEqual(self.names(size="100", sort="lines", desc=False), ["c/three", "e/five", "one"])
        self.assertEqual(self.names(q="TWO_X"), ["two-x"])
        self.assertEqual(self.names(q="b/two", repo=True), ["two-x"])
        self.assertEqual(self.names(sort="nonsense")[0], "two-x")
        self.assertEqual(self.book.find(result="flagged")["counts"]["waiting"], 3)

    def test_follows_the_registry(self):
        self.assertEqual(self.book.known("crate", "two_x"), ["b/two › two-x"])
        self.assertEqual(self.book.known("repo", "B/Two"), ["b/two › two-x"])
        self.reg.record_proof(proof("a/one", "one", "verified"))
        self.assertEqual((self.names(result="verified"), self.book.records["a/one"]["seconds"]), (["one"], 4.0))
        self.reg.record_proof(proof("d/four", "four", "uncounted", ["has nothing of its own to prove"]))
        self.assertEqual(self.names(result="passed"), ["four"])
        self.assertEqual((self.reg.one("d/four")["status"], self.reg.one("d/four")["said"]), ("ready", ["has nothing of its own to prove"]))
        self.assertNotIn("four", [w["crate"] for w in self.reg.work()])
        self.reg.save(row("n/new", crate="new"))
        self.assertEqual(self.book.known("crate", "new"), ["n/new"])


class ParseTests(unittest.TestCase):
    def test_what_people_paste(self):
        for text, want in {
            "serde": ("crate", "serde"), " serde_json ": ("crate", "serde_json"), "https://crates.io/crates/itoa/1.0.0": ("crate", "itoa"),
            "docs.rs/itoa/latest/itoa": ("crate", "itoa"), "https://lib.rs/crates/itoa": ("crate", "itoa"),
            "dtolnay/itoa": ("repo", "dtolnay/itoa"), "https://github.com/dtolnay/itoa/tree/master/src?x=1#y": ("repo", "dtolnay/itoa"),
            "github.com/dtolnay/itoa.git": ("repo", "dtolnay/itoa"), "git@github.com:dtolnay/itoa.git": ("repo", "dtolnay/itoa"),
        }.items():
            self.assertEqual(asked.parse(text), want, text)
        for text in ("", "a b", "a/b/c", "a/..", "../x", "github.com/../x", "https://evil.com/a/b", "http://127.0.0.1/a", "crates.io/crates/..",
                     "github.com/a", "é", "x" * 65, "a/b?c", "https://github.com.evil.com/a/b"):
            self.assertIsNone(asked.parse(text), text)


class AskedTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.a = asked.Asked(clock=lambda: self.now)

    def test_line(self):
        self.assertEqual(self.a.submit("v", "crate", "Aa")[1]["place"], 1)
        self.assertEqual(self.a.submit("v", "crate", "bb")[1]["place"], 2)
        self.assertEqual(self.a.submit("w", "crate", "aa")[0], 200)                 # already in the line
        first = self.a.next()
        self.assertEqual((first["name"], self.a.show("crate:bb")["place"]), ("Aa", 1))
        self.a.later(first["key"], self.now + 60, "wait")
        self.assertEqual(self.a.next()["name"], "bb")
        self.assertIsNone(self.a.next())
        self.now += 61
        self.assertEqual(self.a.next()["name"], "Aa")
        self.a.fail("crate:aa", "no")
        self.assertEqual(self.a.submit("v", "crate", "aa")[1]["state"], "failed")   # not tried again at once
        self.now += asked.SAME_AGAIN + 1
        self.assertEqual(self.a.submit("v", "crate", "aa")[1]["state"], "waiting")

    def test_limits(self):
        for i in range(asked.PER_VISITOR):
            self.assertEqual(self.a.submit("v", "crate", f"c{i}")[0], 202)
        self.assertEqual(self.a.submit("v", "crate", "more")[0], 429)
        self.assertEqual(self.a.submit("w", "crate", "more")[0], 202)
        for i in range(asked.MOST_WAITING):
            code, _ = self.a.submit(f"visitor{i}", "crate", f"d{i}")
        self.assertEqual(code, 429)
        self.now += 3601
        while self.a.next():
            pass
        self.assertEqual(self.a.submit("v", "crate", "later")[0], 202)
        self.assertEqual(set(self.a.times), {"v", ""})                              # nobody is remembered past the hour


class Crates:
    def one(self, name):
        return {"known": {"crate": "known", "version": "1.0.0", "repo": "o/known", "downloads": 3, "description": ""},
                "gone": {"crate": "gone", "version": None, "repo": None, "downloads": 3, "description": ""},
                "loose": {"crate": "loose", "version": "2.0.0", "repo": None, "downloads": 3, "description": ""}}.get(name)


class GitHub:
    token = remaining = limit = None

    def repo(self, name):
        if name == "o/limited":
            raise sources.RateLimited(5e9)
        if name == "o/missing":
            raise urllib.error.HTTPError("u", 404, "no", {}, io.BytesIO())
        return {"full_name": "O/Lib", "language": "C" if name == "o/c" else "Rust", "private": name == "o/private"}


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.reg = Registry(":memory:")
        self.reg.save(row("a/one", crate="one"))
        self.worker = server.Worker(server.Hub(), self.reg, 0, public=True)
        self.worker.crates, self.worker.gh = Crates(), GitHub()
        self.worker.process = lambda item: self.reg.save(
            row(self.worker.crate_key(item), crate=item["crate"]) if item.get("source") == "crates" else row(item["full_name"]))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.worker.hub, self.reg, self.worker))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, path, body=None, ctype="application/json", who="1.2.3.4"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_port}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": ctype, "X-Real-IP": who})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def ask(self, target, who="1.2.3.4"):
        code, said = self.call("/api/check", {"target": target}, who=who)
        waiting = self.worker.asked.next()
        if waiting:
            self.worker.answer(waiting)
            code, said = self.call("/api/check?key=" + said["key"])
        return said.get("state"), said.get("ids"), said.get("note", said.get("error"))

    def test_answers(self):
        self.assertEqual(self.ask("one")[:2], ("done", ["a/one"]))
        self.assertEqual(self.ask("https://github.com/o/known")[:2], ("done", ["o/known"]))     # its published release
        self.assertEqual(self.ask("loose")[:2], ("done", ["crates.io › loose"]))
        self.assertEqual(self.ask("o/lib", "5.5.5.5")[:2], ("done", ["O/Lib"]))
        for target, word in {"nothing": "no crate", "gone": "withdrawn", "o/missing": "no public", "o/private": "no public", "o/c": "mostly C"}.items():
            state, _, note = self.ask(target, "9.9.9.9")
            self.assertEqual(state, "failed", target)
            self.assertIn(word, note)
        state, _, note = self.ask("o/limited", "8.8.8.8")
        self.assertEqual(state, "waiting")
        self.assertIn("hourly limit", note)

    def test_refuses(self):
        self.assertEqual(self.call("/api/check", {"target": "x"}, ctype="text/plain")[0], 415)
        for bad in ({"target": "a b"}, {"target": 5}, [], {}, {"target": "x" * 3000}):
            self.assertEqual(self.call("/api/check", bad)[0], 400, bad)
        self.assertEqual(self.call("/api/queue", {"repo": "a/b"})[0], 404)
        for i in range(asked.PER_VISITOR):
            self.call("/api/check", {"target": f"n{i}"}, who=f"2001:db8:1:2::{i}")
        self.assertEqual(self.call("/api/check", {"target": "again"}, who="2001:db8:1:2:9::9")[0], 429)
        self.assertEqual(self.call("/api/check", {"target": "one"}, who="2001:db8:1:2:9::9")[0], 200)       # looking up is free

    def test_a_project(self):
        self.reg.record_proof(proof("a/one", "one", "verified"))
        ask = lambda packages, **more: self.call("/api/project", {"packages": packages}, **more)
        code, said = ask([["One", "1.0.0"], ["one", "2.0.0"], ["none", "1.0.0"]])
        self.assertEqual((code, len(said["packages"]), said["packages"][2]), (200, 3, None))
        self.assertEqual(said["packages"][0], {"name": "one", "version": "1.0.0", "result": "verified", "downloads": 10})
        self.assertEqual(said["packages"][1]["version"], "1.0.0")                   # the page says that it's another version
        self.assertEqual(ask([["one", "1.0.0"]], ctype="text/plain")[0], 415)
        for bad in ([], [["one"]], [["one", 1]], [["one", ""]], ["one"], "one", [["x" * 101, "1"]], [["a", "1"]] * (server.PROJECT_PACKAGES + 1)):
            self.assertEqual(ask(bad)[0], 400)
        for body in ([], {}, None):
            self.assertEqual(self.call("/api/project", body)[0], 404 if body is None else 400)
        self.assertEqual(self.worker.asked.next(), None)                            # looking a project up queues nothing

    def test_other_releases(self):
        os.environ["RATTLE5_INTAKE_TOKEN"] = "t" * 40
        self.addCleanup(os.environ.pop, "RATTLE5_INTAKE_TOKEN")
        def post(crate, version, status, token="t" * 40, **more):
            body = {"full_name": crate, "crate": crate, "version": version, "status": status, "rung": "R1", "release": True, **more}
            req = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_port}/api/rattle/verdict", data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + token})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        self.assertEqual(post("one", "0.9.0", "verified", token="wrong"), 401)
        self.assertEqual([post("one", "0.9.0", "verified"), post("one", "0.10.0", "refused"), post("old-one", "0.1.0", "uncounted"), post("one", "0.8.0", "error")], [200] * 4)
        ask = lambda: [p and (p["version"], p["result"]) for p in self.call("/api/project", {"packages": [
            ["one", "0.9.0"], ["one", "0.10.0"], ["one", "1.0.0"], ["one", "0.8.0"], ["old_one", "0.1.0"], ["old-one", "0.2.0"]]})[1]["packages"]]
        want = [("0.9.0", "verified"), ("0.10.0", "turned_down"), ("1.0.0", "waiting"), ("1.0.0", "waiting"), ("0.1.0", "passed"), None]
        self.assertEqual(ask(), want)
        page = self.call("/api/crate?crate=one")[1]
        self.assertEqual((page["result"], page["metrics"]["version"]), ("waiting", "1.0.0"))        # the crate's own row stays as it was
        self.assertEqual([o["version"] for o in page["others"]][:2], ["0.10.0", "0.9.0"])
        code, page = self.call("/api/crate?crate=old-one")
        self.assertEqual((code, page["others"][0]["result"]), (404, "passed"))
        again = Book(self.reg)                                                                       # it's all there after a restart
        self.assertEqual([p["result"] for p in again.versions([["one", "0.9.0"], ["one", "0.8.0"]])], ["verified", "waiting"])

    def test_table_and_pages(self):
        self.assertEqual(self.call("/api/crates?q=one")[1]["missing"], None)
        self.assertEqual(self.call("/api/crates?q=github.com/x/y")[1]["missing"], {"kind": "repo", "name": "x/y"})
        self.assertEqual(self.call("/api/crates?page=99999999999&size=x&sort=x&result=x")[1]["page"], 1)
        code, page = self.call("/api/crate?crate=ONE")
        self.assertEqual((code, page["full_name"], page["result"]), (200, "a/one", "waiting"))
        self.assertEqual(self.call("/api/crate?crate=none")[0], 404)
        self.assertEqual(self.call("/api/crate")[0], 404)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.httpd.server_port}/?s=20") as r:      # apps add this to shared links
            self.assertEqual(r.status, 200)


WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
LOCK = """# made by Cargo
version = 4

[[package]]
name = "mine"
version = "0.1.0"
dependencies = [
 "serde",
]

[[package]]
name = "serde"
version = "1.0.1+build.2"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "ab"

[[package]]
name = "sparse"
version = "2.0.0-rc.1"
source = "sparse+https://index.crates.io/"

[[package]]
name = "secret-git"
version = "1.0.0"
source = "git+https://github.com/me/secret#abc"

[[package]]
name = "secret-registry"
version = "1.0.0"
source = "registry+https://crates.example.com/index.crates.io-index"

[metadata]
name = "not-a-package"
"""


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class LockTests(unittest.TestCase):
    def read(self, text):
        with open(os.path.join(WEB, "lock.js"), encoding="utf-8") as f:
            code = f.read() + "\nprocess.stdout.write(JSON.stringify(readLock(require('fs').readFileSync(0, 'utf8'))));"
        return json.loads(subprocess.run(["node", "-e", code], input=text.encode(), capture_output=True, check=True, timeout=30).stdout)

    def test_only_public_packages_come_out(self):
        want = {"packages": [["serde", "1.0.1+build.2"], ["sparse", "2.0.0-rc.1"]], "left": 3, "language": "rust"}
        self.assertEqual(self.read(LOCK), want)
        self.assertEqual(self.read("\ufeff" + LOCK.replace("\n", "\r\n")), want)
        self.assertEqual(self.read('[package]\nname = "x"\nversion = "1.0.0"\n'), {"packages": [], "left": 0, "language": "rust"})

    def test_the_example(self):
        with open(os.path.join(WEB, "example.lock"), encoding="utf-8") as f:
            found = self.read(f.read())
        self.assertEqual((len(found["packages"]), found["left"]), (149, 1))


if __name__ == "__main__":
    unittest.main()
