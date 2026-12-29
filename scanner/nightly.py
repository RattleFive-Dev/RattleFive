"""The site's half of the nightly run. The other half is in nightly/ and runs on GitHub's machines.

Each night the job on GitHub asks this site what is waiting (/api/nightly), checks it, and puts the results in the public repo. This thread
looks there for files that it hasn't taken in yet. So GitHub needs no password for the site, and every result here can be read there.

    evidence/nightly/index.txt      one line for each file: its path and its SHA-256
    evidence/nightly/DAY.jsonl      what Rattle's compiler said about crates, sorted by compiler/sort_results.py
    quixote/results/DAY.jsonl       what Quixote said about Python packages
    hail/results/DAY.jsonl          what Hail said about JavaScript packages

It also counts the holders' votes at 02:00 UTC, before the job starts.
"""
import calendar
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

from .book import plain
from .holders import No

REPO = "https://raw.githubusercontent.com/RattleFive-Dev/RattleFive/main/"
INDEX = "evidence/nightly/index.txt"
LINE = re.compile(r"((evidence/nightly|quixote/results|hail/results)/(\d{4}-\d\d-\d\d)(?:-\d{1,3})?\.jsonl) ([0-9a-f]{64})")
LANGUAGE = {"quixote/results": "python", "hail/results": "javascript"}
MOST_CRATES, MOST_PACKAGES = 1600, 800      # for one night, and for each of Python and JavaScript
LIMIT = 20_000_000
LOOK_EVERY = 15 * 60
COUNT_AT = 2                                # the hour, UTC. The job on GitHub starts after 03:00
NO_ANSWER = ("needs more", "no answer")
TURNED_DOWN = ("refused", "unsupported", "open_goals", "axioms")
SCHEMA = "CREATE TABLE IF NOT EXISTS no_answer (crate TEXT, version TEXT, at REAL, PRIMARY KEY (crate, version));"


def fetch(path):
    with urllib.request.urlopen(urllib.request.Request(REPO + path, headers={"User-Agent": "rattle5"}), timeout=30) as r:
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("too large")
    return data


def why(row):
    """Why a pass isn't counted as verified."""
    return {"partial": "it passed with some default features left out, because they need another crate: " + ", ".join(map(str, row.get("left_out") or [])),
            "no functions": "it has no functions of its own to prove anything about",
            "bundled program": "it points to files that ship beside the code, which nothing here checked"}[row["group"]]


def report(row, commit):
    """A row of the results as the registry takes it, or None if it's not one that we know how to read."""
    group, said = row.get("group"), str(row.get("error") or "")[:500]
    if group == "verified" and row.get("compiler") == "passed":
        status, errors = "verified", []
    elif group == "turned down" and row.get("compiler") in TURNED_DOWN:
        status, errors = row["compiler"], [said]
    elif group in ("partial", "no functions", "bundled program") and row.get("compiler") == "passed":
        status, errors = "uncounted", [why(row)[:500]]
    else:
        return None
    seconds = row.get("seconds")
    return {"crate": row["crate"], "version": row["version"], "rung": "R1", "status": status, "errors": errors, "goals": [str(g)[:500] for g in (row.get("goals") or [])[:20]], "axioms": [],
            "features": [str(f)[:100] for f in (row.get("features") or [])[:50]], "seconds": seconds if isinstance(seconds, (int, float)) else None, "rattle_commit": commit, "workspace_sha256": "", "log_tail": ""}


