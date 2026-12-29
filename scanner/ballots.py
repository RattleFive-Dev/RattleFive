# SPDX-License-Identifier: Apache-2.0
"""What a holder's vote can be on. Rust packages are always there. The other ballots are off until RATTLE5_BALLOTS turns them on, with how
many of each go first after a round: RATTLE5_BALLOTS="linked:5 repaired:5 python:10 javascript:10 project:1"

    rust          crates that Rattle's compiler checks by themselves
    linked        crates that it could only check together with the crates they need
    repaired      copies with our edits (rattle_stage/repair.py). A pass is about the copy and never about the crate as published
    python        packages for Quixote
    javascript    packages for Hail
    project       research projects that anyone can read about on the funding page

A vote is kept under a key: the package's name for Rust, and "python:NAME" and so on for the rest. No package's name has a colon in it.
A wallet's three votes are for all ballots together. A round keeps the ballots that it opened with, so nothing is added while people vote.
"""
import json
import re

from .book import plain

LANES = ("rust", "linked", "repaired", "python", "javascript", "project")
SCHEMA = """
CREATE TABLE IF NOT EXISTS side_checks (lane TEXT, crate TEXT, version TEXT, answer TEXT, detail TEXT, file TEXT, at REAL, PRIMARY KEY (lane, crate, version, file));
"""
WORDS = {"linked": "That one isn't waiting for a check together with other crates.", "repaired": "We have no edited copy of that one that is waiting for a check.",
         "python": "Quixote has tried that release already, or our scan flagged it.", "javascript": "Hail has tried that release already, or our scan flagged it.", "project": "That project isn't open for votes."}


def parse(text, top):
    """{lane: how many go first}, Rust first. Anything that isn't understood stays off."""
    out = {"rust": top}
    for word in (text or "").split():
        m = re.fullmatch(r"(linked|repaired|python|javascript|project):([1-9]\d?)", word)
        if m:
            out[m[1]] = int(m[2])
    return {lane: out[lane] for lane in LANES if lane in out}


def split(key):
    lane, colon, name = key.partition(":")
    return (lane, name) if colon and lane in LANES[1:] else ("rust", key)


def join(lane, name):
    return name if lane == "rust" else f"{lane}:{name}"


