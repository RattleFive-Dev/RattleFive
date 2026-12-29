"""The site's half of the nightly run. The other half is in nightly/ and runs on GitHub's machines.

Each night the job on GitHub asks this site what is waiting (/api/nightly), checks it, and puts the results in the public repo. This thread
looks there for files that it hasn't taken in yet. So GitHub needs no password for the site, and every result here can be read there.

    evidence/nightly/index.txt      one line for each file: its path and its SHA-256
    evidence/nightly/DAY.jsonl      what Rattle's compiler said about crates, sorted by compiler/sort_results.py
    quixote/results/DAY.jsonl       what Quixote said about Python packages
    hail/results/DAY.jsonl          what Hail said about JavaScript packages
    evidence/linked/DAY.jsonl       what Rattle said about crates checked together with the ones they need
    evidence/repaired/DAY.jsonl     what Rattle said about copies with our edits, never about the crates as published

It also counts the holders' round when its deadline has passed. See rounds.py.
"""
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

from history import counts

from .book import plain

REPO = "https://raw.githubusercontent.com/RattleFive-Dev/RattleFive/main/"
INDEX = "evidence/nightly/index.txt"
LINE = re.compile(r"((evidence/nightly|evidence/linked|evidence/repaired|quixote/results|hail/results)/(\d{4}-\d\d-\d\d)(?:-\d{1,3})?\.jsonl) ([0-9a-f]{64})")
LANGUAGE = {"quixote/results": "python", "hail/results": "javascript"}
SIDE = {"evidence/linked": "linked", "evidence/repaired": "repaired"}
MOST_CRATES, MOST_PACKAGES = 1600, 800      # for one night, and for each of Python and JavaScript
LIMIT = 20_000_000
LOOK_EVERY = 15 * 60
STARTS_AT = 3 * 3600 + 23 * 60               # when the job on GitHub starts, in seconds after midnight UTC. See .github/workflows/nightly.yml
LATE = 30 * 3600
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
        self.looked_at, self.trouble = None, ""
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
                rows.sort(key=lambda r: (-(r["downloads"] or 0), r["name"]))
                picks = self.holders.rounds.queue()          # at the version that was voted on, even if there's a newer one
                every = list(dict.fromkeys([*picks, *((r["name"], r["version"]) for r in rows)]))
                self.kept = self.clock(), {"rattle": self.commit, "waiting": len(rows), "picked": len(picks), "rust": [list(x) for x in every[:MOST_CRATES]],
                                           **{lang: [list(x) for x in dict.fromkeys([*self.holders.rounds.queue(lang), *map(tuple, self.store.to_prove(lang, MOST_PACKAGES))])][:MOST_PACKAGES] for lang in ("python", "javascript")},
                                           **{lane: [list(x) for x in self.holders.rounds.queue(lane)] for lane in ("linked", "repaired")}}
            return self.kept[1]

    def status(self):
        """The answer to /api/status: when each step last did something, so that a step which stopped can be told from one with nothing to do."""
        last = lambda sql, *a: self.reg.db.execute(sql, a).fetchone()[0]
        with self.reg.lock:
            scanned, checked = last("SELECT MAX(scanned_at) FROM repos"), last("SELECT MAX(checked_at) FROM proofs WHERE status != 'error'")
            read = last("SELECT MAX(at) FROM packages")
        now, took, files = self.clock(), self.reg.get_meta("nightly_took"), self.reg.get_meta("nightly_done") or []
        work = self.work()
        late = took and now - took > LATE and (work["waiting"] or work["picked"])
        day = now - now % 86400
        return {"now": now, "last_scan": scanned, "last_package_read": read, "last_rattle_answer": checked, "last_results_taken_in": took, "last_results_file": files[-1] if files else None, "last_looked_for_results": self.looked_at,
                "waiting_for_rattle": work["waiting"], "picks_waiting": work["picked"], "next_run": min(t for t in (day + STARTS_AT, day + 86400 + STARTS_AT) if t > now), "round": self.holders.rounds.now(),
                "delay": self.trouble or ("No results have come in for more than a day, though there is work waiting." if late else "")}

    # ---- what came back ----
    def look(self):
        """Take in every file that the repo has and we haven't."""
        try:
            index = self.read(INDEX).decode("ascii")
        except urllib.error.HTTPError as e:
            if e.code == 404:                       # there hasn't been a night yet
                return
            raise
        done, new = self.reg.get_meta("nightly_done") or [], False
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
                for r in rows:
                    good = r["proved"] is True and r["prover"] is True and r["checker"] is True
                    self.holders.rounds.answer({"crate": r["name"], "version": r["version"], "sha256": r.get("sha256"), "error": (r.get("stops") or [""])[0], "group": "proved" if good else "not tried" if r.get("tried") is False else "not proved"}, path, LANGUAGE[folder])
                self.worker.log(f"nightly {len(rows)} {'Python' if folder[0] == 'q' else 'JavaScript'} packages tried, {sum(r['proved'] is True for r in rows)} proved", "ok", "nightly")
            elif folder in SIDE:
                lane = SIDE[folder]
                self.holders.ballots.take(lane, rows, path, self.clock())
                for r in rows:
                    self.holders.rounds.answer(r, path, lane)
                self.worker.log(f"nightly {len(rows)} {'crates checked together with what they need' if lane == 'linked' else 'edited copies checked'}, {sum(r['group'] == 'verified' for r in rows)} passed", "ok", "nightly")
            else:
                self.crates(rows, path)
            done.append(path)
            new = True
            self.reg.set_meta("nightly_done", done)
            self.reg.set_meta("nightly_took", self.clock())
        if new or not self.reg.get_meta("counts"):
            self.tally()

    def tally(self):
        """What the repo's files add up to, for the numbers page. If it can't be read, the page keeps the numbers it has, with their date."""
        try:
            got = counts.valid(self.read("evidence/counts.json").decode("utf-8"))
        except Exception:                           # whatever it was, the results themselves are in
            got = None
        if got:
            self.reg.set_meta("counts", got)

    def crates(self, rows, path=""):
        for row in rows:
            self.holders.rounds.answer(row, path)
            ids = self.book.known("crate", row["crate"])
            r = self.book.records[ids[0]] if ids else None
            if r and r["version"] != row["version"]:                                     # the site shows another release by now
                rep = report(row, self.commit)
                if rep:
                    self.reg.record_release({**rep, "crate": r["name"]})
                    self.book.release({**rep, "crate": r["name"], "at": self.clock()})
                continue
            if not r or r["result"] != "waiting":                                        # it has its answer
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
        """Count the holders' round once its deadline has passed. If a balance can't be read, the votes stay and it's tried again."""
        if self.holders.rounds.due():
            got = self.holders.close()
            self.worker.log(f"holders round {got['round']} counted: " + (f"{len(got['picks'])} packages go first tonight" if got["picks"] else "nobody voted"), "ok", "holders")

    def pools(self):
        """Read what the research pools hold, if payments are on."""
        if self.holders.ballots.projects:
            self.holders.ballots.projects.look()

    def run(self):
        looked = -LOOK_EVERY
        while True:
            for due, do in ((True, self.count), (True, self.pools), (time.monotonic() - looked >= LOOK_EVERY, self.look)):
                if due:
                    try:
                        if do == self.look:
                            looked = time.monotonic()
                        do()
                        if do == self.look:
                            self.looked_at, self.trouble = self.clock(), ""
                    except Exception as e:
                        if do == self.look:
                            self.trouble = "The last results couldn't be taken in. It's tried again every 15 minutes."
                        self.worker.log(f"error   nightly: {type(e).__name__}: {str(e)[:120]}", "high", "error")
                        self.sleep(300)
            self.sleep(60)
