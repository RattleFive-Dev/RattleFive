"""Runs the prescan on Ready crates beside the scanner, so the page can count them as they are read.

Each archive is parsed in a separate process with a time limit: the parser works on untrusted text, and one
awkward file must not hold up the page. The child gets no environment, so it never sees a token.
"""
import multiprocessing
import os
import threading
import time

from rattle_stage import repair
from rattle_stage.prescan import prescan, refused

RULES = 1               # raise it when the rules change, and every crate is read again
SECONDS = 25
SAY_EVERY = 100


def _child(pipe):
    os.environ.clear()
    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass
    while True:
        try:
            job, data, crate, version = pipe.recv()
        except EOFError:
            return
        try:
            pipe.send((repair.attempt if job == "repair" else prescan)(data, crate, version))
        except Exception as e:
            pipe.send(refused("error", f"could not be read ({type(e).__name__})"))


class Reader:
    """One child process, replaced if it takes too long or dies."""

    def __init__(self, target=_child, seconds=SECONDS):
        self.target, self.seconds, self.process = target, seconds, None

    def read(self, data, crate, version, again=True, job="precheck"):
        if self.process is None or not self.process.is_alive():
            ctx = multiprocessing.get_context("spawn")
            self.pipe, theirs = ctx.Pipe()
            self.process = ctx.Process(target=self.target, args=(theirs,), daemon=True)
            self.process.start()
            theirs.close()
        try:
            self.pipe.send((job, data, crate, version))
            if self.pipe.poll(self.seconds):
                return self.pipe.recv()
            why = f"took over {self.seconds} seconds to read"
        except (EOFError, OSError):             # it died, perhaps only because the service is stopping
            self.stop()
            if again:
                time.sleep(1)
                return self.read(data, crate, version, again=False, job=job)
            why = "could not be read"
        self.stop()
        return refused("error", why)

    def stop(self):
        if self.process is not None:
            self.process.kill()
            self.process.join(5)
            self.pipe.close()
            self.process = None


class Prechecker(threading.Thread):
    def __init__(self, hub, registry, log, download, pause=0.25):
        super().__init__(daemon=True)
        self.hub, self.reg, self.log, self.download, self.pause = hub, registry, log, download, pause
        self.reader, self.told = Reader(), 0.0

    def one(self, item):
        try:
            data = self.download(item["crate"], item["version"])
        except Exception as e:
            result = refused("error", f"could not be downloaded ({type(e).__name__})")
        else:
            result = self.reader.read(data, item["crate"], item["version"])
        self.reg.save_precheck(item["full_name"], item["version"], RULES, result)
        return result

    def tell(self, item, result, force=False):
        """At most one message a second. It stays out of the history, which is for the terminal's lines."""
        if force or time.time() - self.told >= 1:
            self.told = time.time()
            last = {"full_name": item["full_name"], "crate": item["crate"], "version": item["version"], "tier": result["tier"],
                    "library": result["library"], "reasons": result["reasons"][:4]}
            self.hub.emit("precheck", {"precheck": self.reg.precheck_counts(), "last": last}, keep=False)

    def repairs(self):
        """Tries the small edits of repair.py on crates that the precheck calls blocked, and prechecks the result."""
        for item in self.reg.repair_work(repair.RULES, repair.FIXABLE):
            try:
                data = self.download(item["crate"], item["version"])
            except Exception:
                continue                        # still on the list, so the next round tries again
            r = self.reader.read(data, item["crate"], item["version"], job="repair")
            self.reg.save_repair(item["full_name"], item["version"], repair.RULES, r)
            fixed = r.get("edits") and r["after"] in ("likely", "possible", "needs_proof")
            if fixed:
                after = {"likely": "looks likely", "possible": "possible", "needs_proof": "needs a written proof"}[r["after"]]
                self.log(f"repair  {item['crate']} {item['version']}: {r['edits']} edit{'s' * (r['edits'] > 1)}, not supported yet -> {after}. An estimate", "", "repair")
            self.hub.emit("repair", {"repair": self.reg.repair_counts(), "last": self.reg.repairs(1, item["full_name"])[0] if fixed else None}, keep=False)
            time.sleep(self.pause)

    def run(self):
        done = 0
        while True:
            try:
                self.repairs()
                todo = self.reg.precheck_work(RULES)
                if not todo:
                    time.sleep(20)
                    continue
                if not done:
                    self.log("precheck  reading Ready crates for Rust that Rattle's docs say it can't take yet. An estimate, not a verdict", "", "precheck")
                for i, item in enumerate(todo):
                    result = self.one(item)
                    done += 1
                    self.tell(item, result, force=i == len(todo) - 1)
                    if done % SAY_EVERY == 0:
                        c = self.reg.precheck_counts()
                        self.log(f"precheck  {c['checked']:,} of {c['total']:,} read: {c['likely']:,} look likely, {c['possible']:,} possible, "
                                 f"{c['needs_proof']:,} need a proof, {c['blocked']:,} blocked", "dim", "precheck")
                    time.sleep(self.pause)
            except Exception as e:
                self.log(f"precheck  paused: {type(e).__name__}", "medium", "precheck")
                time.sleep(30)
