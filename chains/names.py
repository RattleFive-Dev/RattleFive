"""Names from published source code (sourcify.dev, an open archive) for busy or connected contracts that have none of their own.
After build.py: python chains/names.py CHAIN (ethereum, base or robinhood), then build.py again.
     It stops after 45 seconds and keeps what it has; run it again to carry on."""
import json, pathlib, re, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
END = time.time() + 45; HERE = pathlib.Path(__file__).parent; ch = sys.argv[1]; ID = {"ethereum": 1, "base": 8453, "robinhood": 4663}[ch]
DULL = re.compile("proxy|diamond|beacon|^safe|^contract$", re.I)
def get(a):
    """The archive's record, {} if it has none, None if it couldn't be asked."""
    for i in range(3):
        if time.time() > END: return None
        try: return json.loads(urllib.request.urlopen(urllib.request.Request(f"https://sourcify.dev/server/v2/contract/{ID}/{a}?fields=compilation.name,proxyResolution", headers={"User-Agent": "Mozilla/5.0"}), timeout=10).read())
        except urllib.error.HTTPError as e:
            if e.code == 404: return {}
            time.sleep(2 * (i + 1))
        except OSError: time.sleep(1 + i)
def ask(a):
    r = get(a)
    if r is None: return a, None
    name = (r.get("compilation") or {}).get("name") or ""
    for x in ((r.get("proxyResolution") or {}).get("implementations") or [])[:1]:
        name = ((get(x["address"]) or {}).get("compilation") or {}).get("name") or name
    return a, "" if DULL.search(name) else name
c = json.loads((HERE.parent / "data/chains.json").read_text("utf-8"))["chains"][ch]; f = HERE / f"samples/{ch}.json"; raw = json.loads(f.read_text("utf-8")); had = raw.setdefault("source", {})
joined = {i for r in c["roads"] for i in r[:2]}; want = [a for i, a in enumerate(c["names"]) if not c["t"][i] and a not in had and (i < 60 or i in joined)]
with ThreadPoolExecutor(3) as ex: got = dict(ex.map(ask, want))
had.update({a: n for a, n in got.items() if n is not None}); f.write_text(json.dumps(raw), encoding="utf-8")
print(ch, "asked", len(want), "named", sum(map(bool, had.values())), "unanswered", sum(n is None for n in got.values()), ascii([n for n in had.values() if n][:16]))
