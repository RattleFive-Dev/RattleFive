"""What visitors paste into the page: turned into a crate or a repository, limited, and lined up for the scan.

Visitors' addresses are only counted, in memory, for an hour. They are never written down or logged.
"""
import collections
import re
import threading
import time

from reach import sources as packages

PER_VISITOR = 6           # new checks an hour from one address; looking up what is already known is free
PER_HOUR = 120            # new checks an hour from everyone
MOST_WAITING = 40
PER_HOLDER = 30           # the same three for people who hold RFIVE (scanner/holders.py), who are counted apart and go first
PER_HOUR_HOLDERS = 240
MOST_HOLDERS_WAITING = 120
KEEP = 3600               # how long an answer to a check can be asked for
SAME_AGAIN = 900          # a check that failed isn't tried again before this

CRATE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
RUST = ("crate", "repo")    # what the Rust scan takes from the line; reach/worker.py takes the rest
REPO = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]{1,100})")


class Refused(Exception):
    """Why something pasted can't be checked, in words for the visitor."""


def parse(text):
    """("crate", name), ("repo", "owner/name"), ("python", name) or ("javascript", name) from a link, or a crate from a name; None if it is none of them."""
    text = text.strip()
    link = re.sub(r"^(?:https?://)?(?:www\.)?", "", text)
    m = re.match(r"(?:crates\.io/crates|lib\.rs/crates|docs\.rs(?:/crate)?)/([^/?#]+)", link)
    if m:
        return ("crate", m[1]) if CRATE.fullmatch(m[1]) else None
    m = re.match(r"pypi\.org/project/([^/?#]+)", link)
    if m:
        return ("python", m[1]) if packages.valid("python", m[1]) else None
    m = re.match(r"npmjs\.com/package/((?:@|%40)[^/?#]+/[^/?#]+|[^/?#]+)", link)
    if m:
        name = m[1].replace("%40", "@")
        return ("javascript", name) if packages.valid("javascript", name) else None
    git = re.match(r"(?:git@github\.com:|ssh://git@github\.com/|github\.com/)([^?#\s]+)", link)
    parts = (git[1] if git else text).strip("/").split("/")
    if len(parts) >= 2 and (git or len(parts) == 2):
        name = parts[1].removesuffix(".git")
        if REPO.fullmatch(f"{parts[0]}/{name}") and name.strip("."):
            return "repo", f"{parts[0]}/{name}"
        return None
    return ("crate", text) if CRATE.fullmatch(text) else None


class Asked:
    def __init__(self, limited=True, clock=time.time):
        self.limited, self.clock, self.lock = limited, clock, threading.Lock()
        self.entries, self.times = collections.OrderedDict(), collections.defaultdict(collections.deque)

    def _count(self, who):
        times, now = self.times[who], self.clock()
        while times and now - times[0] >= 3600:
            times.popleft()
        return times

    def _tidy(self):
        now = self.clock()
        for key in [k for k, e in self.entries.items() if e["state"] in ("done", "failed") and now - e["at"] > KEEP]:
            del self.entries[key]
        for who in [w for w in self.times if not self._count(w)]:
            del self.times[who]

    def submit(self, visitor, kind, name, holder=False):
        """Line it up. Returns (HTTP status, answer). For a holder, visitor is the wallet."""
        key, now = f"{kind}:{packages.key(kind, name) if kind in packages.LANGUAGES else name.lower()}", self.clock()
        with self.lock:
            self._tidy()
            old = self.entries.get(key)
            if old and (old["state"] in ("waiting", "scanning") or (old["state"] == "failed" and now - old["at"] < SAME_AGAIN)):
                old["first"] = old["first"] or holder
                return 200, self._show(old)
            if self.limited:
                mine, everyone = self._count(("holder", visitor) if holder else visitor), self._count(("holder", "") if holder else "")
                each, hour, most = (PER_HOLDER, PER_HOUR_HOLDERS, MOST_HOLDERS_WAITING) if holder else (PER_VISITOR, PER_HOUR, MOST_WAITING)
                if len(mine) >= each:
                    wait = int((3600 - (now - mine[0])) // 60) + 1
                    return 429, {"error": f"That's {each} new checks in an hour, which is the limit for one {'holder' if holder else 'visitor'}. Try again in {wait} minutes."}
                if len(everyone) >= hour or sum(e["state"] == "waiting" and e["first"] == holder for e in self.entries.values()) >= most:
                    return 429, {"error": "The line is full right now. Try again in a little while."}
                mine.append(now)
                everyone.append(now)
            self.entries.pop(key, None)
            self.entries[key] = e = {"key": key, "kind": kind, "name": name, "state": "waiting", "note": "", "ids": [], "at": now, "not_before": 0, "first": holder}
            return 202, self._show(e)

    def _show(self, e):
        out = {k: e[k] for k in ("key", "kind", "name", "state", "note", "ids")}
        if e["state"] == "waiting":
            line = [x["key"] for x in self._line(RUST if e["kind"] in RUST else packages.LANGUAGES)]
            out["place"] = line.index(e["key"]) + 1
        return out

    def _line(self, kinds):
        return sorted((e for e in self.entries.values() if e["state"] == "waiting" and e["kind"] in kinds), key=lambda e: not e["first"])

    def show(self, key):
        with self.lock:
            e = self.entries.get(key)
            return self._show(e) if e else None

    def ready(self, kinds=RUST):
        with self.lock:
            return any(e["state"] == "waiting" and e["kind"] in kinds and e["not_before"] <= self.clock() for e in self.entries.values())

    def next(self, kinds=RUST):
        with self.lock:
            for e in self._line(kinds):
                if e["not_before"] <= self.clock():
                    e.update(state="scanning", note="")
                    return dict(e)

    def _set(self, key, **values):
        with self.lock:
            if key in self.entries:
                self.entries[key].update(at=self.clock(), **values)

    def done(self, key, ids):
        self._set(key, state="done", ids=ids)

    def fail(self, key, why):
        self._set(key, state="failed", note=why)

    def later(self, key, when, why):
        self._set(key, state="waiting", not_before=when, note=why)
