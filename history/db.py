"""The dated record behind the time slider and the People view: a SQLite file of its own, apart from the site's registry.

The collector (collect.py) writes it. The site only ever reads a finished copy, which has a name of its own (`rev`) made from its contents.
"""
import collections
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import threading
import time

from . import people

VERSION = 1
LANGS = ("rust", "python", "javascript")
WINDOWS = {"90": 90, "365": 365, "all": None}
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
CREATE TABLE package (id INTEGER PRIMARY KEY, lang TEXT NOT NULL, name TEXT NOT NULL, read_at INTEGER, state TEXT NOT NULL DEFAULT 'waiting', UNIQUE (lang, name));
CREATE TABLE release (package INTEGER NOT NULL REFERENCES package, version TEXT NOT NULL, at INTEGER NOT NULL, yanked INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (package, version)) WITHOUT ROWID;
CREATE TABLE need (package INTEGER NOT NULL REFERENCES package, name TEXT NOT NULL, kind TEXT NOT NULL, optional INTEGER NOT NULL, target TEXT NOT NULL, range TEXT NOT NULL,
    since INTEGER NOT NULL, until INTEGER, PRIMARY KEY (package, name, kind, optional, target, range, since)) WITHOUT ROWID;   -- what releases declare, from the first that does to the first that doesn't
CREATE INDEX need_name ON need (name);
CREATE TABLE repo (id TEXT PRIMARY KEY, name TEXT NOT NULL, created INTEGER, language TEXT, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',   -- reading, complete, left out, unavailable
    covered_from INTEGER, seen_to INTEGER, cursor TEXT, skipped INTEGER NOT NULL DEFAULT 0, checked_at INTEGER) WITHOUT ROWID;
