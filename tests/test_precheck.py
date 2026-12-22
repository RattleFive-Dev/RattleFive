import os
import time
import unittest

from rattle_stage.precheck import RULES, Prechecker, Reader
from rattle_stage.prescan import refused
from scanner.registry import Registry
from tests.test_prescan import crate

GOOD = crate({"src/lib.rs": "pub fn f() {}"})
BAD = crate({"src/lib.rs": "static mut X: u8 = 0;"})


def hang(pipe):
    pipe.recv()
    time.sleep(60)


def die(pipe):
    pipe.recv()
    os._exit(3)


def row(name, version="1.0.0", status="ready", downloads=1, source="crates"):
    return {"full_name": name, "url": "u", "sha": "s", "license": "MIT", "stars": 0, "status": status, "reasons": [], "findings": [],
            "metrics": {"source": source, "crate": name, "version": version, "downloads": downloads}}


class HubStub:
    def __init__(self):
        self.sent = []

    def emit(self, kind, payload, keep=True):
        self.sent.append((kind, payload, keep))


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        self.reg = Registry(":memory:")

    def test_reader_answers_and_survives_a_bad_archive(self):
        r = Reader()
        self.addCleanup(r.stop)
        self.assertEqual(r.read(b"not an archive", "x", "1.0.0")["tier"], "error")
        self.assertEqual(r.read(GOOD, "x", "1.0.0")["tier"], "likely")

    def test_reader_gives_up_on_a_slow_or_dead_child(self):
        for target, seconds in ((hang, 1), (die, 20)):
            r = Reader(target, seconds)
            began = time.time()
            self.assertEqual(r.read(GOOD, "x", "1.0.0")["tier"], "error")
            self.assertIsNone(r.process)
            self.assertLess(time.time() - began, 15)

    def test_work_list(self):
        for r in (row("a", downloads=5), row("b", downloads=9), row("c", status="flagged"), row("d", source="github")):
            self.reg.save(r)
        self.assertEqual([w["full_name"] for w in self.reg.precheck_work(1)], ["b", "a"])
        self.reg.save_precheck("b", "1.0.0", 1, refused("likely", ""))
        self.assertEqual([w["full_name"] for w in self.reg.precheck_work(1)], ["a"])
        self.assertEqual([w["full_name"] for w in self.reg.precheck_work(2)], ["b", "a"])    # new rules read everything again
        self.reg.save(row("b", "1.1.0"))
        self.assertIn("b", [w["full_name"] for w in self.reg.precheck_work(1)])              # and so does a new release

    def test_a_precheck_counts_but_never_verifies(self):
        for n in ("a", "b"):
            self.reg.save(row(n))
        hub = HubStub()
        p = Prechecker(hub, self.reg, lambda *a: None, lambda n, v: GOOD if n == "a" else BAD)
        self.addCleanup(p.reader.stop)
        for item in self.reg.precheck_work(RULES):
            p.tell(item, p.one(item), force=True)
        c = self.reg.precheck_counts()
        self.assertEqual((c["likely"], c["blocked"], c["checked"], c["total"]), (1, 1, 2, 2))
        self.assertEqual((self.reg.counts()["ready"], self.reg.counts()["verified"]), (2, 0))
        self.assertEqual([k for _, _, k in hub.sent], [False, False])
        self.assertEqual([w["full_name"] for w in self.reg.work()], ["a", "b"])
        self.assertEqual({r["full_name"]: r["precheck"] for r in self.reg.lists()["ready"]}, {"a": "likely", "b": "blocked"})

    def test_blocked_crates_are_repaired_and_shown(self):
        slab = crate({"src/lib.rs": "pub struct A(u8);\nimpl Clone for A {\n    fn clone(&self) -> Self { A(self.0) }\n    fn clone_from(&mut self, o: &Self) { self.0 = o.0 }\n}"})
        for name in ("fix", "bad", "good"):
            self.reg.save(row(name))
        hub, said = HubStub(), []
        p = Prechecker(hub, self.reg, lambda *a: said.append(a[0]), lambda c, v: {"fix": slab, "bad": BAD, "good": GOOD}[c], pause=0)
        self.addCleanup(p.reader.stop)
        for item in self.reg.precheck_work(RULES):
            p.one(item)
        p.repairs()
        c = self.reg.repair_counts()
        self.assertEqual((c["tried"], c["edited"], c["fixed"], c["likely"], c["verified"]), (1, 1, 1, 1, 0))
        self.assertEqual([(r["crate"], r["rules"], r["after"]) for r in self.reg.repairs()], [("fix", ["clone_from"], "likely")])
        self.assertIn("-    fn clone_from", self.reg.repair_diff("fix")["diff"])
        self.assertIsNone(self.reg.repair_diff("bad"))
        self.assertEqual((hub.sent[-1][0], hub.sent[-1][2], len(said)), ("repair", False, 1))
        p.repairs()
        self.assertEqual(len(said), 1)                       # not tried twice
        self.reg.save(row("fix", status="flagged"))          # a crate that is flagged later is no longer offered
        self.assertEqual((self.reg.repairs(), self.reg.repair_diff("fix")), ([], None))

    def test_older_flagged_crates_stay_listed(self):
        self.reg.save(row("old", status="flagged"))
        for i in range(30):
            self.reg.save(row(f"n{i}"))
        lists = self.reg.lists(limit=5)
        self.assertEqual(([r["full_name"] for r in lists["flagged"]], len(lists["ready"]), lists["ready"][0]["full_name"]), (["old"], 5, "n29"))

    def test_a_failed_download_is_recorded(self):
        self.reg.save(row("a"))

        def fail(name, version):
            raise OSError("no")
        p = Prechecker(HubStub(), self.reg, lambda *a: None, fail)
        self.assertEqual(p.one(self.reg.precheck_work(RULES)[0])["tier"], "error")
        self.assertEqual(self.reg.precheck_work(RULES), [])


if __name__ == "__main__":
    unittest.main()
