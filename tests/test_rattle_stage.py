import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rattle_stage import outcome, workspace  # noqa: E402
from tests.test_scan import archive  # noqa: E402

TOML = '[package]\nname = "tiny-crate"\nversion = "1.0.0"\nedition = "2021"\n'
LIB = '#![doc = include_str!("../README.md")]\npub fn add(a: u32, b: u32) -> u32 { a.wrapping_add(b) }\n'


class WorkspaceTests(unittest.TestCase):
    def build(self, files, layout="outside"):
        return workspace.build_module(archive(files), "tiny-crate", "1.0.0", layout=layout, rattle_path="/r")

    def test_inside_layout(self):
        files, info = self.build({"Cargo.toml": TOML, "src/lib.rs": "pub fn f() {}"}, layout="inside")
        build = files["BUILD.bazel"].decode()
        self.assertIn('load("//bazel:rules.bzl", "rattle_library")', build)
        self.assertIn('deps = ["//library/std"]', build)
        self.assertNotIn("MODULE.bazel", files)
        self.assertEqual(info["layout"], "inside")

    def test_generates_module(self):
        files, info = self.build({"Cargo.toml": TOML, "src/lib.rs": LIB, "README.md": "# hi",
                                  "tests/t.rs": "#[test] fn t() {}", "build.rs.orig": "x"})
        build = files["BUILD.bazel"].decode()
        self.assertIn('name = "tiny_crate"', build)
        self.assertIn('crate_edition = "2021"', build)
        self.assertIn('"README.md"', build)  # include_str! target is carried along
        self.assertNotIn("tests/t.rs", files)
        self.assertIn('path = "/r"', files["MODULE.bazel"].decode())
        self.assertEqual(info["target"], "tiny_crate")
        workspace.check_build_file(build)

    def test_features_drop_optional_deps(self):
        toml = TOML + ('[dependencies.serde]\nversion = "1"\noptional = true\n'
                       '[features]\ndefault = ["std", "serde"]\nstd = ["alloc"]\nalloc = []\n'
                       'serde = ["dep:serde"]\n')
        files, info = self.build({"Cargo.toml": toml, "src/lib.rs": "pub fn f() {}"})
        self.assertEqual(info["features"], ["alloc", "std"])

    def test_weak_features_are_kept(self):
        table = {"features": {"default": ["std"], "std": ["alloc", "serde?/std"], "alloc": [], "extra": ["serde/std"]}}
        self.assertEqual(workspace.default_features(table, {"serde"}), ["alloc", "std"])
        table["features"]["default"] = ["extra"]
        self.assertEqual(workspace.default_features(table, {"serde"}), [])

    def test_cargo_env(self):
        pkg = {"name": "a-b", "version": "1.2.3-rc.1+x", "description": 'say "hi"'}
        src = 'env!("CARGO_PKG_VERSION"); env!("CARGO_PKG_VERSION_PRE"); env!("CARGO_CRATE_NAME"); env!("CARGO_PKG_DESCRIPTION")'
        self.assertEqual(workspace.cargo_env(pkg, {}, [src]), {
            "CARGO_PKG_VERSION": "1.2.3-rc.1+x", "CARGO_PKG_VERSION_PRE": "rc.1", "CARGO_CRATE_NAME": "a_b", "CARGO_PKG_DESCRIPTION": 'say "hi"'})
        self.assertEqual(workspace.cargo_env(pkg, {}, ["fn main() {}"]), {})
        with self.assertRaises(workspace.NotPortable):
            workspace.cargo_env({**pkg, "description": "a\x00b"}, {}, [src])

    def test_refusals(self):
        cases = {
            "required dependencies": TOML + '[dependencies]\nlibc = "0.2"\n',
            "proc-macro": TOML + '[lib]\nproc-macro = true\n',
        }
        for why, toml in cases.items():
            with self.assertRaises(workspace.NotPortable, msg=why):
                self.build({"Cargo.toml": toml, "src/lib.rs": "pub fn f() {}"})
        with self.assertRaises(workspace.NotPortable):
            self.build({"Cargo.toml": TOML, "src/lib.rs": 'static B: &[u8] = include_bytes!("x.bin");'})
        with self.assertRaises(workspace.NotPortable):
            self.build({"Cargo.toml": TOML, "src/lib.rs": 'const S: &str = include_str!("../../etc/passwd");'})

    def test_build_file_guard(self):
        for bad in ('proved = False', 'unproved = ["m"]', 'axioms = ["Prim.Axiom.lem"]'):
            with self.assertRaises(ValueError):
                workspace.check_build_file(f"rattle_library(name = \"x\", {bad})")


