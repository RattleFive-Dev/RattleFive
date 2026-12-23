"""The table behind the page's search: one small record for each crate or repository, kept in memory.

The registry on disk stays the source. A record is read again whenever its row changes, so a search never has to
parse 30,000 JSON columns.
"""
import threading
import time

RESULTS = ("verified", "passed", "turned_down", "waiting", "held", "flagged")
SORTS = ("downloads", "name", "lines", "unsafe", "seconds", "at")
SIZES = {"100": (0, 100), "200": (100, 200), "400": (200, 400), "800": (400, 800), "more": (800, float("inf"))}
PER_PAGE = 50
KEEP_SECONDS = 4          # the same search asked again within this gets the same answer


def result_of(status, source, rattle, tier):
    """The one word that the table shows.

    verified      Rattle's compiler passed it with all its default features
    passed        it passed, but we don't count it (features left out, or nothing of its own to prove)
    turned_down   Rattle's compiler refused it
    waiting       the scan didn't flag it and it could go through Rattle
    held          the scan didn't flag it, but it can't go through Rattle yet
    flagged       the scan wants a person to look
    """
    if status in ("verified", "flagged"):
        return status
    if rattle == "uncounted":
        return "passed"
    if rattle and rattle not in ("error", "not_portable"):
        return "turned_down"
    if status == "ready" and source == "crates" and tier not in ("blocked", "needs_proof", "empty"):
        return "waiting"
    return "held"


def plain(text):
    """crates.io treats - and _ in names as the same."""
    return text.lower().replace("-", "_")


class Book:
    def __init__(self, registry):
        self.reg, self.lock, self.recent = registry, threading.Lock(), {}
        self.records = {r["id"]: r for r in map(self.record, registry.brief())}
        self.by_crate = {plain(r["name"]): r["id"] for r in self.records.values() if r["source"] == "crates"}
        self.by_repo = {}
        for r in self.records.values():
            self.by_repo.setdefault(r["repo"].lower(), set()).add(r["id"])
        self.others = {}                        # crate -> version -> what Rattle said about that release
        for r in registry.releases():
            self.release(r)
        registry.changed = self.update

    def release(self, r):
        """Take in a result about a release other than the one that the table shows."""
        with self.lock:
            self.others.setdefault(plain(r["crate"]), {})[r["version"]] = {
                "crate": r["crate"], "version": r["version"], "result": result_of("", "crates", r["status"], None) if r["status"] != "verified" else "verified",
                "seconds": r["seconds"], "at": r["at"]}

    def other_releases(self, crate):
        with self.lock:
            return sorted(self.others.get(plain(crate), {}).values(), key=lambda r: [int(x) if x.isdecimal() else -1 for x in r["version"].split(".")], reverse=True)

    @staticmethod
    def record(row):
        full, url, status, lic, stars, scanned, crate, version, source, downloads, src, rs, unsafe, rattle, seconds, checked, tier = row
        repo = full.split(" › ")[0]
        return {"id": full, "name": crate or repo, "version": version or "", "repo": repo, "source": "crates" if source == "crates" else "github",
                "result": result_of(status, source, rattle, tier), "tier": tier, "lines": rs if src is None else src, "unsafe": unsafe,
                "downloads": downloads, "stars": stars, "license": lic, "seconds": seconds, "at": checked or scanned,
                "key": plain(f"{crate or ''} {full}")}

    def update(self, full_name):
        for row in self.reg.brief(full_name):
            r = self.record(row)
            with self.lock:
                self.records[r["id"]] = r
                self.by_repo.setdefault(r["repo"].lower(), set()).add(r["id"])
                if r["source"] == "crates":
                    self.by_crate[plain(r["name"])] = r["id"]

    def known(self, kind, name):
        """The records for a crate's name, or for everything read from one repository."""
        with self.lock:
            if kind == "crate":
                found = self.by_crate.get(plain(name))
                return [found] if found else []
            return sorted(self.by_repo.get(name.lower(), ()))

    def versions(self, packages):
        """What we have for each [name, version] of someone's project: the result, and the version that it's about, which may be another one."""
        out = []
        with self.lock:
            for name, version in packages:
                r = self.records.get(self.by_crate.get(plain(name)))
                same = self.others.get(plain(name), {}).get(version)
                if same and not (r and r["version"] == version):
                    r = {"name": same["crate"], "version": version, "result": same["result"], "downloads": r and r["downloads"]}
                out.append(r and {"name": r["name"], "version": r["version"], "result": r["result"], "downloads": r["downloads"]})
        return out

    def find(self, q="", result="", size="", sort="downloads", desc=True, page=1, repo=False):
        """One page of the table, and how many records each result has under the same search."""
        ask = (q, result, size, sort, desc, page, repo)
        with self.lock:
            kept = self.recent.get(ask)
            if kept and time.time() - kept[0] < KEEP_SECONDS:
                return kept[1]
            rows = list(self.records.values())
        want = plain(q)
        if repo:
            rows = [r for r in rows if r["repo"].lower() == q.lower()]
        elif want:
            rows = [r for r in rows if want in r["key"]]
        if size in SIZES:
            low, high = SIZES[size]
            rows = [r for r in rows if r["lines"] is not None and low <= r["lines"] < high]
        counts = dict.fromkeys(RESULTS, 0)
        for r in rows:
            counts[r["result"]] += 1
        if result in RESULTS:
            rows = [r for r in rows if r["result"] == result]
        sort = sort if sort in SORTS else "downloads"
        value = (lambda r: plain(r["name"])) if sort == "name" else (lambda r: r[sort])
        there = sorted((r for r in rows if value(r) is not None), key=lambda r: (value(r), r["id"]), reverse=desc)
        rows = there + [r for r in rows if value(r) is None]            # what has no value comes last either way
        if want and not repo:                                           # the crate with exactly that name comes first
            rows.sort(key=lambda r: plain(r["name"]) != want)
        pages = max(1, -(-len(rows) // PER_PAGE))
        page = min(max(1, page), pages)
        out = {"total": len(rows), "page": page, "pages": pages, "counts": counts,
               "rows": [{k: v for k, v in r.items() if k != "key"} for r in rows[(page - 1) * PER_PAGE:page * PER_PAGE]]}
        with self.lock:
            if len(self.recent) > 200:
                self.recent.clear()
            self.recent[ask] = (time.time(), out)
        return out
