"""The site's half of the dated record: answers for the page, the command line and agents, and a thread that takes in each new copy.

The job on GitHub (.github/workflows/history.yml) puts the record beside the repo as a file that can be replaced, and not into its history, so that
taking someone out takes them out. This thread looks for a newer file every hour.
"""
import gzip
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

from .db import LANGS, Unknown

FROM = "https://github.com/RattleFive-Dev/RattleFive/releases/download/history/"
MOST = 1_500_000_000
EVERY = 3600
FEATURES = ("people", "history", "receipts", "research", "benchmark", "sponsorship", "ballots", "funding", "watches", "walks")
NEEDS = {"history": ("history", "people", "receipts"), "people": ("people",), "proofs": ("receipts",)}


def features(text):
    """Which new parts of the site are on. RATTLE5_FEATURES holds their names, or `all` for the ones that are ready."""
    words = set((text or "").replace(",", " ").split())
    return [f for f in FEATURES if f in words or "all" in words and f not in ("benchmark", "sponsorship", "ballots", "funding")]


class Answers:
    def __init__(self, past, on, book=None, store=None):
        self.past, self.on, self.book, self.store, self.lock, self.kept = past, set(on), book, store, threading.Lock(), {}

    def wanted(self):
        """The list that the collector works through: every package on the map, most used first, and the address that a crate gives for its source."""
        from .collect import address
        with self.book.lock:
            crates = sorted((r for r in self.book.records.values() if r["source"] == "crates"), key=lambda r: (-(r["downloads"] or 0), r["name"]))
            out = {"rust": [[r["name"], r["id"] if address(r["id"]) and " " not in r["id"] else None] for r in crates]}
        for lang in LANGS[1:]:
            out[lang] = [n for (n,) in self.store._rows("SELECT name FROM packages WHERE lang=? ORDER BY downloads DESC, name", (lang,))]
        return out

    def get(self, path, args):
        """(status, JSON, whether it can be kept) for a path under /api/, or None if it isn't one of ours or that part is off."""
        parts = path.strip("/").split("/", 3)
        kind, what, rest = parts[1], parts[2] if len(parts) > 2 else "", parts[3] if len(parts) > 3 else ""
        if path == "/api/history/wanted" and self.book:
            return 200, self.keep("wanted", self.wanted), False
        if kind not in NEEDS or not self.on & set(NEEDS[kind]):
            return None
        one = lambda k, d="": args.get(k, [d])[0]
        try:
            for k in args:
                if k not in ("month", "window", "language", "least", "rev", "sort", "q", "cursor", "limit", "a", "b", "name", "layer") or len(args[k]) != 1 or len(one(k)) > 214:
                    raise Unknown(400, "bad request", f"{k[:40]} can't be used here")
            self.past.pinned(one("rev"))
            for k, most in (("least", 2), ("cursor", 10 ** 7), ("limit", 100)):
                if one(k) and not (one(k).isdecimal() and len(one(k)) < 9 and int(one(k)) <= most):
                    raise Unknown(400, "bad request", f"{k} has to be a number up to {most}")
            which = {"window": one("window", "365"), "scope": one("language"), "least": int(one("least", "1") or 1)}
            at = {**which, "month": one("month")}
            keep = bool(one("rev"))
            if kind == "history":
                if what == "manifest":
                    return 200, self.past.manifest(), False
                if what == "births":
                    return 200, self.keep("births", self.past.births), keep
                if what == "frame":
                    if one("layer", "people") == "links":
                        return 200, self.past.edges(one("month")), keep
                    return 200, self.past.layer(**at), keep
                if what == "diff":
                    if not one("a") or not one("b"):
                        raise Unknown(400, "bad request", "a and b have to be months")
                    return 200, self.past.diff(one("a"), one("b"), **which), keep
                if what == "package":
                    return 200, self.past.package(one("language"), one("name"), one("month")), keep
            if kind == "people":
                if what == "summary":
                    return 200, self.past.summary(one("sort", "repos"), one("q"), int(one("cursor", "0") or 0), int(one("limit", "25") or 25), **at), keep
                if what == "account" and re.fullmatch(r"\d{1,12}", rest):
                    return 200, self.past.account(rest, **at), keep
                if what == "repo" and rest:
                    return 200, self.past.repo(rest, **at), keep
            if path == "/api/proofs/index":
                return 200, self.keep("index", self.past.index), keep
            if kind == "proofs" and re.fullmatch(r"[0-9a-f]{16}", what) and not rest:
                return 200, self.past.proof(what), keep
            raise Unknown(404, "not found", "not found")
        except Unknown as e:
            return e.code, e.body, False

    def keep(self, name, make):
        with self.lock:
            had = self.kept.get(name)
            if not had or had[0] != self.past.rev or time.monotonic() - had[1] > 600:
                had = self.kept[name] = self.past.rev, time.monotonic(), make()
            return had[2]