class OutcomeTests(unittest.TestCase):
    def test_pass_needs_bazel_completion(self):
        self.assertEqual(outcome.read(0, "INFO: Build completed successfully, 3 total actions\n")["status"], "verified")
        self.assertEqual(outcome.read(0, "")["status"], "error")

    def test_axioms_are_not_verified(self):
        log = "Axiom Prim.Axiom.lem : ...\nINFO: Build completed successfully\n"
        self.assertEqual(outcome.read(0, log)["status"], "axioms")

    def test_failures(self):
        self.assertEqual(outcome.read(1, "error: no proof can be generated yet for f\n")["status"], "unsupported")
        log = "error: 2 goals are open\n    goal f-returns: result ≡ ...\n    goal g-step: ...\n"
        r = outcome.read(1, log)
        self.assertEqual(r["status"], "open_goals")
        self.assertEqual(len(r["goals"]), 2)
        self.assertEqual(outcome.read(1, "something odd\n")["status"], "error")

    def test_real_logs(self):
        """Cut from the logs of our first run, 22 December 2026."""
        passed = ("INFO: Found 1 target...\nTarget //job:adler2 up-to-date:\n  bazel-bin/job/adler2.tests.theorem\n"
                  "INFO: Elapsed time: 6.269s, Critical Path: 3.79s\nINFO: Build completed successfully, 23 total actions\n")
        self.assertEqual(outcome.read(0, passed)["status"], "verified")
        step = ("ERROR: /x/job/BUILD.bazel:3:15: Running the bodies step of //job:rand_core failed: (Exit 1): rattle failed\n\n"
                "error: no bound in scope and no impl shows what this type needs\n  --> job/src/unwrap_err.rs:57:30\n   |\n"
                "57 | impl<'r, R: TryRng + ?Sized> UnwrapErr<&'r mut R> {\n\nfound 1 error\n")
        r = outcome.read(1, step + step + "ERROR: Build did NOT complete successfully\n")
        self.assertEqual((r["status"], r["errors"]), ("refused", ["error: no bound in scope and no impl shows what this type needs"]))
        setup = "ERROR: /x/job/BUILD.bazel:3:15: no such target\nERROR: Build did NOT complete successfully\n"
        self.assertEqual(outcome.read(1, setup)["status"], "error")  # Bazel's trouble, not a verdict on the crate


