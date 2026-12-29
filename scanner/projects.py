# SPDX-License-Identifier: Apache-2.0
"""Research and verification projects that holders propose, vote on and can pay for together.

A holder writes a proposal. A person reads it before anyone else sees it. Then holders vote on it in a round (ballots.py), and the ones that a
round chooses can be paid for. This program never makes, asks for or sends a transaction and never holds a key: at most it shows a pool's
public address and reads from Solana what is in it. Even that is off until RATTLE5_PAYMENTS is "on", which waits for a decision about who
holds a pool and what happens to the money if a project misses its goal. Money has no part in what a check says or in how votes count.

    python -m scanner.projects list    --db PATH
    python -m scanner.projects add     --db PATH FILE.json         a list of {title, kind, summary, done, goal, unit}, open for votes at once
    python -m scanner.projects set     --db PATH ID STATE          open, chosen, funding, working, done, closed or declined
    python -m scanner.projects goal    --db PATH ID AMOUNT UNIT    in SOL or RFIVE
    python -m scanner.projects pool    --db PATH ID ADDRESS        the pool's public address, once payments are on
    python -m scanner.projects report  --db PATH ID LINK           where its results can be read
"""
import collections
import json
import os
import re
import secrets
import threading
import time
import unicodedata
import urllib.request

KINDS, UNITS = ("research", "verification"), ("SOL", "RFIVE")
STATES = ("sent", "open", "chosen", "funding", "working", "done", "closed", "declined")
SHOWN = STATES[1:-1]
LONGEST = {"title": 90, "summary": 700, "done": 400}
EACH, WAITING, DAY = 2, 200, 86400          # proposals from one wallet in a day, and how many can wait for a person to read them
MOST_GOAL = {"SOL": 100_000, "RFIVE": 1_000_000_000}
READ_EVERY = 15 * 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, summary TEXT NOT NULL, done TEXT NOT NULL, goal REAL, unit TEXT, state TEXT NOT NULL,
    sent_at REAL NOT NULL, changed_at REAL NOT NULL, rounds TEXT NOT NULL DEFAULT '[]', pool TEXT, held REAL, read_at REAL, report TEXT);
"""


def paying():
    return os.environ.get("RATTLE5_PAYMENTS") == "on"


def clean(text, most):
    """Plain text of a sensible length, or None. Links are left out, because a page of strangers' links is a page of scams."""
    if not isinstance(text, str):
        return None
    text = " ".join("".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in unicodedata.normalize("NFC", text)).split())
    return text if 10 <= len(text) <= most and not re.search(r"https?:|www\.|[1-9A-HJ-NP-Za-km-z]{32,44}", text) else None


