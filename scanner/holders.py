"""What people who hold RFIVE can do: vote on which packages go through Rattle next, and use a faster line.

A holder signs a short text in Phantom, which proves that the wallet is theirs, and we read how much RFIVE it holds from Solana. That is
all: nothing here makes, asks for or sends a transaction. Votes choose what gets checked. They have no part in what the answer is.

A wallet's address is kept with its votes until the round is counted, because the balance is read again then. After that it is deleted.
"""
import collections
import datetime
import hashlib
import json
import os
import pathlib
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .asked import parse
from .book import plain

MINT = "7bEb8AZ2rxuBhf73jMXPvAQz39jk4WzLb3HDnizJpump"
MINIMUM = 10_000          # RFIVE
VOTES = 3                 # different packages that one wallet can vote for in a round
TOP = 20                  # packages that go into the next batch when a round is counted
RPC = "https://api.mainnet-beta.solana.com"
READS, WINDOW = 9, 10.5   # the public server allows 10 reads in any 10 seconds, and counts those it refuses
MOST_READS = 18           # sign-ins that can wait for a read: about 20 seconds' worth
TRIED = pathlib.Path(__file__).with_name("tried.txt")
SIGN_WITHIN = 300         # seconds to sign the text
STAY = 24 * 3600          # how long a sign-in lasts
READ_AGAIN = 600          # a balance older than this is read again before a vote or a check counts
STARTS = 12               # sign-ins an address can start in ten minutes
MOST = 5000               # sign-ins kept in memory

SCHEMA = """
CREATE TABLE IF NOT EXISTS votes (round INTEGER, wallet TEXT, crate TEXT, at REAL, PRIMARY KEY (round, wallet, crate));
CREATE TABLE IF NOT EXISTS picks (round INTEGER, crate TEXT, version TEXT, votes INTEGER, at REAL, PRIMARY KEY (round, crate));
"""
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class No(Exception):
    """Why a holder can't do something, in words for them, with the HTTP status that goes with it."""

    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


def key_of(wallet):
    """The 32-byte public key behind a Solana address, or None."""
    if not isinstance(wallet, str) or not re.fullmatch(f"[{ALPHABET}]{{32,44}}", wallet):
        return None
    n = 0
    for c in wallet:
        n = n * 58 + ALPHABET.index(c)
    zeros = len(wallet) - len(wallet.lstrip("1"))
    raw = b"\0" * zeros + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return raw if len(raw) == 32 else None


def balance_of(wallet, rpc=None):
    """How many whole RFIVE a wallet holds, over all its accounts for the token."""
    ask = {"jsonrpc": "2.0", "id": 1, "method": "getTokenAccountsByOwner", "params": [wallet, {"mint": MINT}, {"encoding": "jsonParsed"}]}
    req = urllib.request.Request(rpc or os.environ.get("RATTLE5_SOLANA_RPC") or RPC, json.dumps(ask).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "rattle5"})
    with urllib.request.urlopen(req, timeout=10) as r:
        got = json.loads(r.read(2_000_000))
    total = 0
    for account in got["result"]["value"]:                  # an error answer has no result, and raises here
        info = account["account"]["data"]["parsed"]["info"]
        if info["mint"] == MINT and info["owner"] == wallet:
            total += int(info["tokenAmount"]["amount"]) // 10 ** int(info["tokenAmount"]["decimals"])
    return total


class Reader:
    """balance_of, one read at a time and no faster than Solana's public server allows. RATTLE5_SOLANA_RPC names a server of our own instead."""

    def __init__(self, read=balance_of, clock=time.monotonic, sleep=time.sleep):
        self.read, self.clock, self.sleep, self.turn, self.count = read, clock, sleep, threading.Lock(), threading.Lock()
        self.times, self.waiting = collections.deque(maxlen=READS), 0
        self.window = 1.0 if os.environ.get("RATTLE5_SOLANA_RPC") else WINDOW

    def __call__(self, wallet):
        with self.count:
            if self.waiting >= MOST_READS:
                raise No(503, "A lot of wallets are signing in right now. Try again in a minute.")
            self.waiting += 1
        try:
            with self.turn:
                for last in (False, True):
                    if len(self.times) == READS:
                        self.sleep(max(0, self.times[0] + self.window - self.clock()))
                    self.times.append(self.clock())
                    try:
                        return self.read(wallet)
                    except urllib.error.HTTPError as e:
                        if e.code != 429 or last:
                            raise
                        self.sleep(self.window)
        finally:
            with self.count:
                self.waiting -= 1


