"""Turn the samples into data/chains.json, which the page draws.   python chains/build.py
A building is a contract that was called in the latest 24-hour sample. Wallets are left out, and Bitcoin's addresses never leave this script.
A road joins two contracts that were active in the same transactions clearly more often than in 40 shuffled copies of the ledger that keep
every transaction's size and every contract's popularity."""
import csv, json, math, pathlib, random, re, time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
HERE = pathlib.Path(__file__).parent; CHAINS = ["ethereum", "base", "robinhood", "solana", "bitcoin"]; SHUFFLES, LEAST, SURPLUS = 40, 3, 3.0
RESULTS = ["old", "month", "new", "burst"]; BURST = {"0x3abe1cd339f8b94d4ab0eaaa4e02fdda35a9953f"}
PLUMBING = {"11111111111111111111111111111111", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
# Solana programs carry no name of their own, so these few well-known ones are written in by hand.
SOLANA = {"pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA": "PumpSwap", "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P": "Pump.fun", "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4": "Jupiter", "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C": "Raydium CPMM", "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK": "Raydium CLMM", "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8": "Raydium AMM", "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc": "Orca Whirlpools", "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo": "Meteora DLMM", "cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG": "Meteora DAMM v2"}
def plain(s):
    """A name a contract gave itself, or nothing if it isn't short plain text or carries a link."""
    s = " ".join(s.split())
    return s if 2 <= len(s) <= 48 and all(c.isascii() and c.isprintable() or c == "•" for c in s) and not re.search(r"https?:|www\.|t\.me|\.(com|io|xyz|org|net|app|gg|fi)\b|claim|airdrop|reward", s, re.I) else ""
def shuffled(L, rng):
    L = [set(t) for t in L]; slots = [(i, x) for i, t in enumerate(L) for x in sorted(t)]; N = len(slots)
    for _ in range(N * 6):
        p, r = int(rng.random() * N), int(rng.random() * N); (i, x), (j, y) = slots[p], slots[r]
        if i != j and x != y and y not in L[i] and x not in L[j]:
            L[i].remove(x); L[i].add(y); L[j].remove(y); L[j].add(x); slots[p] = (i, y); slots[r] = (j, x)
    return L
def pairs(L, keep):
    e = Counter()
    for t in L:
        t = sorted(x for x in t if x in keep)
        for i, a in enumerate(t):
            for b in t[i + 1:]: e[a, b] += 1
    return e
def one(ch):
    seen, calls, who = defaultdict(set), Counter(), defaultdict(set)
    for day, _, sender, to, call in csv.reader(open(HERE / f"samples/{ch}.csv")):
        if call == "1" or ch == "bitcoin":
            seen[to].add(int(day))
            if day == "0": calls[to] += 1; who[to].add(sender)
    raw = json.loads((HERE / f"samples/{ch}.json").read_text("utf-8")) if ch != "bitcoin" else {"code": {}, "names": {}, "tx": []}
    alone = 0
    if ch == "bitcoin": alone = sum(n == 1 for n in calls.values()); here = [a for a in calls if calls[a] > 1]
    else: here = [a for a in calls if a not in PLUMBING and raw["code"].get(a, "contract") == "contract"]
    here.sort(key=lambda a: (-calls[a], a)); at = {a: i for i, a in enumerate(here)}
    kind = lambda a: "burst" if a in BURST else "old" if max(seen[a]) >= 90 else "month" if max(seen[a]) >= 7 else "new"
    names = {a: plain(n) for a, n in {**{a: n for a, n in raw.get("source", {}).items() if n}, **raw["names"], **(SOLANA if ch == "solana" else {})}.items()}
    multi = [t for t in raw["tx"] if 2 <= len(t) <= 30]; real = pairs(multi, at); s1, s2 = Counter(), Counter(); rng = random.Random(5); fake = 0
    want = {k for k, n in real.items() if n >= LEAST}; tests = []
    for _ in range(SHUFFLES if multi else 0): tests.append(pairs(shuffled(multi, rng), at))
    for t in tests:
        for k, n in t.items(): s1[k] += n; s2[k] += n * n
    def surplus(k, n, a, b, m): mean = a / m; return (n - mean) / math.sqrt(max(b / m - mean * mean, mean, 0.25))
    roads = [(k, n) for k, n in real.items() if n >= LEAST and surplus(k, n, s1[k], s2[k], SHUFFLES) >= SURPLUS]
    for t in tests:          # the same rule, on each shuffled ledger against the others: how many roads chance alone would draw
        fake += sum(n >= LEAST and surplus(k, n, s1[k] - n, s2[k] - n * n, SHUFFLES - 1) >= SURPLUS for k, n in t.items())
    roads = sorted((*sorted((at[a], at[b])), n) for (a, b), n in roads)
    city = {"results": RESULTS, "names": here if ch != "bitcoin" else [""] * len(here), "t": [names.get(a, "") if ch != "bitcoin" else "" for a in here], "r": "".join(str(RESULTS.index(kind(a))) for a in here), "c": [calls[a] for a in here], "w": [len(who[a]) for a in here],
            "roads": [list(r) for r in roads], "alone": alone, "all": sum(calls.values()), "wallets": sum(v == "wallet" for v in raw["code"].values()), "chance": round(fake / SHUFFLES, 1) if multi else 0, "pairs": len(real)}
    return ch, city, here if ch != "bitcoin" else []
if __name__ == "__main__":
    t0 = time.time()
    with ProcessPoolExecutor(4) as ex: got = list(ex.map(one, CHAINS))
    out = {"day": "2026-12-24", "chains": {c: d for c, d, _ in got}}; where = defaultdict(list)
    for c, _, here in got:
        for i, a in enumerate(here): where[a].append([c, i])
    out["same"] = [v for v in where.values() if len(v) > 1]
    (HERE.parent / "data").mkdir(exist_ok=True); (HERE.parent / "data/chains.json").write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    for c, d, _ in got: print(c, "buildings", len(d["names"]), "kinds", dict(Counter(RESULTS[int(k)] for k in d["r"])), "roads", len(d["roads"]), "of", d["pairs"], "chance", d["chance"], "wallets", d["wallets"], "alone", d["alone"], "named", sum(map(bool, d["t"])))
    print("same", len(out["same"]), "bytes", (HERE.parent / "data/chains.json").stat().st_size, "%.0fs" % (time.time() - t0))