def pool_balance(address, unit):
    """What a pool holds now. Only reads."""
    from .holders import RPC, balance_of
    if unit == "RFIVE":
        return balance_of(address)
    ask = {"jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": [address, {"commitment": "finalized"}]}
    req = urllib.request.Request(os.environ.get("RATTLE5_SOLANA_RPC") or RPC, json.dumps(ask).encode(), {"Content-Type": "application/json", "User-Agent": "rattle5"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read(100_000))["result"]["value"] / 1e9


class Projects:
    def __init__(self, registry, clock=time.time, balance=pool_balance):
        self.reg, self.clock, self.balance, self.lock, self.sent = registry, clock, balance, threading.Lock(), collections.defaultdict(list)
        with registry.lock:
            registry.db.executescript(SCHEMA)

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    def _write(self, sql, args):
        with self.reg.lock:
            n = self.reg.db.execute(sql, args).rowcount
            self.reg.db.commit()
        return n

    # ---- reading ----
    def all(self, states=SHOWN):
        cols = "id, title, kind, summary, done, goal, unit, state, sent_at, changed_at, rounds, pool, held, read_at, report"
        out = []
        for row in self._rows(f"SELECT {cols} FROM projects ORDER BY sent_at, id"):
            p = dict(zip(cols.split(", "), row))
            if p["state"] not in states:
                continue
            p.update(name=p["id"], rounds=json.loads(p["rounds"]))
            if not (paying() and p["state"] == "funding"):          # no address and no amount leave the server before that
                p.update(pool=None, held=None, read_at=None)
            out.append(p)
        return out

    def one(self, id):
        return next((p for p in self.all(STATES) if p["id"] == id), None)

    def ballot(self, id):
        p = self.one(id)
        return p and p["state"] in SHOWN and {"name": p["id"], "title": p["title"], "version": "", "open": p["state"] == "open"} or None

    # ---- a proposal ----
    def propose(self, wallet, body):
        """Take a proposal from a holder. Returns None, or why not. The wallet isn't kept with it."""
        parts = {k: clean(body.get(k), most) for k, most in LONGEST.items()}
        for k, what in (("title", "a title"), ("summary", "what it is about"), ("done", "what people will get")):
            if not parts[k]:
                return f"Write {what} in 10 to {LONGEST[k]} characters, without links or addresses."
        goal, unit = body.get("goal"), body.get("unit")
        if body.get("kind") not in KINDS or unit not in UNITS or isinstance(goal, bool) or not isinstance(goal, (int, float)) or not 0 < goal <= MOST_GOAL[unit]:
            return "Choose a kind, and a goal in SOL or RFIVE."
        with self.lock:
            now = self.clock()
            mine = self.sent[wallet] = [t for t in self.sent[wallet] if now - t < DAY]
            if len(mine) >= EACH:
                return f"That's {EACH} proposals in a day. Send the next one tomorrow."
            if self._rows("SELECT COUNT(*) FROM projects WHERE state='sent'")[0][0] >= WAITING:
                return "A lot of proposals are waiting to be read. Try again in a few days."
            self.add({**parts, "kind": body["kind"], "goal": goal, "unit": unit}, "sent")
            mine.append(now)

    def add(self, p, state="open"):
        id, now = secrets.token_hex(4), self.clock()
        self._write("INSERT INTO projects (id, title, kind, summary, done, goal, unit, state, sent_at, changed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (id, p["title"], p["kind"], p["summary"], p["done"], p.get("goal"), p.get("unit"), state, now, now))
        return id

    # ---- what happens to one ----
    def move(self, id, state):
        if state not in STATES:
            raise ValueError("no such state")
        p = self.one(id)
        if state == "funding" and not (paying() and p and p["goal"] and self._rows("SELECT pool FROM projects WHERE id=?", (id,))[0][0]):
            raise ValueError("payments are off, or the project has no goal or no pool address")
        return self._write("UPDATE projects SET state=?, changed_at=? WHERE id=?", (state, self.clock(), id))

    def chosen(self, ids, round):
        """Holders chose these in a round."""
        for id in ids:
            p = self.one(id)
            if p and p["state"] == "open":
                self._write("UPDATE projects SET state='chosen', changed_at=?, rounds=? WHERE id=?", (self.clock(), json.dumps(p["rounds"] + [round]), id))

    def set_pool(self, id, address):
        from .holders import key_of
        if not paying():
            raise ValueError("payments are off: set RATTLE5_PAYMENTS=on once it's decided who holds the pool and what a missed goal means")
        if not key_of(address):
            raise ValueError("that isn't a Solana address")
        return self._write("UPDATE projects SET pool=?, held=NULL, read_at=NULL WHERE id=?", (address, id))

    def look(self):
        """Read what each open pool holds. A pool that can't be read keeps its last amount with that amount's time."""
        if not paying():
            return
        for id, pool, unit in self._rows("SELECT id, pool, unit FROM projects WHERE state='funding' AND pool IS NOT NULL AND COALESCE(read_at, 0) < ?", (self.clock() - READ_EVERY,)):
            try:
                self._write("UPDATE projects SET held=?, read_at=? WHERE id=?", (self.balance(pool, unit), self.clock(), id))
            except Exception:
                pass


def main(args=None):
    import argparse
    from .registry import Registry
    ap = argparse.ArgumentParser(description="Research projects that holders vote on")
    ap.add_argument("what", choices=("list", "add", "set", "goal", "pool", "report"))
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--db", required=True)
    a = ap.parse_args(args)
    if not os.path.isfile(a.db):
        ap.error("there is no such file")
    p = Projects(Registry(a.db))
    try:
        if a.what == "list":
            print(json.dumps(p.all(STATES), indent=1, ensure_ascii=False))
        elif a.what == "add":
            for one in json.load(open(a.rest[0], encoding="utf-8")):
                print(p.add(one), one["title"])
        elif a.what == "set":
            print("done" if p.move(a.rest[0], a.rest[1]) else "no such project")
        elif a.what == "goal":
            if a.rest[2] not in UNITS or not 0 < float(a.rest[1]) <= MOST_GOAL[a.rest[2]]:
                raise ValueError("an amount in SOL or RFIVE")
            print("done" if p._write("UPDATE projects SET goal=?, unit=? WHERE id=?", (float(a.rest[1]), a.rest[2], a.rest[0])) else "no such project")
        elif a.what == "pool":
            print("done" if p.set_pool(a.rest[0], a.rest[1]) else "no such project")
        else:
            if not a.rest[1].startswith("https://"):
                raise ValueError("an https link")
            print("done" if p._write("UPDATE projects SET report=? WHERE id=?", (a.rest[1], a.rest[0])) else "no such project")
    except (ValueError, IndexError) as e:
        ap.error(str(e))


if __name__ == "__main__":
    main()
