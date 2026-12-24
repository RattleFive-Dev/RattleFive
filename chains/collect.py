"""After sample.py: which contracts were used together, and what they call themselves.   python chains/collect.py CHAIN   (not for bitcoin)
chains/samples/CHAIN.json: tx = the contracts active in each sampled transaction, code = which called addresses are contracts, names = what the busiest call themselves."""
import csv, json, sys, time, pathlib, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
HERE = pathlib.Path(__file__).parent; ch = sys.argv[1]; t0 = time.time()
def http(u, data, tries=5):
    for i in range(tries):
        try:
            r = urllib.request.Request(u, json.dumps(data).encode(), {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
            return json.loads(urllib.request.urlopen(r, timeout=25).read())
        except Exception as e: err = e; time.sleep(1.2 * (i + 1))
    print("fail", ch, str(err)[:90], file=sys.stderr)
q = lambda m, p, i=1: dict(jsonrpc="2.0", id=i, method=m, params=p)
calls = Counter(r[3] for r in csv.reader(open(HERE / f"samples/{ch}.csv")) if r[0] == "0" and r[4] == "1")
out = {"chain": ch, "at": int(t0), "missed": 0}
if ch != "solana":
    u, nb, span, size = {"ethereum": ("https://ethereum-rpc.publicnode.com", 40, 7200, 20), "base": ("https://base-rpc.publicnode.com", 90, 43200, 20), "robinhood": ("https://robinhood-rpc.publicnode.com", 500, 730000, 20)}[ch]
    n = int(http(u, q("eth_blockNumber", []))["result"], 16) - 50
    def block(k):
        r = (http(u, q("eth_getBlockReceipts", [hex(n - k * span // nb)])) or {}).get("result")
        return None if r is None else [sorted({l["address"] for l in t["logs"]} | ({t["to"]} if t.get("to") and t["logs"] else set())) for t in r if t.get("type") not in ("0x7e", "0x6a")]
    def many(reqs):          # answers by id, in small batches
        got = {}
        def one(part):
            r = http(u, part); return {x["id"]: x.get("result") for x in r if isinstance(x, dict)} if isinstance(r, list) else {}
        with ThreadPoolExecutor(3) as ex:
            for g in ex.map(one, [reqs[i:i + size] for i in range(0, len(reqs), size)]): got.update(g)
        return got
    with ThreadPoolExecutor(3) as ex: T = list(ex.map(block, range(nb)))
    out["missed"] = sum(t is None for t in T); out["blocks"] = nb; out["tx"] = [x for t in T if t for x in t if x]
    A = [a for a, _ in calls.most_common()]; code = many([q("eth_getCode", [a, "latest"], i) for i, a in enumerate(A)])
    out["code"] = {a: ("?" if code.get(i) is None else "wallet" if code[i] == "0x" or code[i].startswith("0xef0100") else "contract") for i, a in enumerate(A)}
    top = A[:250]; got = many([q("eth_call", [{"to": a, "data": "0x06fdde03"}, "latest"], i) for i, a in enumerate(top)])
    def text(h):
        try:
            b = bytes.fromhex(h[2:]); return (b[64:64 + int.from_bytes(b[32:64], "big")] if len(b) > 64 else b.rstrip(b"\0")).decode()
        except Exception: return ""
    out["names"] = {a: t for i, a in enumerate(top) if (t := text(got.get(i) or "0x"))}
else:
    u = "https://api.mainnet-beta.solana.com"; s = http(u, q("getSlot", []))["result"] - 100; T = []
    base = {"Vote111111111111111111111111111111111111111", "ComputeBudget111111111111111111111111111111", "11111111111111111111111111111111", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}
    for k in range(12):
        r = http(u, q("getBlock", [s - k * 18000, dict(encoding="json", maxSupportedTransactionVersion=1, rewards=False, transactionDetails="full")])); time.sleep(1.3)
        b = (r or {}).get("result")
        if not b: out["missed"] += 1; continue
        for t in b["transactions"]:
            la = t["meta"].get("loadedAddresses") or {}; ks = t["transaction"]["message"]["accountKeys"] + la.get("writable", []) + la.get("readonly", [])
            I = t["transaction"]["message"]["instructions"] + [i for x in t["meta"].get("innerInstructions") or [] for i in x["instructions"]]
            T.append(sorted({ks[i["programIdIndex"]] for i in I} - base))
    out["blocks"] = 12; out["tx"] = [t for t in T if t]; out["code"] = {}; out["names"] = {}
(HERE / f"samples/{ch}.json").write_text(json.dumps(out), encoding="utf-8")
print(ch, "%.0fs" % (time.time() - t0), "tx", len(out["tx"]), "missed", out["missed"], "called", len(calls), Counter(out["code"].values()), "names", len(out["names"]))
print("  ", ascii(list(out["names"].values())[:40]))