def fetch(name, to=None, most=100_000):
    """A small file's bytes, or a large one written to `to`."""
    with urllib.request.urlopen(urllib.request.Request(FROM + name, headers={"User-Agent": "rattle5"}), timeout=60) as r:
        if to is None:
            data = r.read(most + 1)
            if len(data) > most:
                raise ValueError("too large")
            return data
        n, h = 0, hashlib.sha256()
        with open(to, "wb") as f:
            while some := r.read(1 << 20):
                n += len(some)
                if n > most:
                    raise ValueError("too large")
                h.update(some)
                f.write(some)
        return h.hexdigest()


class Taker(threading.Thread):
    def __init__(self, past, log=lambda *a: None, read=fetch):
        super().__init__(daemon=True)
        self.past, self.log, self.read, self.had, self.asked = past, log, read, None, None

    def leave_out(self):
        """Someone was added to the file of those who asked: take them out of the copy that's here, without waiting for the next one."""
        now = self.past._asked()
        mark, had = self.past.folder / "asked", self.asked
        name = hashlib.sha256(json.dumps(now).encode()).hexdigest()
        had = had or (mark.read_text() if mark.is_file() else hashlib.sha256(json.dumps(([], [])).encode()).hexdigest())
        if name != had and self.past.db:
            self.past.adopt(self.past.folder / "history.db")
            self.log("history the list of who asked to be left out changed, and the record follows it", "ok", "history")
        mark.write_text(name)
        self.asked = name

    def look(self):
        try:
            about = json.loads(self.read("history.json"))
        except urllib.error.HTTPError as e:
            if e.code == 404:                       # nothing has been collected yet
                return False
            raise
        mark = self.past.folder / "taken.json"
        self.had = self.had or (json.loads(mark.read_text()).get("sha256") if mark.is_file() else None)
        if about["sha256"] == self.had:
            return False
        packed, plain = self.past.folder / "new.gz", self.past.folder / "new.db"
        try:
            if self.read("history.db.gz", packed, MOST) != about["sha256"]:
                raise ValueError("the record doesn't match its hash")          # it may be being replaced right now; the next look gets it
            n = 0
            with gzip.open(packed, "rb") as f, open(plain, "wb") as out:
                while some := f.read(1 << 20):
                    n += len(some)
                    if n > MOST:
                        raise ValueError("too large")
                    out.write(some)
            self.past.adopt(plain)
        finally:
            for x in (packed, plain):
                x.unlink(missing_ok=True)
        mark.write_text(json.dumps(about))
        self.had = about["sha256"]
        self.log("history a new copy of the dated record is in place", "ok", "history")
        return True

    def run(self):
        while True:
            try:
                self.leave_out()
                self.look()
                self.past.warm()
            except Exception as e:
                self.log(f"error   history: {type(e).__name__}: {str(e)[:120]}", "high", "error")
            time.sleep(EVERY)
