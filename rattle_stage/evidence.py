"""Prechecks the most downloaded ready crates and shows the hashes, so anyone can compare them.

    python -m rattle_stage.evidence READY.jsonl COUNT LOG.json

Each crate is downloaded, hashed, and its hash compared with the checksum in the crates.io index. Then it is read
against Rattle's documented limits. The whole run is done twice, with fresh downloads, and the two results compared.
It is an estimate: nothing here compiles a crate or runs Rattle.
"""
import hashlib, json, pathlib, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

from scanner.sources import CratesIO
from . import prescan

RATTLE = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
sha = lambda b: hashlib.sha256(b).hexdigest()


def published(crate, version):
    """The checksum crates.io lists for a version."""
    n = crate.lower()
    folder = f"{len(n)}" if len(n) < 3 else f"3/{n[0]}" if len(n) == 3 else f"{n[:2]}/{n[2:4]}"
    ask = urllib.request.Request(f"https://index.crates.io/{folder}/{n}", headers={"User-Agent": "crate-precheck/1"})
    with urllib.request.urlopen(ask, timeout=30) as r:
        for line in r.read().decode("utf-8").splitlines():
            row = json.loads(line)
            if row["vers"] == version:
                return row["cksum"]


def one(row):
    crate, version = row[1], row[2]
    archive = CratesIO.download(None, crate, version)
    r = prescan.prescan(archive, crate, version)
    return {"crate": crate, "version": version, "sha256": sha(archive), "published": published(crate, version),
            "tier": r["tier"], "lines": r["lines"], "reasons": r["reasons"]}


def main(ready, count, log):
    rows = [json.loads(line) for line in open(ready, encoding="utf-8")]
    rows = [r for r in rows if r[1] and r[2]][:int(count)]
    t0, events, sums = time.time(), [], []

    def say(kind, **data):
        events.append({"t": round(time.time() - t0, 3), "kind": kind, **data})
        print(json.dumps(events[-1], ensure_ascii=False), flush=True)

    say("start", crates=len(rows), rattle=RATTLE, rules=sha(pathlib.Path(prescan.__file__).read_bytes()))
    for run in (1, 2):
        results = []
        with ThreadPoolExecutor(4) as pool:
            for r in pool.map(one, rows):
                results.append(r)
                say("crate", run=run, **r)
        body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in results).encode()
        sums.append(sha(body))
        pathlib.Path(log).with_suffix(f".run{run}.jsonl").write_bytes(body)
        tally = {t: sum(r["tier"] == t for r in results) for t in prescan.TIERS}
        say("run", run=run, sha256=sums[-1], matched=sum(r["sha256"] == r["published"] for r in results), tally=tally)
    say("end", same=sums[0] == sums[1])
    pathlib.Path(log).write_text(json.dumps(events, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