class Nightly(threading.Thread):
    def __init__(self, registry, book, store, holders, worker, commit, read=fetch, clock=time.time, sleep=time.sleep):
        super().__init__(daemon=True)
        self.reg, self.book, self.store, self.holders, self.worker, self.commit = registry, book, store, holders, worker, commit
        self.read, self.clock, self.sleep, self.lock, self.kept = read, clock, sleep, threading.Lock(), (None, None)
        with registry.lock:
            registry.db.executescript(SCHEMA)
            holders.tried.update(registry.db.execute("SELECT crate, version FROM no_answer").fetchall())

    # ---- what is waiting ----
    def work(self):
        """The answer to /api/nightly: what to check tonight. Holders' picks come first, then the most downloaded."""
        with self.lock:
            if self.kept[0] is None or self.clock() - self.kept[0] > 60:
                with self.book.lock:
                    rows = [r for r in self.book.records.values() if r["source"] == "crates" and r["result"] == "waiting"]
                rows = [r for r in rows if not self.holders.was_tried(r)]
                rows.sort(key=lambda r: (not self.holders.rounds_of(r["name"]), -(r["downloads"] or 0), r["name"]))
                self.kept = self.clock(), {"rattle": self.commit, "waiting": len(rows), "rust": [[r["name"], r["version"]] for r in rows[:MOST_CRATES]],
                                           **{lang: self.store.to_prove(lang, MOST_PACKAGES) for lang in ("python", "javascript")}}
            return self.kept[1]

    # ---- what came back ----
    def look(self):
        """Take in every file that the repo has and we haven't."""
        try:
            index = self.read(INDEX).decode("ascii")
        except urllib.error.HTTPError as e:
            if e.code == 404:                       # there hasn't been a night yet
                return
            raise
        done = self.reg.get_meta("nightly_done") or []
        for line in index.splitlines():
            m = LINE.fullmatch(line.strip())
            if not m or m[1] in done:
                continue
            path, folder, day, want = m.groups()
            data = self.read(path)
            if hashlib.sha256(data).hexdigest() != want:
                raise ValueError(f"{path} doesn't match its hash")
            rows = [json.loads(x) for x in data.decode("utf-8").splitlines()]
            if folder in LANGUAGE:
                self.store.take(LANGUAGE[folder], rows, day)
                self.worker.log(f"nightly {len(rows)} {'Python' if folder[0] == 'q' else 'JavaScript'} packages tried, {sum(r['proved'] is True for r in rows)} proved", "ok", "nightly")
            else:
                self.crates(rows)
            done.append(path)
            self.reg.set_meta("nightly_done", done)

    def crates(self, rows):
        for row in rows:
            ids = self.book.known("crate", row["crate"])
            r = self.book.records[ids[0]] if ids else None
            if not r or r["version"] != row["version"] or r["result"] != "waiting":      # it has its answer, or the site shows another release
                continue
            if row["group"] in NO_ANSWER:
                with self.reg.lock:
                    self.reg.db.execute("INSERT OR REPLACE INTO no_answer VALUES (?,?,?)", (r["name"], r["version"], self.clock()))
                    self.reg.db.commit()
                self.holders.tried.add((r["name"], r["version"]))
                continue
            rep = report(row, self.commit)
            if rep:
                rep = {**rep, "full_name": r["id"], "crate": r["name"]}
                changed = self.reg.record_proof(rep)
                if changed:
                    self.worker.rattle_result(rep, changed)
                    self.sleep(0.3)                  # so that the terminal shows them one after another

    # ---- votes ----
    def count(self):
        """Count the holders' votes once a day. If a balance can't be read, nothing changes and it's tried again."""
        now = time.gmtime(self.clock())
        today = calendar.timegm((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0))
        if now.tm_hour != COUNT_AT or self.reg.get_meta("votes_counted") == today:
            return
        try:
            got = self.holders.close()
            self.worker.log(f"holders round {got['round']} counted: {len(got['picks'])} packages go first tonight", "ok", "holders")
        except No as e:
            if str(e) != "no votes to count":         # a balance couldn't be read
                raise
        self.reg.set_meta("votes_counted", today)

    def run(self):
        looked = -LOOK_EVERY
        while True:
            for due, do in ((True, self.count), (time.monotonic() - looked >= LOOK_EVERY, self.look)):
                if due:
                    try:
                        if do == self.look:
                            looked = time.monotonic()
                        do()
                    except Exception as e:
                        self.worker.log(f"error   nightly: {type(e).__name__}: {str(e)[:120]}", "high", "error")
                        self.sleep(300)
            self.sleep(60)
