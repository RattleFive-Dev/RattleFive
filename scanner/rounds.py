"""Rounds of the holders' vote: when each one ends, what it picked, and what became of every pick.

A round has a deadline that is published before anyone votes and never moves. After it nobody can vote or take a vote back. Counting reads
every voter's balance again; if one can't be read, the round waits as it is and is tried again. The count, the picks and the opening of the
next round are one transaction. Then the votes are deleted, and with them the wallets. A pick keeps the version that was voted on for good.

    python -m scanner.rounds status  --db PATH      the open round and the last ones
    python -m scanner.rounds dry-run --db PATH      what counting now would pick, without names of voters. Changes nothing
    python -m scanner.rounds count   --db PATH      count the round if its deadline has passed. The site does this by itself
    python -m scanner.rounds waiting --db PATH      picks that have no answer yet
    python -m scanner.rounds back    --db PATH      make the tables fit the program from before 29 December 2026. Stop the site first
"""
import collections
import datetime
import json
import re
import time

from .ballots import LANES, join, split

try:
    from zoneinfo import ZoneInfo
except ImportError:                                     # pragma: no cover
    ZoneInfo = None

SCHEDULE = "weekly fri 17:00 America/Los_Angeles"       # RATTLE5_ROUNDS replaces it, for example "daily 02:00 UTC" or "paused"
NOTICE = 72 * 3600                  # the first deadline after a new installation is at least this far away, except when votes are counted at BEFORE, as they always were
BEFORE = "daily 02:00 utc"
LEASE = 900                         # a count that was cut off can be taken over after this many seconds
RETRIES = 3                         # nights that a pick without an answer is tried again
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FINAL = {"verified": "verified", "partial": "passed", "no functions": "passed", "bundled program": "passed", "turned down": "turned_down", "needs more": "no_fair_answer", "proved": "proved", "not proved": "not_proved", "not tried": "no_fair_answer"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY, opens_at REAL, closes_at REAL, zone TEXT NOT NULL, rules TEXT NOT NULL, status TEXT NOT NULL,   -- open, counting, delayed, closed
    leased_at REAL, counted_at REAL, voters INTEGER, dropped INTEGER, votes INTEGER, reason TEXT NOT NULL DEFAULT '', left_out TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS picks (round INTEGER, crate TEXT, version TEXT, votes INTEGER, at REAL, PRIMARY KEY (round, crate));
CREATE TABLE IF NOT EXISTS pick_runs (round INTEGER, crate TEXT, file TEXT, answer TEXT, compiler TEXT, error TEXT, seconds REAL, at REAL, PRIMARY KEY (round, crate, file));
"""
ROUND_COLUMNS = {"ballots": "TEXT NOT NULL DEFAULT ''"}         # what could be voted on besides Rust packages, as in RATTLE5_BALLOTS
COLUMNS = {"place": "INTEGER", "sha256": "TEXT", "state": "TEXT NOT NULL DEFAULT 'queued'", "answered_at": "REAL"}
PICK = ("round", "crate", "version", "votes", "at", *COLUMNS)


class Schedule:
    """When rounds end. Wall-clock time in one zone, so a change of the clocks doesn't move it for the people there."""

    def __init__(self, text=SCHEDULE):
        self.text, m = text.strip(), re.fullmatch(r"(?:(daily)|weekly (mon|tue|wed|thu|fri|sat|sun)) ([01]\d|2[0-3]):([0-5]\d) (\S+)", text.strip().lower() if text else "")
        self.paused = not m
        if m:
            zone = self.text.split()[-1]
            self.day, self.hour, self.minute, self.zone = (None if m[1] else DAYS.index(m[2])), int(m[3]), int(m[4]), zone
            self.tz = datetime.timezone.utc if zone.upper() == "UTC" else ZoneInfo(zone)
        else:
            self.zone = "UTC"

    def after(self, t):
        """The first deadline later than `t`, or None if rounds are paused."""
        if self.paused:
            return None
        day = datetime.datetime.fromtimestamp(t, self.tz).date()
        for i in range(9):
            d = day + datetime.timedelta(days=i)
            if self.day is None or d.weekday() == self.day:
                at = datetime.datetime(d.year, d.month, d.day, self.hour, self.minute, tzinfo=self.tz).timestamp()
                if at > t:
                    return at


def fingerprint(crate, version):
    """The hash that crates.io publishes for a release, or None if it can't be asked now."""
    from rattle_stage.evidence import published
    try:
        return published(crate, version)
    except Exception:
        return None


class Rounds:
    def __init__(self, registry, schedule=None, clock=time.time, fingerprint=fingerprint, ballots=""):
        self.ballots = ballots                  # for the rounds that open from now on. An open one keeps its own
        self.reg, self.schedule, self.clock, self.fingerprint = registry, schedule or Schedule(), clock, fingerprint
        with registry.lock:
            registry.db.executescript(SCHEMA)
            for table, columns in (("picks", COLUMNS), ("rounds", ROUND_COLUMNS)):
                have = {r[1] for r in registry.db.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in have:
                        registry.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            if registry.db.execute("SELECT 1 FROM sqlite_master WHERE name='picks_kept'").fetchone():      # we went back to the program before this one, and now forward again
                names = ", ".join(PICK)
                registry.db.execute(f"INSERT OR REPLACE INTO picks ({names}) SELECT {names} FROM picks_kept")
                registry.db.execute("DROP TABLE picks_kept")
            registry.db.commit()
        n, notice = registry.get_meta("holder_round") or 1, 0 if self.schedule.text.lower() == BEFORE else NOTICE
        with registry.lock:                     # rounds from before this table: only what is known about them
            for (old, at) in registry.db.execute("SELECT round, MAX(at) FROM picks WHERE round < ? AND round NOT IN (SELECT id FROM rounds) GROUP BY round", (n,)).fetchall():
                registry.db.execute("INSERT INTO rounds (id, zone, rules, status, counted_at, reason) VALUES (?, 'UTC', '', 'closed', ?, 'Its times and totals were not recorded.')", (old, at))
            registry.db.execute("UPDATE rounds SET status='closed', counted_at=(SELECT MAX(at) FROM picks WHERE round=rounds.id), reason='The program before this one counted it. Its totals were not recorded.' WHERE id<? AND status!='closed'", (n,))
            if not registry.db.execute("SELECT 1 FROM rounds WHERE id=?", (n,)).fetchone():
                self._open(n, None, self.schedule.after(self.clock() + notice))
            if not self.schedule.paused:        # a round from when rounds were paused gets its deadline now, with notice. One that has a deadline keeps it
                registry.db.execute("UPDATE rounds SET closes_at=?, zone=?, rules=? WHERE id=? AND closes_at IS NULL AND status='open'", (self.schedule.after(self.clock() + notice), self.schedule.zone, self.schedule.text, n))
            registry.db.commit()

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    def _open(self, n, opens, closes):
        self.reg.db.execute("INSERT INTO rounds (id, opens_at, closes_at, zone, rules, status, ballots) VALUES (?,?,?,?,?,'open',?)", (n, opens, closes, self.schedule.zone, self.schedule.text, self.ballots))

    # ---- the open round ----
    @property
    def number(self):
        return self.reg.get_meta("holder_round") or 1

    def now(self):
        """The open round as the page shows it."""
        n = self.number
        opens, closes, zone, rules, status, reason, ballots = self._rows("SELECT opens_at, closes_at, zone, rules, status, reason, ballots FROM rounds WHERE id=?", (n,))[0]
        over = closes is not None and self.clock() >= closes
        return {"round": n, "opens_at": opens, "closes_at": closes, "zone": zone, "rules": rules, "voting": status == "open" and closes is not None and not over, "status": "paused" if closes is None else "counting" if status == "open" and over else status, "reason": reason, "ballots": ballots}

    def due(self):
        r = self.now()
        return r["closes_at"] is not None and self.clock() >= r["closes_at"]

    # ---- counting ----
    def take(self):
        """Claim the count. True for exactly one caller, also when there are several processes."""
        now, n = self.clock(), self.number
        with self.reg.lock:
            got = self.reg.db.execute("UPDATE rounds SET status='counting', leased_at=? WHERE id=? AND closes_at<=? AND (status IN ('open','delayed') OR (status='counting' AND leased_at<?))",
                                      (now, n, now, now - LEASE)).rowcount
            self.reg.db.commit()
        return got == 1

    def delay(self, n, why):
        with self.reg.lock:
            self.reg.db.execute("UPDATE rounds SET status='delayed', reason=? WHERE id=? AND status='counting'", (why, n))
            self.reg.db.commit()

    def finish(self, n, voters, dropped, votes, picks, left_out, reason=""):
        """`picks` is [(crate, version, votes)], best first. All of it happens or none of it."""
        now, places = self.clock(), collections.Counter()
        marks = [None if split(c)[0] in ("python", "javascript", "project") else self.fingerprint(split(c)[1], v) for c, v, _ in picks]
        rows = []
        for (c, v, k), sha in zip(picks, marks):                          # every ballot has its own first place
            places[split(c)[0]] += 1
            rows.append((n, c, v, k, now, places[split(c)[0]], sha, "chosen" if split(c)[0] == "project" else "queued"))
        with self.reg.lock:
            try:
                done = self.reg.db.execute("UPDATE rounds SET status='closed', counted_at=?, voters=?, dropped=?, votes=?, reason=?, left_out=? WHERE id=? AND status='counting'",
                                           (now, voters, dropped, votes, reason, json.dumps(left_out), n)).rowcount
                if done != 1:
                    raise RuntimeError("another process counted this round")
                self.reg.db.executemany("INSERT INTO picks (round, crate, version, votes, at, place, sha256, state) VALUES (?,?,?,?,?,?,?,?)", rows)
                self.reg.db.execute("DELETE FROM votes WHERE round=?", (n,))
                self._open(n + 1, now, self.schedule.after(now))
                self.reg.db.execute("INSERT OR REPLACE INTO meta VALUES ('holder_round', ?)", (json.dumps(n + 1),))
                self.reg.db.commit()
            except BaseException:
                self.reg.db.rollback()
                raise

    # ---- what became of the picks ----
    def queue(self, lane="rust"):
        """[(name, version), ...] on one ballot still to be checked, in the order of their rounds and places."""
        return [(split(c)[1], v) for c, v in self._rows("SELECT crate, version FROM picks WHERE state='queued' ORDER BY round, place, crate") if split(c)[0] == lane]

    def answer(self, row, file, lane="rust"):
        """Take in one row of a night's results. Only the very release that was picked gets it, and only if its hash is the one that was frozen."""
        crate = join(lane, row["crate"])
        for n, sha, state in self._rows("SELECT round, sha256, state FROM picks WHERE crate=? AND version=?", (crate, row["version"])):
            if self._rows("SELECT 1 FROM pick_runs WHERE round=? AND crate=? AND file=?", (n, crate, file)):
                continue
            same = not sha or not row.get("sha256") or sha == row["sha256"]
            group = row["group"] if same else "other files"
            with self.reg.lock:
                self.reg.db.execute("INSERT INTO pick_runs VALUES (?,?,?,?,?,?,?,?)", (n, crate, file, group, str(row.get("compiler") or ""), str(row.get("error") or "")[:300], row.get("seconds") if isinstance(row.get("seconds"), (int, float)) else None, self.clock()))
                tries = self.reg.db.execute("SELECT COUNT(*) FROM pick_runs WHERE round=? AND crate=?", (n, crate)).fetchone()[0]
                new = FINAL.get(group) or ("no_answer" if tries >= RETRIES else None)
                if state == "queued" and new:
                    self.reg.db.execute("UPDATE picks SET state=?, answered_at=?, sha256=COALESCE(sha256, ?) WHERE round=? AND crate=?", (new, self.clock(), row.get("sha256") if same else None, n, crate))
                self.reg.db.commit()

    def of(self, crate):
        """The rounds that picked something, with the version each time. `crate` is its key on the ballot."""
        return [{"round": n, "version": v, "state": s, "votes": k} for n, v, s, k in self._rows("SELECT round, version, state, votes FROM picks WHERE crate=? ORDER BY round", (crate,))]

    # ---- the archive ----
    def past(self, page=1, per=10):
        """Every round that was counted, newest first, the empty ones too."""
        total = self._rows("SELECT COUNT(*) FROM rounds WHERE status='closed'")[0][0]
        pages = max(1, -(-total // per))
        page = min(max(1, page), pages)
        rows = self._rows("SELECT id FROM rounds WHERE status='closed' ORDER BY id DESC LIMIT ? OFFSET ?", (per, (page - 1) * per))
        return {"total": total, "page": page, "pages": pages, "rounds": [self.one(n) for (n,) in rows]}

    def one(self, n):
        """The record of a counted round, or None."""
        found = self._rows("SELECT opens_at, closes_at, zone, rules, status, counted_at, voters, dropped, votes, reason, left_out FROM rounds WHERE id=? AND status='closed'", (n,))
        if not found:
            return None
        r = dict(zip(("opens_at", "closes_at", "zone", "rules", "status", "counted_at", "voters", "dropped", "votes", "reason", "left_out"), found[0]))
        picks = []
        for crate, version, votes, place, sha, state, at in self._rows("SELECT crate, version, votes, place, sha256, state, answered_at FROM picks WHERE round=? ORDER BY place, votes DESC, crate", (n,)):
            runs = [dict(zip(("file", "answer", "compiler", "error", "seconds", "at"), x)) for x in self._rows("SELECT file, answer, compiler, error, seconds, at FROM pick_runs WHERE round=? AND crate=? ORDER BY at", (n, crate))]
            picks.append({"name": split(crate)[1], "lane": split(crate)[0], "version": version, "votes": votes, "place": place, "sha256": sha, "state": state, "answered_at": at, "runs": runs})
        picks.sort(key=lambda p: LANES.index(p["lane"]))
        return {"round": n, **r, "left_out": json.loads(r["left_out"]), "picks": picks, "answered": sum(p["state"] not in ("queued", "chosen") for p in picks)}


def back(db):
    """Going back to the program before rounds had deadlines: it can only count into a picks table without our columns. What they hold is kept beside it,
    and comes back when this program starts again. That program knows no other ballots, so it refuses while there are votes on them."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM votes WHERE crate LIKE '%:%'").fetchone():
            raise ValueError("there are votes on other ballots, which the old program would count as Rust packages. Set RATTLE5_ROUNDS=paused instead")
        if {r[1] for r in db.execute("PRAGMA table_info(picks)")} != set(PICK):
            raise ValueError("the tables fit the old program already")
        db.execute("ALTER TABLE picks RENAME TO picks_kept")
        db.execute("CREATE TABLE picks (round INTEGER, crate TEXT, version TEXT, votes INTEGER, at REAL, PRIMARY KEY (round, crate))")
        db.execute("INSERT INTO picks SELECT round, crate, version, votes, at FROM picks_kept WHERE crate NOT LIKE '%:%'")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def main(args=None):
    import argparse
    import os
    from .book import Book
    from .holders import Holders, No
    from .registry import Registry
    ap = argparse.ArgumentParser(description="Rounds of the holders' vote")
    ap.add_argument("what", choices=("status", "dry-run", "count", "waiting", "back"))
    ap.add_argument("--db", required=True)
    a = ap.parse_args(args)
    if not os.path.isfile(a.db):
        ap.error("there is no such file")
    if a.what == "back":
        import sqlite3
        db = sqlite3.connect(a.db, isolation_level=None)
        try:
            back(db)
        except ValueError as e:
            ap.error(str(e))
        finally:
            db.close()
        return print("The tables fit the old program now.")
    reg = Registry(a.db)
    h = Holders(reg, Book(reg))
    if a.what == "status":
        out = {"now": h.rounds.now(), "votes": len(h._rows("SELECT 1 FROM votes WHERE round=?", (h.round,))), "past": h.rounds.past(1, 5)["rounds"]}
    elif a.what == "waiting":
        out = [{"ballot": lane, "crate": c, "version": v} for lane in LANES for c, v in h.rounds.queue(lane)]
    else:
        try:
            out = h.preview() if a.what == "dry-run" else h.close()
        except No as e:
            out = {"not counted": str(e)}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