class IntakeTests(unittest.TestCase):
    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        import server
        from scanner.registry import Registry
        self.reg = Registry(":memory:")
        for name, ver, src in (("o/itoa", "1.0.15", "crates"), ("o/heck", "0.5.0", "crates"), ("o/gh", None, "github")):
            m = {"source": src, "crate": name[2:], "version": ver} if src == "crates" else {}
            self.reg.save({"full_name": name, "url": "https://github.com/" + name, "sha": "a" * 40, "license": "MIT",
                           "stars": 0, "status": "ready", "reasons": [], "findings": [], "metrics": m})
        self.results = []
        worker = type("W", (), {"public": True, "book": server.Book(self.reg), "rattle_result": lambda w, rep, row: self.results.append((rep, row))})()
        os.environ["RATTLE5_INTAKE_TOKEN"] = "t" * 40
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(None, self.reg, worker))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()

    def post(self, body, token="t" * 40):
        import json
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.base + "/api/rattle/verdict", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_work_list_has_only_crates(self):
        import json
        import urllib.request
        items = json.loads(urllib.request.urlopen(self.base + "/api/rattle/work").read())["items"]
        self.assertEqual(sorted(i["crate"] for i in items), ["heck", "itoa"])

    def test_verdicts(self):
        rep = {"full_name": "o/itoa", "crate": "itoa", "version": "1.0.15", "rung": "R1", "status": "verified",
               "rattle_commit": "3237c1496bb7566637d2bacf51c67d8c984d4e56", "seconds": 812.4}
        self.assertEqual(self.post(rep, token="wrong" * 8), 401)
        self.assertEqual(self.post(rep | {"version": "9.9.9"}), 409)
        self.assertEqual(self.post(rep | {"status": "made_up"}), 400)
        self.assertEqual(self.post(rep), 200)
        self.assertEqual(self.reg.counts()["verified"], 1)
        self.assertEqual(self.results[-1][1]["metrics"]["rattle"]["status"], "verified")
        bad = {"full_name": "o/heck", "crate": "heck", "version": "0.5.0", "rung": "R1", "status": "open_goals",
               "goals": ["goal f: x < len", "goal g: y"]}
        self.assertEqual(self.post(bad), 200)
        heck = self.reg.lists()["unverifiable"][0]
        self.assertIn("2 goal(s) open", heck["reasons"][0])
        self.reg.save({"full_name": "o/later", "url": "", "sha": "", "license": "MIT", "stars": 0, "status": "unverifiable",
                       "reasons": [], "findings": [], "metrics": {}})
        self.assertEqual([r["full_name"] for r in self.reg.lists()["unverifiable"]], ["o/heck", "o/later"])
        for _ in range(3):
            self.post({"full_name": "o/gh", "crate": "gh", "version": "1", "rung": "R1", "status": "error"})
        self.assertEqual(self.reg.work(), [])  # nothing left to hand out

    def test_error_keeps_ready_then_stops_after_three(self):
        err = {"full_name": "o/itoa", "crate": "itoa", "version": "1.0.15", "rung": "R1", "status": "error"}
        for _ in range(3):
            self.assertEqual(self.post(err), 200)
        self.assertEqual(self.reg.counts()["ready"], 3)
        self.assertEqual([i["crate"] for i in self.reg.work()], ["heck"])

    def test_page_counts_only_real_answers(self):
        import json
        import urllib.request
        from unittest import mock
        import server
        patch = mock.patch.object(server, "LISTS_KEPT", 0)
        patch.start()
        self.addCleanup(patch.stop)
        def compiler():
            return json.loads(urllib.request.urlopen(self.base + "/api/registry").read())["compiler"]
        self.assertEqual((compiler()["checked"], compiler()["last_checked"]), (0, None))
        base = {"crate": "itoa", "full_name": "o/itoa", "version": "1.0.15", "rung": "R1"}
        self.post(base | {"status": "error"})
        self.assertEqual(compiler()["checked"], 0)  # a check that didn't run is not an answer
        self.post(base | {"status": "open_goals", "goals": ["goal f: x"]})
        self.assertEqual(compiler()["checked"], 1)
        self.assertEqual(len(compiler()["sha256"]), 64)

    def test_pages_share_one_copy_of_the_lists(self):
        import urllib.request
        from concurrent.futures import ThreadPoolExecutor
        from unittest import mock
        with mock.patch.object(self.reg, "lists", wraps=self.reg.lists) as made, ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda _: urllib.request.urlopen(self.base + "/api/registry").read(), range(24)))
        self.assertEqual((made.call_count, len(set(got))), (1, 1))


class ResumeTests(unittest.TestCase):
    def worker(self, reg):
        import server
        w = server.Worker(server.Hub(), reg, 0, public=True)
        pages = [[{"crate": f"c{p}_{i}", "version": "1", "repo": f"o/c{p}_{i}", "downloads": 10000 - p * 1000 - i,
                   "description": ""} for i in range(3)] for p in range(9)]

        class Fake:
            next_page, page_no = "0", 0

            def page(self):
                i = int(self.next_page)
                self.next_page, self.page_no = str(i + 1), self.page_no + 1
                return pages[i], 3

            def required_deps(self, *a):
                return []
        w.crates = Fake()
        return w

    def test_saved_place_survives_a_restart(self):
        from scanner.registry import Registry
        reg = Registry(":memory:")
        w = self.worker(reg)
        for _ in range(7):
            last = w.next_crate()
        self.assertEqual(last["crate"], "c2_0")
        self.assertEqual(self.worker(reg).next_crate()["crate"], "c2_0")

    def test_first_resume_skips_ahead_by_downloads(self):
        from scanner.registry import Registry
        reg = Registry(":memory:")
        reg.last_downloads = lambda: 5000
        reg.counts = lambda: {"scanned": 5000}
        self.assertEqual(self.worker(reg).next_crate()["crate"], "c5_0")


if __name__ == "__main__":
    unittest.main()