CREATE TABLE source (package INTEGER PRIMARY KEY REFERENCES package, address TEXT NOT NULL, repo TEXT REFERENCES repo, via TEXT NOT NULL, state TEXT NOT NULL, seen_at INTEGER NOT NULL);   -- waiting, ok, unclear, gone
CREATE INDEX source_repo ON source (repo);
CREATE TABLE person (id TEXT PRIMARY KEY, login TEXT NOT NULL, seen_at INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE merge (repo TEXT NOT NULL REFERENCES repo, number INTEGER NOT NULL, person TEXT NOT NULL REFERENCES person, at INTEGER NOT NULL, PRIMARY KEY (repo, number)) WITHOUT ROWID;
CREATE INDEX merge_at ON merge (at);
CREATE INDEX merge_person ON merge (person, at);
CREATE TABLE proof (id TEXT PRIMARY KEY, package INTEGER NOT NULL REFERENCES package, version TEXT NOT NULL, kind TEXT NOT NULL, answer TEXT NOT NULL, at INTEGER NOT NULL, file TEXT NOT NULL, sha256 TEXT, data TEXT NOT NULL) WITHOUT ROWID;
CREATE INDEX proof_package ON proof (package, at);
"""


def create(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=30)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA secure_delete=ON")               # what's taken out is overwritten, and not only marked as free
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
        db.executescript("PRAGMA page_size=4096;" + SCHEMA)
        db.execute("INSERT INTO meta VALUES ('version', ?)", (str(VERSION),))
    have = int(db.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0])
    if have != VERSION:
        raise RuntimeError(f"the record has version {have}, and this program reads {VERSION}")
    return db


def leave_out(db, ids=(), repos=()):
    """Take accounts or repositories out for good: their links, and the names themselves."""
    for who in ids:
        db.execute("DELETE FROM merge WHERE person=?", (str(who),))
        db.execute("DELETE FROM person WHERE id=?", (str(who),))
    for r in repos:
        db.execute("DELETE FROM merge WHERE repo=?", (str(r),))
        db.execute("UPDATE repo SET state='left out', reason='taken out on request', name='' WHERE id=?", (str(r),))
        db.execute("UPDATE source SET repo=NULL, state='unclear', address='' WHERE repo=?", (str(r),))
    db.execute("DELETE FROM person WHERE id NOT IN (SELECT person FROM merge)")


class Unknown(Exception):
    """Asked for something that isn't here. `code` is the HTTP status, and `reason` is for programs."""

    def __init__(self, code, reason, text, **more):
        super().__init__(text)
        self.code, self.body = code, {"error": text, "reason": reason, **more}


class Past:
    """Reads one finished copy. The site, the command line and the agents all ask here."""

    def __init__(self, folder, left_out=None, clock=time.time):
        self.folder, self.left_out, self.clock, self.lock = pathlib.Path(folder), left_out, clock, threading.RLock()
        self.db, self.rev, self.frames, self.about_all = None, None, collections.OrderedDict(), None
        self.folder.mkdir(parents=True, exist_ok=True)
        if (self.folder / "history.db").is_file():
            self.open()

    # ---- which copy ----
    def adopt(self, file):
        """Put a new copy in the place of the old one, without the people who asked to be left out. Readers see the old one or the new one, never a mix."""
        new = self.folder / "next.db"
        shutil.copyfile(file, new)
        db = sqlite3.connect(new, isolation_level=None)
        db.execute("PRAGMA secure_delete=ON")
        try:
            if db.execute("SELECT value FROM meta WHERE key='version'").fetchone() != (str(VERSION),):
                raise RuntimeError("the new copy has another version")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or not db.execute("SELECT 1 FROM package LIMIT 1").fetchone():
                raise RuntimeError("the new copy is damaged or empty")
            leave_out(db, *self._asked())
        finally:
            db.close()
        with self.lock:
            if self.db:
                self.db.close()
                self.db = None
            os.replace(new, self.folder / "history.db")
            self.open()

    def _asked(self):
        """The file of those who asked: lines of `account ID` and `repository ID`. It stays on the server."""
        lines = [x.split() for x in pathlib.Path(self.left_out).read_text("utf-8").splitlines()] if self.left_out else []      # if it can't be read, no new copy is taken in
        return [x[1] for x in lines if len(x) == 2 and x[0] == "account"], [x[1] for x in lines if len(x) == 2 and x[0] == "repository"]

    def open(self):
        file = self.folder / "history.db"
        with self.lock:
            self.db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
            h = hashlib.sha256()
            with open(file, "rb") as f:
                while some := f.read(1 << 20):
                    h.update(some)
            self.rev = h.hexdigest()[:12]
            self.frames.clear()

    def rows(self, sql, args=()):
        with self.lock:
            if not self.db:
                raise Unknown(503, "no record yet", "The dated record hasn't been collected yet.")
            return self.db.execute(sql, args).fetchall()

    def pinned(self, rev):
        if rev and rev != self.rev:
            raise Unknown(410, "withdrawn", "That copy of the record was replaced by a newer one.", rev=self.rev)

    # ---- what there is ----
    def meta(self, key):
        found = self.rows("SELECT value FROM meta WHERE key=?", (key,))
        return json.loads(found[0][0]) if found else None

    def warm(self):
        """Work out what every visitor asks for first, so that nobody waits for it."""
        if self.db:
            self.manifest()
            self.frame()

    def manifest(self):
        with self.lock:
            if self.about_all and self.about_all["rev"] == self.rev:
                return self.about_all
        out = self._manifest()
        with self.lock:
            self.about_all = out
        return out

    def _manifest(self):
        until = self.meta("until") or 0
        first = lambda sql: (self.rows(sql)[0][0])
        starts = {"software": first("SELECT MIN(at) FROM release"), "people": first("SELECT MIN(at) FROM merge"), "proofs": first("SELECT MIN(at) FROM proof")}
        known = dict(self.rows("SELECT state, COUNT(*) FROM repo GROUP BY state"))
        packages = {lang: dict(self.rows("SELECT state, COUNT(*) FROM package WHERE lang=? GROUP BY state", (lang,))) for lang in LANGS}
        read = self.rows("SELECT covered_from, seen_to FROM repo WHERE covered_from IS NOT NULL")
        by = {m: n for m in (people.months(people.month_of(min(a for a, _ in read)), people.month_of(until)) if read else ()) if (n := sum(a < people.cutoff(m) and (b or 0) >= min(until, people.cutoff(m)) for a, b in read))}
        return {"rev": self.rev, "people_months": by, "until": until, "now_month": people.month_of(until), "layers": {k: {"first_month": people.month_of(v) if v else None} for k, v in starts.items()}, "windows": list(WINDOWS),
                "packages": packages, "repos": known, "mapped_packages": self.rows("SELECT COUNT(*) FROM source WHERE state='ok'")[0][0], "metric_version": VERSION,
                "says": "Built from today's public records and the dates in them. A package's place on the map, its downloads and the repository it names are today's."}

    def births(self):
        """For each language: the packages, the month each was first published, and the months when a check first passed or turned it down. Months count from January 2000."""
        n = lambda t: None if t is None else int(people.month_of(t)[:4]) * 12 + int(people.month_of(t)[5:]) - 1 - 24000
        out = {}
        for lang in LANGS:
            rows = self.rows("SELECT p.name, (SELECT MIN(at) FROM release WHERE package=p.id), (SELECT MIN(at) FROM proof WHERE package=p.id AND answer IN ('verified','proved')), (SELECT MIN(at) FROM proof WHERE package=p.id) FROM package p WHERE lang=? ORDER BY p.name", (lang,))
            out[lang] = {"names": [r[0] for r in rows], "first": [n(r[1]) for r in rows], "verified": [n(r[2]) for r in rows], "checked": [n(r[3]) for r in rows]}
        return {"rev": self.rev, **out}

    # ---- one moment ----
    def moment(self, month, window):
        until = self.meta("until") or 0
        if window not in WINDOWS:
            raise Unknown(400, "bad window", "window has to be 90, 365 or all")
        if not month:
            end, month, live = until, people.month_of(until), True
        else:
            if len(month) != 7 or month[4] != "-" or not (month[:4] + month[5:]).isdecimal() or not "01" <= month[5:] <= "12" or not "1990" <= month[:4] <= "2100":
                raise Unknown(400, "bad month", "month has to look like 2025-12")
            end, live = people.cutoff(month), False
            if end > until:
                if month != people.month_of(until):
                    raise Unknown(404, "not yet", "There is no record for that month yet.")
                end, live = until, True
        return {"month": month, "cutoff": end, "from": end - WINDOWS[window] * 86400 if WINDOWS[window] else None, "window": window, "live": live}

    def frame(self, month="", window="365", scope="", least=1):
        if scope and scope not in LANGS:
            raise Unknown(400, "bad scope", "language has to be rust, python or javascript")
        if least not in (1, 2):
            raise Unknown(400, "bad minimum", "least has to be 1 or 2")
        at = self.moment(month, window)
        key = (self.rev, at["cutoff"], window, scope, least)
        with self.lock:
            if key in self.frames:
                self.frames.move_to_end(key)
                return self.frames[key]
        langs, names = collections.defaultdict(set), collections.defaultdict(list)
        for repo, lang, name in self.rows("SELECT s.repo, p.lang, p.name FROM source s JOIN package p ON p.id=s.package WHERE s.state='ok' AND EXISTS (SELECT 1 FROM release WHERE package=p.id AND at<?) ORDER BY p.lang, p.name", (at["cutoff"],)):
            langs[repo].add(lang)
            names[repo].append((lang, name))
        repos = {r[0]: {"name": r[1], "created": r[2], "from": r[3], "to": r[4]} for r in self.rows("SELECT id, name, created, covered_from, seen_to FROM repo WHERE state IN ('reading', 'complete')") if r[0] in langs and (not scope or scope in langs[r[0]])}
        merges = {(who, repo): n for who, repo, n in self.rows("SELECT person, repo, COUNT(*) FROM merge WHERE at>=? AND at<? GROUP BY person, repo", (at["from"] or 0, at["cutoff"])) if repo in repos}
        whole = {i for i, r in repos.items() if r["from"] is not None and r["from"] <= max(at["from"] or 0, r["created"] or 0) and (r["to"] or 0) >= at["cutoff"]}
        rows, total, links, team = people.measure(merges, langs, least)
        out = {**at, "rev": self.rev, "scope": scope, "least": least, "rows": rows, "total": total, "links": links, "team": team, "merges": merges, "repos": repos, "names": names, "whole": whole}
        with self.lock:
            self.frames[key] = out
            while len(self.frames) > 10:
                self.frames.popitem(last=False)
        return out

    @staticmethod
    def about(f):
        return {k: f[k] for k in ("rev", "month", "cutoff", "from", "window", "live", "scope", "least")} | {"metric_version": VERSION, "coverage": {"repos": len(f["repos"]), "read_for_the_whole_period": len(f["whole"])}, "total": f["total"]}

    def logins(self, ids):
        ids, out = list(ids), {}
        for i in range(0, len(ids), 500):
            some = ids[i:i + 500]
            out.update(self.rows(f"SELECT id, login FROM person WHERE id IN ({','.join('?' * len(some))})", some))
        return out

    # ---- answers ----
    def layer(self, **q):
        """What the map needs for one month: each repository with the packages it holds and how many accounts and merges it had."""
        f, n = self.frame(**q), collections.Counter()
        for (_, repo), k in f["merges"].items():
            n[repo] += k
        return {**self.about(f), "repos": [{"id": r, "name": f["repos"][r]["name"], "accounts": len(f["team"].get(r, ())), "merges": n[r], "whole": r in f["whole"], "packages": f["names"][r]} for r in sorted(f["repos"], key=lambda r: (-len(f["team"].get(r, ())), r))]}

    def summary(self, sort="repos", q="", start=0, per=25, **which):
        f = self.frame(**which)
        if sort not in ("repos", "merges", "co", "reach", "bridges"):
            raise Unknown(400, "bad sort", "sort has to be repos, merges, co, reach or bridges")
        rows, want = f["rows"], q.strip().lower()[:60]
        ids = [i for (i,) in self.rows("SELECT id FROM person WHERE instr(lower(login), ?)", (want,)) if i in rows] if want else list(rows)
        ids.sort(key=lambda i: (-rows[i][sort], -rows[i]["repos"], -rows[i]["merges"], int(i)))
        some, per = ids[start:start + min(per, 100)], min(per, 100)
        logins = self.logins(some)
        return {**self.about(f), "sort": sort, "matching": len(ids), "next": start + per if start + per < len(ids) else None, "rows": [{"id": i, "login": logins.get(i, ""), **rows[i]} for i in some]}

    def account(self, who, **which):
        f, found = self.frame(**which), self.rows("SELECT login, seen_at FROM person WHERE id=?", (who,))
        if not found:
            raise Unknown(404, "no evidence", "There is no record for that account.")
        first = self.rows("SELECT MIN(at) FROM merge WHERE person=?", (who,))[0][0]
        mine = sorted(f["links"].get(who, ()), key=lambda r: (-f["merges"][who, r], r))
        repos = []
        for r in mine[:100]:
            prs = self.rows("SELECT number, at FROM merge WHERE person=? AND repo=? AND at>=? AND at<? ORDER BY at DESC LIMIT 5", (who, r, f["from"] or 0, f["cutoff"]))
            repos.append({"id": r, "name": f["repos"][r]["name"], "merges": f["merges"][who, r], "whole": r in f["whole"], "packages": f["names"][r], "pull_requests": [{"number": n, "at": at} for n, at in prs]})
        near = together(f, who)
        logins = self.logins([x[0] for x in near])
        return {**self.about(f), "id": who, "login": found[0][0], "first_seen": first, "numbers": f["rows"].get(who), "repos": repos, "more_repos": max(0, len(mine) - 100),
                "with": [{"id": o, "login": logins.get(o, ""), "weight": w, "repos": [f["repos"][r]["name"] for r in shared[:10]]} for o, w, shared in near]}

    def repo(self, key, **which):
        """A repository by its number, or the one that holds a package: `rust/adler2`."""
        f = self.frame(**which)
        if "/" in key:
            lang, name = key.split("/", 1)
            found = self.rows("SELECT s.repo, s.state FROM source s JOIN package p ON p.id=s.package WHERE p.lang=? AND p.name=?", (lang, name))
            if not found or found[0][1] != "ok":
                raise Unknown(404, "no repository", "We don't know which public repository this package comes from." if not found or found[0][1] in ("gone", "unclear") else "We haven't read this package's repository yet.")
            key = found[0][0]
        r = f["repos"].get(key)
        if not r:
            raise Unknown(404, "no evidence", "There is no record of that repository for this date.")
        team = sorted(f["team"].get(key, ()), key=lambda w: (-f["merges"][w, key], int(w)))
        logins = self.logins(team[:100])
        return {**self.about(f), "id": key, "name": r["name"], "created": r["created"], "read_from": r["from"], "read_to": r["to"], "whole": key in f["whole"], "packages": f["names"][key], "accounts": len(team),
                "people": [{"id": w, "login": logins.get(w, ""), "merges": f["merges"][w, key], "repos": f["rows"][w]["repos"]} for w in team[:100]]}

    def package(self, lang, name, month=""):
        """Every release with its date, the checks on each, and what it needed at a moment."""
        found = self.rows("SELECT id, state FROM package WHERE lang=? AND name=?", (lang, name))
        if not found:
            raise Unknown(404, "no evidence", "There is no dated record of that package yet.")
        n, state = found[0]
        at = self.moment(month, "all")
        releases = self.rows("SELECT version, at, yanked FROM release WHERE package=? ORDER BY at DESC, version DESC", (n,))
        proofs = collections.defaultdict(list)
        for i, v, kind, answer, t, sha in self.rows("SELECT id, version, kind, answer, at, sha256 FROM proof WHERE package=? ORDER BY at DESC", (n,)):
            proofs[v].append({"id": i, "kind": kind, "answer": answer, "at": t, "sha256": sha})
        then = next((v for v, t, y in releases if t < at["cutoff"] and not y), None) or next((v for v, t, _ in releases if t < at["cutoff"]), None)
        needs = [dict(zip(("name", "kind", "optional", "target", "range"), r)) for r in self.rows("SELECT name, kind, optional, target, range FROM need WHERE package=? AND since<? AND (until IS NULL OR until>=?) ORDER BY kind DESC, name", (n, at["cutoff"], at["cutoff"]))]
        dated = {v for v, _, _ in releases}
        users = "FROM need n JOIN package p ON p.id=n.package WHERE n.name=? AND p.lang=? AND n.kind='normal' AND n.since<? AND (n.until IS NULL OR n.until>=?)"
        used = [x for (x,) in self.rows(f"SELECT DISTINCT p.name {users} LIMIT 200", (name, lang, at["cutoff"], at["cutoff"]))]
        return {"rev": self.rev, **at, "language": lang, "name": name, "state": state, "version_then": then, "needs": needs, "needs_known": lang != "python" and state == "complete", "used_by": used, "used_by_count": self.rows(f"SELECT COUNT(DISTINCT p.id) {users}", (name, lang, at["cutoff"], at["cutoff"]))[0][0],
                "releases": [{"version": v, "at": t, "withdrawn": bool(y), "checks": [p for p in proofs.get(v, ())]} for v, t, y in releases[:300]], "more": max(0, len(releases) - 300),
                "undated": [{"version": v, "checks": p} for v, p in proofs.items() if v not in dated]}

    def edges(self, month=""):
        """Which Rust crates on the map declared which others at a moment, as pairs of names. Only what a build needs: not optional, not for tests."""
        at = self.moment(month, "all")
        return {"rev": self.rev, **at, "edges": self.rows("SELECT DISTINCT p.name, n.name FROM need n JOIN package p ON p.id=n.package JOIN package q ON q.lang='rust' AND q.name=n.name WHERE p.lang='rust' AND n.kind='normal' AND n.optional=0 AND n.since<? AND (n.until IS NULL OR n.until>=?)", (at["cutoff"], at["cutoff"])),
                "read": self.rows("SELECT COUNT(*) FROM package WHERE lang='rust' AND state='complete'")[0][0]}

    def diff(self, a, b, **which):
        """Two moments side by side, over the repositories that we've read for both whole periods."""
        a, b = self.frame(month=a, **which), self.frame(month=b, **which)
        both = a["whole"] & b["whole"]
        if not both:
            return {"rev": self.rev, "a": self.about(a), "b": self.about(b), "comparable": False, "why": "No repository has been read for both whole periods."}
        langs = {r: {x for x, _ in b["names"][r]} for r in both}
        cut = lambda f: people.measure({k: n for k, n in f["merges"].items() if k[1] in both}, langs, f["least"])
        (_, ta, la, _), (_, tb, lb, _) = cut(a), cut(b)
        ea, eb = {(w, r) for w, rs in la.items() for r in rs}, {(w, r) for w, rs in lb.items() for r in rs}
        new, gone = sorted(eb - ea), sorted(ea - eb)
        logins = self.logins({w for w, _ in new[:50] + gone[:50]})
        show = lambda some: [{"account": w, "login": logins.get(w, ""), "repo": r, "name": b["repos"][r]["name"]} for w, r in some[:50]]
        checks = lambda t: self.rows("SELECT COUNT(DISTINCT package) FROM proof WHERE answer IN ('verified','proved') AND at<?", (t,))[0][0]
        packages = lambda t: self.rows("SELECT COUNT(DISTINCT package) FROM release WHERE at<?", (t,))[0][0]
        return {"rev": self.rev, "a": self.about(a) | {"total": ta, "packages": packages(a["cutoff"]), "verified": checks(a["cutoff"])}, "b": self.about(b) | {"total": tb, "packages": packages(b["cutoff"]), "verified": checks(b["cutoff"])}, "comparable": True,
                "cohort": len(both), "left_out": len(set(a["repos"]) | set(b["repos"])) - len(both), "new_links": len(new), "links_that_ran_out": len(gone), "new": show(new), "ran_out": show(gone)}

    def index(self):
        """Every release that has a passing check, by exact version, and what kind of check: the list that a lock file is compared with."""
        out = {lang: {} for lang in LANGS}
        for lang, name, version, kind in self.rows("SELECT DISTINCT p.lang, p.name, f.version, f.kind FROM proof f JOIN package p ON p.id=f.package WHERE f.answer IN ('verified', 'proved') ORDER BY p.name, f.version, f.kind"):
            out[lang].setdefault(re.sub(r"[-_.]+", "-", name).lower() if lang == "python" else name, {}).setdefault(version, []).append(kind)
        return {"rev": self.rev, "until": self.meta("until") or 0, **out}

    def proof(self, i):
        found = self.rows("SELECT f.id, p.lang, p.name, f.version, f.kind, f.answer, f.at, f.file, f.sha256, f.data, p.id FROM proof f JOIN package p ON p.id=f.package WHERE f.id=?", (i,))
        if not found:
            raise Unknown(404, "no evidence", "There is no receipt with that number.")
        r = dict(zip(("id", "language", "name", "version", "kind", "answer", "at", "file", "sha256"), found[0]))
        r["others"] = [dict(zip(("id", "version", "kind", "answer", "at"), x)) for x in self.rows("SELECT id, version, kind, answer, at FROM proof WHERE package=? AND id!=? ORDER BY at DESC, id LIMIT 50", (found[0][10], i))]
        return {**r, "data": json.loads(found[0][9])}


def together(f, who):
    return people.together(f["links"], f["team"], who)[:20]