class Ballots:
    def __init__(self, registry, book, tried, store=None, projects=None):
        self.reg, self.book, self.tried, self.store, self.projects = registry, book, tried, store, projects
        with registry.lock:
            registry.db.executescript(SCHEMA)
        self.done = {tuple(r) for r in self._rows("SELECT lane, crate, version FROM side_checks")}

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    def _record(self, name):
        ids = self.book.known("crate", name)
        return self.book.records[ids[0]] if ids else None

    # ---- one thing on a ballot ----
    def item(self, key):
        """{name, version, downloads, lines, lane, key}, or None if we don't know it."""
        lane, name = split(key)
        if lane in ("python", "javascript"):
            r = self.store and self._package(lane, name)
        elif lane == "project":
            r = self.projects and self.projects.ballot(name)
        else:
            r = self._record(name)
        return r and {**{k: r.get(k) for k in ("name", "version", "downloads", "lines", "title")}, "lane": lane, "key": join(lane, r["name"])}

    def waits(self, key):
        """Whether it can be voted for now."""
        lane, name = split(key)
        if lane in ("python", "javascript"):
            r = self.store and self._package(lane, name)
            return bool(r) and r["result"] != "flagged" and (lane, r["key"], r["version"]) not in self.store.proved.tried
        if lane == "project":
            r = self.projects and self.projects.ballot(name)
            return bool(r) and r["open"]
        r = self._record(name)
        if not r or (lane, r["name"], r["version"]) in self.done:
            return False
        if lane == "repaired":
            return self._repaired(r["name"]) == r["version"]
        if lane == "linked":
            return self._linked(r)
        return r["result"] == "waiting" and (r["name"], r["version"]) not in self.tried()

    def _package(self, lang, name):
        from reach import sources
        found = self._rows("SELECT key, name, version, result, downloads FROM packages WHERE lang=? AND key=?", (lang, sources.key(lang, name)))
        return dict(zip(("key", "name", "version", "result", "downloads"), found[0])) if found else None

    def _linked(self, r):
        """It ran without a fair answer because something wasn't there, or the only thing in its way is that it needs other crates."""
        if r["result"] == "waiting":
            return (r["name"], r["version"]) in self.tried()
        if r["result"] != "held" or r["source"] != "crates":
            return False
        why = json.loads(self._rows("SELECT reasons FROM repos WHERE full_name=?", (r["id"],))[0][0])
        return len(why) == 1 and why[0].startswith("depends on ")

    REPAIRED = "FROM repairs x JOIN repos r USING (full_name) JOIN prechecks p USING (full_name) WHERE r.status='ready' AND p.tier='blocked' AND p.version=x.version AND x.edits > 0 AND x.after IN ('likely', 'possible') "

    def _repaired(self, name):
        found = self._rows("SELECT x.version " + self.REPAIRED + "AND json_extract(r.metrics, '$.crate')=?", (name,))
        return found[0][0] if found else None

    # ---- searching ----
    def search(self, lane, q, most=6):
        """What can be voted for, the best match first and then the most downloaded."""
        want = plain(q)
        if lane in ("python", "javascript"):
            like = "%" + re.sub(r"([\\%_])", r"\\\1", q.lower()) + "%"
            keys = [n for (n,) in self._rows("SELECT name FROM packages WHERE lang=? AND result != 'flagged' AND LOWER(name) LIKE ? ESCAPE '\\' ORDER BY LOWER(name) != ?, downloads DESC LIMIT 200", (lane, like, q.lower()))] if self.store else []
        elif lane == "project":
            keys = [p["name"] for p in self.projects.all() if want in plain(p["title"])] if self.projects else []
        elif lane == "repaired":
            keys = [n for (n,) in self._rows("SELECT json_extract(r.metrics, '$.crate') " + self.REPAIRED + "ORDER BY json_extract(r.metrics, '$.downloads') DESC")]
            keys = [n for n in keys if want in plain(n)]
        else:
            few = ("waiting",) if lane == "rust" else ("waiting", "held")
            with self.book.lock:
                rows = [r for r in self.book.records.values() if r["source"] == "crates" and r["result"] in few and want in plain(r["name"])]
            rows.sort(key=lambda r: (plain(r["name"]) != want, -(r["downloads"] or 0)))
            keys = [r["name"] for r in rows]
        out = []
        for name in keys:
            if self.waits(join(lane, name)):
                out.append(self.item(join(lane, name)))
                if len(out) == most:
                    break
        return out

    # ---- what the night brings back ----
    def take(self, lane, rows, file, at):
        """Keep what Rattle said about a linked or repaired check. One without an answer can be voted for again."""
        with self.reg.lock:
            for r in rows:
                keep = {k: r[k] for k in ("group", "error", "seconds", "needs", "tests_lack", "left_out", "sha256", "repaired_sha256", "patch_sha256", "rules") if r.get(k)}
                self.reg.db.execute("INSERT OR REPLACE INTO side_checks VALUES (?,?,?,?,?,?,?)", (lane, r["crate"], r["version"], r["group"], json.dumps(keep), file, at))
                if r["group"] != "no answer":
                    self.done.add((lane, r["crate"], r["version"]))
            self.reg.db.commit()

    def of(self, crate):
        """The linked and repaired checks of a crate, newest first. The same check done twice, with the same crates beside it, shows once."""
        out = {}
        for lane, v, a, d, f, at in self._rows("SELECT lane, version, answer, detail, file, at FROM side_checks WHERE crate=? ORDER BY at DESC, file DESC, lane", (crate,)):
            r = {"lane": lane, "version": v, "answer": a, "file": f, "at": at, **json.loads(d)}
            out.setdefault((lane, v, json.dumps(r.get("needs"), sort_keys=True), r.get("repaired_sha256")), r)
        return list(out.values())
