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
from .ballots import WORDS, Ballots, join, split
from .ballots import parse as parse_ballots
from .projects import paying
from .rounds import SCHEDULE, Rounds, Schedule

MINT = "7bEb8AZ2rxuBhf73jMXPvAQz39jk4WzLb3HDnizJpump"
MINIMUM = 10_000          # RFIVE
VOTES = 3                 # different packages that one wallet can vote for in a round
TOP = 20                  # packages that go first in the next run when a round is counted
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
"""
OPEN = "EXISTS (SELECT 1 FROM rounds WHERE id=? AND status='open' AND closes_at>?)"           # the deadline holds in the database too, whichever process asks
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
    total, unit = 0, 1
    for account in got["result"]["value"]:                  # an error answer has no result, and raises here
        info = account["account"]["data"]["parsed"]["info"]
        if info["mint"] == MINT and info["owner"] == wallet:
            total += int(info["tokenAmount"]["amount"])
            unit = 10 ** int(info["tokenAmount"]["decimals"])
    return total // unit                                     # only rounded once everything is added up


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
    def __init__(self, registry, book, site="rattlefive.com", balance=None, clock=time.time, rounds=None, store=None, projects=None):
        self.reg, self.book, self.site, self.balance, self.clock = registry, book, site, balance or Reader(), clock
        self.lock = threading.Lock()
        self.texts, self.people = collections.OrderedDict(), collections.OrderedDict()      # code -> text to sign; hash of a cookie -> who
        self.started = collections.defaultdict(collections.deque)
        self.tried = {tuple(line.split()) for line in TRIED.read_text(encoding="utf-8").splitlines() if line and line[0] != "#"}
        with registry.lock:
            registry.db.executescript(SCHEMA)
        self.ballots = Ballots(registry, book, lambda: self.tried, store, projects)
        self.rounds = rounds or Rounds(registry, Schedule(os.environ.get("RATTLE5_ROUNDS") or SCHEDULE), clock, ballots=os.environ.get("RATTLE5_BALLOTS", ""))

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    @property
    def round(self):
        return self.rounds.number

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
        lane, name = split(crate)
        if lane not in self.open_ballots():
            raise No(409, "That ballot isn't open in this round.")
        r = self._record(name) if lane == "rust" else self.ballots.item(crate)
        if not r:
            raise No(404, "That project isn't on the list." if lane == "project" else "We haven't scanned that package yet. Ask for a check first.")
        if lane != "rust":
            if on and not self.ballots.waits(crate):
                raise No(409, WORDS[lane])
        elif on and r["result"] != "waiting":
            raise No(409, "That package isn't waiting for Rattle, so there's nothing to vote on.")
        elif on and self.was_tried(r):
            raise No(409, "We've run that one already, and it needs something that our setup can't give it yet.")
        key = join(lane, r["name"])
        with self.lock:
            if not self.rounds.now()["voting"]:
                raise No(409, "This round is over. The next one opens when it's counted.")
            n, mine = self.round, None
            if on:
                mine = [c for c in self._mine(wallet) if c != key]
                if len(mine) >= VOTES:
                    raise No(409, f"You've used all {VOTES} votes. Take one back to vote for this.")
            with self.reg.lock:
                if on:
                    self.reg.db.execute(f"INSERT OR IGNORE INTO votes SELECT ?,?,?,? WHERE {OPEN}", (n, wallet, key, self.clock(), n, self.clock()))
                else:
                    self.reg.db.execute(f"DELETE FROM votes WHERE round=? AND wallet=? AND crate=? AND {OPEN}", (n, wallet, key, n, self.clock()))
                self.reg.db.commit()

    def _mine(self, wallet):
        """What a wallet's votes are on now. A vote for a package that has had its answer since is free again."""
        return [c for (c,) in self._rows("SELECT crate FROM votes WHERE round=? AND wallet=? ORDER BY at", (self.round, wallet)) if self._waiting(c)]

    def _waiting(self, key):
        return self.ballots.waits(key)

    def open_ballots(self):
        """{ballot: how many go first} for the open round."""
        return parse_ballots(self.rounds.now()["ballots"], TOP)

    def was_tried(self, r):
        return (r["name"], r["version"]) in self.tried

    def find(self, q, lane="rust"):
        """What a search on the holders' page shows: packages that can be voted for, and a word about the one that was named if it can't."""
        if lane != "rust":
            if lane not in self.open_ballots():
                raise No(409, "That ballot isn't open in this round.")
            return {"named": None, "rows": self.ballots.search(lane, q)}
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
        line = lambda key, votes: {**self.ballots.item(key), "votes": votes, "mine": key in mine}
        now = self.rounds.now()
        open_ = self.open_ballots()
        return {**now, "ballots": [{"lane": k, "top": n} for k, n in open_.items()], "minimum": MINIMUM, "each": VOTES, "top": TOP, "counting": now["status"] in ("counting", "delayed"),
                "votes": [line(*v) for v in tally[:100]], "past": self.rounds.past(1, 3)["rounds"],
                "me": p and {"wallet": p["wallet"], "held": p["held"], "mine": mine, "left": max(0, VOTES - len(mine))}}

    # ---- counting a round, once its deadline has passed ----
    def _count(self):
        """(voters, wallets that still hold enough). Raises if a balance can't be read."""
        voters = [w for (w,) in self._rows("SELECT DISTINCT wallet FROM votes WHERE round=?", (self.round,))]
        return len(voters), {w for w in voters if self._read(w) >= MINIMUM}

    def _result(self, good):
        """What the round picks: (picks, what was voted for and isn't picked with the reason, votes that count)."""
        tally, picks, left = self._tally(good), [], []
        for lane, top in self.open_ballots().items():
            some = [(key, votes) for key, votes in tally if split(key)[0] == lane]
            picks += [(key, self.ballots.item(key)["version"] or "", votes) for key, votes in some[:top]]
            left += [{"name": split(key)[1], "lane": lane, "votes": votes, "why": f"below the top {top}"} for key, votes in some[top:]]
        known = {crate for crate, _ in tally}
        for crate, votes in self._rows("SELECT crate, COUNT(*) FROM votes WHERE round=? GROUP BY crate ORDER BY COUNT(*) DESC, crate", (self.round,)):
            if crate not in known:
                left.append({"name": split(crate)[1], "lane": split(crate)[0], "why": "its voters hold too little now" if self._waiting(crate) else "it had its answer before the count"})
        return picks, left, sum(v for _, v in tally)

    def funding(self):
        """The projects page: every project, with the votes it has in this round."""
        votes, now = dict(self._tally()), self.rounds.now()
        return {"projects": [{**p, "votes": votes.get(join("project", p["id"]), 0)} for p in self.ballots.projects.all()], "voting": now["voting"] and "project" in self.open_ballots(),
                "closes_at": now["closes_at"], "round": now["round"], "paying": paying()}

    def propose(self, cookie, body):
        why = self.ballots.projects.propose(self.holder(cookie), body)
        if why:
            raise No(400, why)

    def preview(self):
        """What counting would pick now. Changes nothing and names nobody."""
        voters, good = self._count()
        picks, left, votes = self._result(good)
        return {**self.rounds.now(), "voters": voters, "dropped": voters - len(good), "votes": votes, "picks": [{"crate": c, "version": v, "votes": k} for c, v, k in picks], "left_out": left}

    def close(self):
        """Count the round if its deadline has passed. If a balance can't be read, the votes stay and the round is counted later. A round
        without votes closes empty. Returns what was picked."""
        if not self.rounds.due():
            raise No(409, "This round isn't over yet.")
        n = self.round
        if not self.rounds.take():
            raise No(409, "already counting")
        try:
            voters, good = self._count()
            with self.lock:
                picks, left, votes = self._result(good)
            why = "" if picks else "Nobody voted." if not voters else "No vote counted: every package had its answer, or its voters hold too little now."
            self.rounds.finish(n, voters, voters - len(good), votes, picks, left, why)
        except BaseException as e:
            self.rounds.delay(n, "We couldn't read every voter's balance, so the count waits. All votes are kept." if isinstance(e, No) else "The count was interrupted and will be tried again. All votes are kept.")
            raise
        if self.ballots.projects:
            self.ballots.projects.chosen([split(c)[1] for c, _, _ in picks if split(c)[0] == "project"], n)
        return {"round": n, "voters": voters, "dropped": voters - len(good), "picks": [{"crate": c, "version": v, "votes": k} for c, v, k in picks]}

    def rounds_of(self, crate, lane="rust"):
        return self.rounds.of(join(lane, crate))