class Holders:
    def __init__(self, registry, book, site="rattlefive.com", balance=None, clock=time.time):
        self.reg, self.book, self.site, self.balance, self.clock = registry, book, site, balance or Reader(), clock
        self.lock, self.counting = threading.Lock(), False
        self.texts, self.people = collections.OrderedDict(), collections.OrderedDict()      # code -> text to sign; hash of a cookie -> who
        self.started = collections.defaultdict(collections.deque)
        self.tried = {tuple(line.split()) for line in TRIED.read_text(encoding="utf-8").splitlines() if line and line[0] != "#"}
        with registry.lock:
            registry.db.executescript(SCHEMA)
        self.picked = collections.defaultdict(list)         # crate -> the rounds that picked it
        for n, crate in self._rows("SELECT round, crate FROM picks ORDER BY round"):
            self.picked[crate].append(n)

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    @property
    def round(self):
        return self.reg.get_meta("holder_round") or 1

    # ---- signing in ----
    def start(self, visitor, wallet):
        """The text for Phantom to sign. It is the sign-in format that Solana wallets know, so Phantom can check the site's name in it."""
        if not key_of(wallet):
            raise No(400, "That isn't a Solana wallet address.")
        now = self.clock()
        with self.lock:
            for who in [w for w, times in self.started.items() if now - times[-1] > 600]:
                del self.started[who]
            times = self.started[visitor]
            while times and now - times[0] > 600:
                times.popleft()
            if len(times) >= STARTS:
                raise No(429, "That's a lot of sign-ins. Try again in ten minutes.")
            times.append(now)
            while self.texts and (len(self.texts) >= MOST or next(iter(self.texts.values()))["until"] < now):
                self.texts.popitem(last=False)
            code = secrets.token_hex(16)
            when = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            where = self.site if "://" in self.site else ("http://" if self.site.startswith("127.0.0.1") else "https://") + self.site
            text = (f"{self.site} wants you to sign in with your Solana account:\n{wallet}\n\n"
                    "Sign in to vote on which packages Rattle 5 checks next. This is not a transaction and it can't move anything.\n\n"
                    f"URI: {where}\nVersion: 1\nChain ID: mainnet\nNonce: {code}\nIssued At: {when(now)}\nExpiration Time: {when(now + SIGN_WITHIN)}")
            self.texts[code] = {"wallet": wallet, "text": text, "until": now + SIGN_WITHIN}
        return {"code": code, "text": text}

    def finish(self, wallet, code, signature):
        """Check the signature and the balance. Returns the cookie's value."""
        with self.lock:
            asked = self.texts.pop(code, None) if isinstance(code, str) else None        # one try for each text
        if not asked or asked["wallet"] != wallet or asked["until"] < self.clock():
            raise No(400, "That sign-in ran out. Connect again.")
        try:
            Ed25519PublicKey.from_public_bytes(key_of(wallet)).verify(bytes.fromhex(signature), asked["text"].encode())
        except (InvalidSignature, ValueError, TypeError):
            raise No(400, "The signature doesn't match that wallet.") from None
        held = self._read(wallet)
        if held < MINIMUM:
            raise No(403, f"This wallet holds {held:,} RFIVE. Voting takes {MINIMUM:,}.")
        cookie = secrets.token_urlsafe(32)
        with self.lock:
            while len(self.people) >= MOST:
                self.people.popitem(last=False)
            self.people[self._hash(cookie)] = {"wallet": wallet, "held": held, "read": self.clock(), "until": self.clock() + STAY}
        return cookie

    @staticmethod
    def _hash(cookie):
        return hashlib.sha256(cookie.encode()).hexdigest()

    def _read(self, wallet):
        try:
            return self.balance(wallet)
        except No:
            raise
        except Exception:
            raise No(503, "Solana didn't answer, so we couldn't read the balance. Try again in a moment.") from None

    def who(self, cookie):
        """Who this browser signed in as, or None. It doesn't ask Solana."""
        with self.lock:
            p = self.people.get(self._hash(cookie)) if cookie else None
            if p and p["until"] < self.clock():
                p = self.people.pop(self._hash(cookie)) and None
            return dict(p) if p else None

    def leave(self, cookie):
        with self.lock:
            self.people.pop(self._hash(cookie or ""), None)

    def holder(self, cookie):
        """The wallet, if it is signed in and still holds enough."""
        p = self.who(cookie)
        if not p:
            raise No(401, "Connect your wallet first.")
        if self.clock() - p["read"] > READ_AGAIN:
            held = self._read(p["wallet"])
            with self.lock:
                kept = self.people.get(self._hash(cookie))
                if kept:
                    kept.update(held=held, read=self.clock())
            p["held"] = held
        if p["held"] < MINIMUM:
            self.leave(cookie)
            raise No(403, f"This wallet now holds {p['held']:,} RFIVE. It takes {MINIMUM:,}.")
        return p["wallet"]

    # ---- voting ----
    def _record(self, crate):
        ids = self.book.known("crate", crate)
        return self.book.records[ids[0]] if ids else None

    def vote(self, cookie, crate, on):
        wallet = self.holder(cookie)
        r = self._record(crate)
        if not r:
            raise No(404, "We haven't scanned that package yet. Ask for a check first.")
        if on and r["result"] != "waiting":
            raise No(409, "That package isn't waiting for Rattle, so there's nothing to vote on.")
        if on and self.was_tried(r):
            raise No(409, "We've run that one already, and it needs something that our setup can't give it yet.")
        with self.lock:
            if self.counting:
                raise No(409, "This round is being counted. The next one opens in a few minutes.")
            n, mine = self.round, None
            if on:
                mine = [c for c in self._mine(wallet) if c != r["name"]]
                if len(mine) >= VOTES:
                    raise No(409, f"You've used all {VOTES} votes. Take one back to vote for this.")
            with self.reg.lock:
                if on:
                    self.reg.db.execute("INSERT OR IGNORE INTO votes VALUES (?,?,?,?)", (n, wallet, r["name"], self.clock()))
                else:
                    self.reg.db.execute("DELETE FROM votes WHERE round=? AND wallet=? AND crate=?", (n, wallet, r["name"]))
                self.reg.db.commit()

    def _mine(self, wallet):
        """What a wallet's votes are on now. A vote for a package that has had its answer since is free again."""
        return [c for (c,) in self._rows("SELECT crate FROM votes WHERE round=? AND wallet=? ORDER BY at", (self.round, wallet)) if self._waiting(c)]

    def _waiting(self, crate):
        r = self._record(crate)
        return bool(r) and r["result"] == "waiting" and not self.was_tried(r)

    def was_tried(self, r):
        return (r["name"], r["version"]) in self.tried

    def find(self, q):
        """What a search on the holders' page shows: packages that can be voted for, and a word about the one that was named if it can't."""
        target = parse(q) if q else None
        named = None
        if target and not self.book.known(*target):
            named = {"name": target[1], "why": "missing"}
        elif target and target[0] == "crate":
            r = self._record(target[1])
            named = None if self._waiting(r["name"]) else {"name": r["name"], "why": "tried" if r["result"] == "waiting" else r["result"]}
        want = target[1] if target else q
        with self.book.lock:
            rows = [r for r in self.book.records.values() if r["result"] == "waiting" and plain(want) in r["key"]]
        rows = [r for r in rows if not self.was_tried(r)]
        rows.sort(key=lambda r: (plain(r["name"]) != plain(want), -(r["downloads"] or 0)))
        return {"named": named, "rows": [{k: r[k] for k in ("name", "version", "downloads")} for r in rows[:6]]}

    def _tally(self, wallets=None):
        """[(crate, votes)], most votes first, then whichever got its first vote earlier."""
        votes, first = collections.Counter(), {}
        for wallet, crate, at in self._rows("SELECT wallet, crate, at FROM votes WHERE round=?", (self.round,)):
            if (wallets is None or wallet in wallets) and self._waiting(crate):
                votes[crate] += 1
                first[crate] = min(at, first.get(crate, at))
        return sorted(votes.items(), key=lambda v: (-v[1], first[v[0]], v[0]))

    def show(self, cookie):
        """Everything the holders' page needs."""
        p, tally = self.who(cookie), self._tally()
        mine = self._mine(p["wallet"]) if p else []
        line = lambda crate, votes: {**{k: self._record(crate)[k] for k in ("name", "version", "downloads", "lines")}, "votes": votes, "mine": crate in mine}
        past = collections.OrderedDict()
        for n, crate, version, votes in self._rows("SELECT round, crate, version, votes FROM picks WHERE round > ? ORDER BY round DESC, votes DESC, crate",
                                                   (self.round - 4,)):
            r = self._record(crate)
            past.setdefault(n, []).append({"name": crate, "version": version, "votes": votes, "result": r["result"] if r and r["version"] == version else None})
        return {"round": self.round, "minimum": MINIMUM, "each": VOTES, "top": TOP, "counting": self.counting,
                "votes": [line(*v) for v in tally[:100]], "past": [{"round": n, "picks": rows} for n, rows in past.items()],
                "me": p and {"wallet": p["wallet"], "held": p["held"], "mine": mine, "left": max(0, VOTES - len(mine))}}

    # ---- counting a round, when a batch is about to start ----
    def close(self):
        """Read every voter's balance again, drop the votes of wallets that hold too little now, and keep the top packages as this round's
        picks. If a balance can't be read, nothing changes. Returns what was picked."""
        with self.lock:
            if self.counting:
                raise No(409, "already counting")
            self.counting = True
        try:
            n, good = self.round, set()
            voters = [w for (w,) in self._rows("SELECT DISTINCT wallet FROM votes WHERE round=?", (n,))]
            for w in voters:
                if self._read(w) >= MINIMUM:
                    good.add(w)
            top = [(crate, self._record(crate)["version"], votes) for crate, votes in self._tally(good)[:TOP]]
            if not top:
                raise No(409, "no votes to count")
            with self.reg.lock:
                self.reg.db.executemany("INSERT INTO picks VALUES (?,?,?,?,?)", [(n, *t, self.clock()) for t in top])
                self.reg.db.execute("DELETE FROM votes WHERE round=?", (n,))
                self.reg.db.execute("INSERT OR REPLACE INTO meta VALUES ('holder_round', ?)", (json.dumps(n + 1),))
                self.reg.db.commit()
            for crate, _, _ in top:
                self.picked[crate].append(n)
            return {"round": n, "voters": len(voters), "dropped": len(voters) - len(good),
                    "picks": [{"crate": c, "version": v, "votes": k} for c, v, k in top]}
        finally:
            self.counting = False

    def rounds_of(self, crate):
        return list(self.picked.get(crate, ()))
