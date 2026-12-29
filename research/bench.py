# SPDX-License-Identifier: Apache-2.0
"""A benchmark for programs that write proofs, and a record of computer time that people offer. Both are off: nothing on the site or in a
workflow calls them unless RATTLE5_FEATURES names `benchmark` or `sponsorship`. No exercises have been approved yet, so there are no results.

The exercises are sealed: a hash of them is published before anyone starts, and the exercises only afterwards, so that everybody can see that they
weren't changed. A result counts as solved only with receipts from a checker, and only if a second run of the same answer agrees.

Computer time is offered in minutes. There's no money in it, no names or wallets, nothing to earn, and no effect on votes or on what a check says.
"""
import contextlib
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time

REASONS = ("ran out of time", "ran out of memory", "gave no answer", "the checker said no", "the checker can't take it", "the second run differed", "changed the exercise")
TABLE = "CREATE TABLE IF NOT EXISTS pledges (id INTEGER PRIMARY KEY, task TEXT NOT NULL, minutes INTEGER NOT NULL, used REAL NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open', made REAL NOT NULL)"
MOST, MOST_FOR_A_TASK = 600, 6000


class Off(Exception):
    pass


def on(feature):
    if feature not in (os.environ.get("RATTLE5_FEATURES") or "").replace(",", " ").split():
        raise Off(f"{feature} is off")


# ---------- the benchmark ----------

def seal(name, tasks, seconds, revision, salt):
    """What is published before anyone starts. A task is {id, family, question}. The salt stays secret until the end, so that nobody can guess at a question."""
    if len({t["id"] for t in tasks}) != len(tasks) or not tasks or not re.fullmatch("[0-9a-f]{40}", revision) or len(salt) < 32:
        raise ValueError("every task needs its own id, the revision is a full commit, and the salt at least 32 characters")
    body = json.dumps(sorted(tasks, key=lambda t: t["id"]), sort_keys=True, ensure_ascii=False)
    families = {f: sum(t["family"] == f for t in tasks) for f in sorted({t["family"] for t in tasks})}
    return {"name": name, "revision": revision, "seconds_each": seconds, "families": families, "sealed": hmac.new(salt.encode(), body.encode(), hashlib.sha256).hexdigest()}


def score(sealed, tasks, salt, answers):
    """How one program did, by family. An answer is {task, seconds, first, second, reason}, where first and second are receipts: {task, answer_sha256, checker, passed}."""
    if seal(sealed["name"], tasks, sealed["seconds_each"], sealed["revision"], salt) != sealed:
        raise ValueError("these aren't the exercises that were sealed")
    by, out, open_tasks = {}, {}, []
    for a in answers:
        if a["task"] in by:
            raise ValueError("one answer for each exercise")
        by[a["task"]] = a
    if set(by) - {t["id"] for t in tasks}:
        raise ValueError("an answer to something that isn't in the set")
    for t in tasks:
        a, f = by.get(t["id"], {}), out.setdefault(t["family"], {"tasks": 0, "solved": 0, "unknown": 0, "invalid": 0, "seconds": 0.0, "second_run_agreed": 0, "second_runs": 0})
        one, two = a.get("first"), a.get("second")
        same = bool(one and two) and all(one.get(k) == two.get(k) for k in ("task", "answer_sha256", "checker", "passed"))
        fits = bool(one) and one.get("task") == t["id"] and bool(re.fullmatch("[0-9a-f]{64}", str(one.get("answer_sha256"))))
        f["tasks"] += 1
        f["seconds"] += a.get("seconds", 0)
        f["second_runs"] += bool(one and two)
        f["second_run_agreed"] += same
        if a.get("seconds", 0) > sealed["seconds_each"]:
            end, why = "unknown", "ran out of time"
        elif not one:
            end, why = "unknown", a["reason"] if a.get("reason") in REASONS else "gave no answer"
        elif not fits:
            end, why = "invalid", "changed the exercise"
        elif one.get("passed") is not True:
            end, why = "invalid", "the checker said no"
        elif not same:
            end, why = "unknown", "the second run differed" if two else "gave no answer"
        else:
            end, why = "solved", None
        f[end] += 1
        if why:
            open_tasks.append({"task": t["id"], "family": t["family"], "reason": why})
    return {"set": sealed, "families": out, "not_solved": open_tasks}


# ---------- computer time that people offer ----------

class Pledges:
    def __init__(self, path, tasks, clock=time.time):
        on("sponsorship")
        self.path, self.tasks, self.clock = str(path), set(tasks), clock           # only work that we've approved
        with self._db() as db:
            db.execute(TABLE)

    @contextlib.contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def offer(self, task, minutes):
        if task not in self.tasks or type(minutes) is not int or not 1 <= minutes <= MOST:
            raise ValueError(f"1 to {MOST} minutes for work that's on the list")
        with self._db() as db:
            if db.execute("SELECT COALESCE(SUM(CASE state WHEN 'open' THEN minutes ELSE used END), 0) FROM pledges WHERE task=?", (task,)).fetchone()[0] + minutes > MOST_FOR_A_TASK:
                raise ValueError("this work has enough time already")
            return db.execute("INSERT INTO pledges (task, minutes, made) VALUES (?,?,?)", (task, minutes, self.clock())).lastrowid

    def use(self, pledge, minutes):
        """Writes down time that was really used. It can't go past what was offered."""
        if not minutes > 0:
            raise ValueError("more than nothing")
        with self._db() as db:
            if db.execute("UPDATE pledges SET used=used+? WHERE id=? AND state='open' AND used+?<=minutes", (minutes, pledge, minutes)).rowcount != 1:
                return False
            db.execute("UPDATE pledges SET state='used up' WHERE id=? AND used>=minutes", (pledge,))
            return True

    def cancel(self, pledge):
        with self._db() as db:
            return db.execute("UPDATE pledges SET state='cancelled' WHERE id=? AND state='open'", (pledge,)).rowcount == 1

    def totals(self):
        with self._db() as db:
            return {t: {"offers": n, "minutes_offered": m, "minutes_used": round(u, 1), "minutes_left": round(left, 1)} for t, n, m, u, left in
                    db.execute("SELECT task, COUNT(*), SUM(minutes), SUM(used), SUM(CASE state WHEN 'open' THEN minutes-used ELSE 0 END) FROM pledges GROUP BY task ORDER BY task")}
