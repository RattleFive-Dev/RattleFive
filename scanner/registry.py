"""The registry: one row per repository, at the commit that was scanned."""
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS repos (
    full_name   TEXT PRIMARY KEY,
    url         TEXT,
    sha         TEXT,
    license     TEXT,
    stars       INTEGER,
    status      TEXT,      -- flagged | unverifiable | ready | verified | error
    severity    TEXT,
    reasons     TEXT,      -- JSON list
    findings    TEXT,      -- JSON list
    metrics     TEXT,      -- JSON object
    scanned_at  REAL
);
CREATE INDEX IF NOT EXISTS by_status ON repos (status, scanned_at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prechecks (   -- an estimate from the source text (rattle_stage/prescan.py), never a verdict
    full_name   TEXT PRIMARY KEY,
    version     TEXT,
    rules       INTEGER,
    tier        TEXT,        -- likely | possible | needs_proof | empty | blocked | error
    points      INTEGER,
    detail      TEXT,        -- JSON: the rest of the prescan's answer
    checked_at  REAL
);
CREATE TABLE IF NOT EXISTS repairs (     -- small source edits (rattle_stage/repair.py) and the estimate after them
    full_name   TEXT PRIMARY KEY,
    version     TEXT,
    rules       INTEGER,
    edits       INTEGER,
    after       TEXT,        -- the precheck's tier for the edited source
    detail      TEXT,        -- JSON: which edits, the reasons left, the hashes
    diff        TEXT,
    tried_at    REAL
);
CREATE TABLE IF NOT EXISTS proofs (
    full_name        TEXT,
    version          TEXT,
    rung             TEXT,
    status           TEXT,   -- verified | uncounted | axioms | open_goals | unsupported | refused | not_portable | error
    rattle_commit    TEXT,
    workspace_sha256 TEXT,
    detail           TEXT,   -- JSON: goals, errors, axioms, features, seconds, log_tail
    checked_at       REAL
);
CREATE TABLE IF NOT EXISTS releases (    -- Rattle's answers about releases that projects use, other than the one in repos
    crate            TEXT,
    version          TEXT,
    status           TEXT,   -- as in proofs
    rattle_commit    TEXT,
    workspace_sha256 TEXT,
    detail           TEXT,   -- JSON: goals, errors, axioms, features, seconds
    checked_at       REAL,
    PRIMARY KEY (crate, version)
);
"""

# "uncounted": the compiler passed it, but that says too little to call the crate verified; errors[0] says why
PROOF_STATUSES = {"verified", "uncounted", "axioms", "open_goals", "unsupported", "refused", "not_portable", "error"}
PRECHECK_TIERS = ("likely", "possible", "needs_proof", "empty", "blocked", "error")
MAX_ERRORS = 3  # a crate whose check keeps failing to run stops being handed out


def _why_not(report):
    first = (report.get("goals") or report.get("errors") or [""])[0][:200]
    label = {
        "axioms": "the build relied on axioms, which R1 does not allow",
        "open_goals": f"proofs left {len(report.get('goals') or [])} goal(s) open",
        "unsupported": "Rattle can't generate a proof for some of this code yet",
        "refused": "Rattle's compiler turned the code down",
        "not_portable": "could not be set up for Rattle",
    }[report["status"]]
    return f"Rattle R1: {label}" + (f": {first}" if first else "")


class Registry:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self.total = (0.0, 0)
        self.changed = lambda full_name: None      # called after a row changes; scanner/book.py listens

    def seen(self, full_name):
        with self.lock:
            return self.db.execute("SELECT 1 FROM repos WHERE full_name=?", (full_name,)).fetchone() is not None

    def save(self, row):
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO repos VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (row["full_name"], row["url"], row["sha"], row["license"], row["stars"], row["status"],
                 row.get("severity"), json.dumps(row["reasons"]), json.dumps(row["findings"]),
                 json.dumps(row["metrics"]), time.time()))
            self.db.commit()
        self.changed(row["full_name"])

    def brief(self, full_name=None):
        """What the table shows of every row, or of one."""
        m = lambda key: f"json_extract(r.metrics, '$.{key}')"
        sql = ("SELECT r.full_name, r.url, r.status, r.license, r.stars, r.scanned_at, " + ", ".join(m(k) for k in (
            "crate", "version", "source", "downloads", "src_lines", "rs_lines", "unsafe", "rattle.status", "rattle.seconds", "rattle.checked_at"))
            + ", p.tier FROM repos r LEFT JOIN prechecks p USING (full_name)" + (" WHERE r.full_name=?" if full_name else ""))
        with self.lock:
            return self.db.execute(sql, (full_name,) if full_name else ()).fetchall()

    def one(self, full_name):
        """Everything the page tells about one row."""
        with self.lock:
            r = self.db.execute("SELECT full_name, url, sha, license, stars, status, severity, reasons, findings, metrics, scanned_at "
                                "FROM repos WHERE full_name=?", (full_name,)).fetchone()
            if not r:
                return None
            pre = self.db.execute("SELECT version, tier, detail FROM prechecks WHERE full_name=?", (full_name,)).fetchone()
            proof = self.db.execute("SELECT version, detail FROM proofs WHERE full_name=? AND status != 'error' ORDER BY checked_at DESC LIMIT 1",
                                    (full_name,)).fetchone()
        m = json.loads(r[9])
        said = json.loads(proof[1]) if proof and proof[0] == m.get("version") else {}
        return {"full_name": r[0], "url": r[1], "sha": r[2], "license": r[3], "stars": r[4], "status": r[5], "severity": r[6],
                "reasons": json.loads(r[7]), "findings": [f for f in json.loads(r[8]) if f["severity"] != "info"][:20], "metrics": m,
                "scanned_at": r[10], "precheck": {"tier": pre[1], **json.loads(pre[2])} if pre and pre[0] == m.get("version") else None,
                "said": (said.get("goals") or said.get("errors") or [])[:3], "repair": next(iter(self.repairs(1, full_name)), None)}

    def get_meta(self, key):
        with self.lock:
            r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def set_meta(self, key, value):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))
            self.db.commit()

    def last_downloads(self, n=31):
        """Typical download count of the crates scanned most recently: how far down the list the scan had got."""
        with self.lock:
            rows = self.db.execute("SELECT metrics FROM repos ORDER BY scanned_at DESC LIMIT ?", (n * 3,)).fetchall()
        got = sorted(m["downloads"] for m in (json.loads(r[0]) for r in rows) if m.get("downloads") is not None)
        return got[len(got) // 2] if len(got) >= n else None

    def counts(self):
        with self.lock:
            rows = self.db.execute("SELECT status, COUNT(*) FROM repos GROUP BY status").fetchall()
        c = {"flagged": 0, "unverifiable": 0, "ready": 0, "verified": 0, "error": 0}
        c.update(dict(rows))
        c["scanned"] = sum(v for k, v in c.items())
        return c

    def work(self, limit=10):
        """Ready crates that have not been checked yet: those that the precheck likes best first, then the oldest."""
        with self.lock:
            rows = self.db.execute("SELECT r.full_name, r.sha, r.metrics FROM repos r LEFT JOIN prechecks p USING (full_name) "
                                   "WHERE r.status='ready' ORDER BY CASE p.tier WHEN 'likely' THEN 0 WHEN 'possible' THEN 1 "
                                   "WHEN 'needs_proof' THEN 3 WHEN 'empty' THEN 4 WHEN 'blocked' THEN 5 ELSE 2 END, "
                                   "p.points, r.scanned_at").fetchall()
            errors = dict(self.db.execute("SELECT full_name, COUNT(*) FROM proofs WHERE status='error' "
                                          "GROUP BY full_name").fetchall())
        out = []
        for full_name, sha, metrics in rows:
            m = json.loads(metrics)
            if m.get("source") != "crates" or m.get("rattle", {}).get("status") == "uncounted" or errors.get(full_name, 0) >= MAX_ERRORS:
                continue
            out.append({"full_name": full_name, "crate": m["crate"], "version": m["version"], "sha": sha})
            if len(out) >= limit:
                break
        return out

    def precheck_work(self, rules, limit=100):
        """Ready crates from crates.io that these rules have not read yet, most downloaded first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT r.full_name, json_extract(r.metrics, '$.crate'), json_extract(r.metrics, '$.version') AS v FROM repos r "
                "LEFT JOIN prechecks p USING (full_name) WHERE r.status='ready' AND json_extract(r.metrics, '$.source')='crates' "
                "AND (p.version IS NULL OR p.version != v OR p.rules < ?) ORDER BY json_extract(r.metrics, '$.downloads') DESC LIMIT ?",
                (rules, limit)).fetchall()
        return [{"full_name": n, "crate": c, "version": v} for n, c, v in rows]

    def save_precheck(self, full_name, version, rules, result):
        detail = {k: result[k] for k in ("reasons", "lines", "library", "library_reasons")}
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO prechecks VALUES (?,?,?,?,?,?,?)",
                            (full_name, version, rules, result["tier"], result["points"], json.dumps(detail), time.time()))
            self.db.commit()
        self.changed(full_name)

    def precheck_counts(self):
        with self.lock:
            c = dict.fromkeys(PRECHECK_TIERS, 0)
            c.update(self.db.execute("SELECT tier, COUNT(*) FROM prechecks GROUP BY tier").fetchall())
            c["checked"] = sum(c.values())
            if time.time() - self.total[0] > 20:
                self.total = (time.time(), self.db.execute(
                    "SELECT COUNT(*) FROM repos r LEFT JOIN prechecks p USING (full_name) WHERE p.tier IS NOT NULL OR "
                    "(r.status='ready' AND json_extract(r.metrics, '$.source')='crates')").fetchone()[0])
            c["total"] = max(self.total[1], c["checked"])
        return c

    def prechecks(self, limit=100):
        with self.lock:
            rows = self.db.execute("SELECT p.full_name, p.version, p.tier, p.detail, p.checked_at, r.url, json_extract(r.metrics, '$.crate') "
                                   "FROM prechecks p JOIN repos r USING (full_name) ORDER BY p.checked_at DESC LIMIT ?", (limit,)).fetchall()
        return [{"full_name": r[0], "version": r[1], "tier": r[2], **json.loads(r[3]), "checked_at": r[4], "url": r[5], "crate": r[6]}
                for r in rows]

    def repair_work(self, rules, fixable, limit=25):
        """Blocked crates with a reason that an edit may take away, not tried yet at this version, most downloaded first."""
        some = " OR ".join("p.detail LIKE ?" for _ in fixable)
        with self.lock:
            rows = self.db.execute(
                "SELECT p.full_name, json_extract(r.metrics, '$.crate'), p.version FROM prechecks p JOIN repos r USING (full_name) "
                "LEFT JOIN repairs x USING (full_name) WHERE p.tier='blocked' AND r.status='ready' "
                "AND json_extract(r.metrics, '$.version')=p.version AND (x.version IS NULL OR x.version != p.version OR x.rules < ?) "
                f"AND ({some}) ORDER BY json_extract(r.metrics, '$.downloads') DESC LIMIT ?",
                (rules, *(f"%{f}%" for f in fixable), limit)).fetchall()
        return [{"full_name": n, "crate": c, "version": v} for n, c, v in rows]

    def save_repair(self, full_name, version, rules, r):
        detail = {"rules": r.get("rules", []), "after_reasons": r.get("after_reasons", [])[:4], "original_sha256": r.get("original_sha256", ""),
                  "diff_sha256": r.get("diff_sha256", "")}
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO repairs VALUES (?,?,?,?,?,?,?,?)",
                            (full_name, version, rules, r.get("edits", 0), r.get("after", "error"), json.dumps(detail), r.get("diff", ""), time.time()))
            self.db.commit()

    # a repair is shown only while its crate is still clean, still at that version and still blocked as published
    LIVE_REPAIRS = ("FROM repairs x JOIN repos r USING (full_name) JOIN prechecks p USING (full_name) WHERE r.status='ready' "
                    "AND p.tier='blocked' AND p.version=x.version ")

    def repair_counts(self):
        with self.lock:
            tiers = self.db.execute("SELECT x.after, COUNT(*), SUM(x.edits > 0) " + self.LIVE_REPAIRS + "GROUP BY x.after").fetchall()
            c = {**dict.fromkeys(PRECHECK_TIERS, 0), **{t: n for t, n, _ in tiers}}
            c["tried"], c["edited"] = sum(n for _, n, _ in tiers), sum(e for _, _, e in tiers)
            c["fixed"] = c["likely"] + c["possible"] + c["needs_proof"]
            c["verified"] = self.db.execute("SELECT COUNT(DISTINCT full_name) FROM proofs WHERE rung='R2' AND status='verified'").fetchone()[0]
        return c

    def repairs(self, limit=300, full_name=None):
        only, args = ("AND x.full_name=? ", (full_name,)) if full_name else ("", ())
        with self.lock:
            rows = self.db.execute(
                "SELECT x.full_name, x.version, x.edits, x.after, x.detail, x.tried_at, r.url, json_extract(r.metrics, '$.crate'), "
                "json_extract(r.metrics, '$.downloads'), r.license " + self.LIVE_REPAIRS + only +
                "AND x.edits > 0 AND x.after IN ('likely', 'possible', 'needs_proof') "
                "ORDER BY json_extract(r.metrics, '$.downloads') DESC LIMIT ?", (*args, limit)).fetchall()
        return [{"full_name": r[0], "version": r[1], "edits": r[2], "after": r[3], **json.loads(r[4]), "tried_at": r[5], "url": r[6],
                 "crate": r[7], "downloads": r[8], "license": r[9]} for r in rows]

    def repair_diff(self, crate):
        with self.lock:
            row = self.db.execute("SELECT x.version, x.diff " + self.LIVE_REPAIRS + "AND x.edits > 0 AND json_extract(r.metrics, '$.crate')=?",
                                  (crate,)).fetchone()
        return {"crate": crate, "version": row[0], "diff": row[1]} if row else None

    def record_proof(self, report):
        """Store a Rattle result and move the repository to its bucket. Returns the updated row, or None
        if the report doesn't match a Ready (or already verified) crate at that version."""
        with self.lock:
            r = self.db.execute("SELECT full_name, url, sha, license, stars, status, severity, reasons, findings, "
                                "metrics FROM repos WHERE full_name=?", (report["full_name"],)).fetchone()
            if not r or r[5] not in ("ready", "verified"):
                return None
            m = json.loads(r[9])
            if m.get("crate") != report["crate"] or m.get("version") != report["version"]:
                return None
            now = time.time()
            detail = {k: report.get(k) for k in ("goals", "errors", "axioms", "features", "seconds", "log_tail")}
            self.db.execute("INSERT INTO proofs VALUES (?,?,?,?,?,?,?,?)",
                            (report["full_name"], report["version"], report["rung"], report["status"],
                             report.get("rattle_commit", ""), report.get("workspace_sha256", ""),
                             json.dumps(detail), now))
            m["rattle"] = {"rung": report["rung"], "status": report["status"], "commit": report.get("rattle_commit", ""),
                           "workspace_sha256": report.get("workspace_sha256", ""), "seconds": report.get("seconds"),
                           "checked_at": now}
            status, reasons = r[5], json.loads(r[7])
            if report["status"] == "verified":
                status = "verified"
                reasons = ["R1 safe as written: Rattle's compiler generated and checked proofs that this code has "
                           "no undefined behaviour for any input (it may still panic)"]
            elif report["status"] not in ("error", "uncounted"):
                status = "unverifiable"
                reasons = [_why_not(report)]
            self.db.execute("UPDATE repos SET status=?, reasons=?, metrics=? WHERE full_name=?",
                            (status, json.dumps(reasons), json.dumps(m), report["full_name"]))
            self.db.commit()
        self.changed(report["full_name"])
        return {"full_name": r[0], "url": r[1], "sha": r[2], "license": r[3], "stars": r[4], "status": status,
                "severity": r[6], "reasons": reasons, "findings": json.loads(r[8]), "metrics": m}

    def record_release(self, report):
        """Store a Rattle result about one release of a crate. It doesn't touch the crate's own row, which is about another release."""
        detail = {k: report.get(k) for k in ("goals", "errors", "axioms", "features", "seconds")}
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO releases VALUES (?,?,?,?,?,?,?)",
                            (report["crate"], report["version"], report["status"], report.get("rattle_commit", ""),
                             report.get("workspace_sha256", ""), json.dumps(detail), time.time()))
            self.db.commit()

    def releases(self):
        with self.lock:
            rows = self.db.execute("SELECT crate, version, status, detail, checked_at FROM releases WHERE status NOT IN ('error', 'not_portable')").fetchall()
        return [{"crate": c, "version": v, "status": s, "seconds": json.loads(d).get("seconds"), "at": at} for c, v, s, d, at in rows]

    def check_counts(self):
        """How many crates Rattle's compiler has given an answer on. A check that failed to run isn't one."""
        with self.lock:
            n, last = self.db.execute("SELECT COUNT(DISTINCT full_name), MAX(checked_at) FROM proofs "
                                      "WHERE status NOT IN ('error', 'not_portable')").fetchone()
        return {"checked": n, "last_checked": last}

    def lists(self, limit=200):
        with self.lock:
            rows = []
            for status in ("verified", "ready", "flagged", "unverifiable"):
                pick = ("SELECT full_name, url, sha, license, stars, status, severity, reasons, findings, metrics, scanned_at "
                        "FROM repos WHERE status=? {}ORDER BY scanned_at DESC LIMIT ?")
                # crates that Rattle has answered on come first, however long ago they were scanned
                checked = self.db.execute(pick.format("AND full_name IN (SELECT full_name FROM proofs WHERE status != 'error') "),
                                          (status, limit)).fetchall()
                seen = {r[0] for r in checked}
                rows += checked + [r for r in self.db.execute(pick.format(""), (status, limit)) if r[0] not in seen]
            tiers = dict(self.db.execute("SELECT full_name, tier FROM prechecks").fetchall())
        out = {"verified": [], "ready": [], "flagged": [], "unverifiable": [], "error": []}
        for r in rows:
            item = {"full_name": r[0], "url": r[1], "sha": r[2], "license": r[3], "stars": r[4],
                    "status": r[5], "severity": r[6], "reasons": json.loads(r[7]),
                    "findings": [f for f in json.loads(r[8]) if f["severity"] != "info"][:12], "metrics": json.loads(r[9]), "scanned_at": r[10], "precheck": tiers.get(r[0])}
            bucket = out.setdefault(r[5], [])
            if len(bucket) < limit:
                bucket.append(item)
        return out
