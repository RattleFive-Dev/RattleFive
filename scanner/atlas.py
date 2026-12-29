"""What the map draws: every crate and package that we've read, most used first, and which of them use which.

One short list for each fact, so that 40,000 packages fit in a few hundred kilobytes. The page works out where each one stands.
"""
import gzip
import json
import threading
import time

from reach import sources
from reach.kinds import RESULTS as REACH
from .book import RESULTS as RUST

KEEP = 600                  # seconds that one drawing of the map is reused


class Atlas:
    def __init__(self, book, store):
        self.book, self.store, self.lock, self.made, self.body = book, store, threading.Lock(), None, b""
        self.listed, self.list = None, b""

    def gzipped(self):
        """The answer to /api/map. One request makes it and the others share it."""
        with self.lock:
            if self.made is None or time.monotonic() - self.made > KEEP:
                self.body, self.made = gzip.compress(json.dumps(self.draw(), separators=(",", ":")).encode(), 6), time.monotonic()
            return self.body

    def counts(self):
        """Today's numbers from what the site knows: only the newest version of each package that we've read."""
        with self.book.lock:
            rust = [r["result"] for r in self.book.records.values() if r["source"] == "crates"]
        out = {"rust": {"packages": len(rust), "newest_version_verified": rust.count("verified")}}
        for lang in ("python", "javascript"):
            rows = self.store._rows("SELECT name, version FROM packages WHERE lang=?", (lang,))
            out[lang] = {"packages": len(rows), "newest_version_proved": sum(bool(self.store.proved.get(lang, n, v)) for n, v in rows)}
        return out

    def versions(self):
        """The answer to /api/versions, the same for everybody: {language: {name: [newest version we've read, what was said about it]}}. A browser
        compares it with the packages that someone watches, so that nobody has to tell us which those are."""
        with self.lock:
            if self.listed is None or time.monotonic() - self.listed > KEEP:
                with self.book.lock:
                    out = {"rust": {r["name"]: [r["version"], r["result"]] for r in self.book.records.values() if r["source"] == "crates"}}
                for lang in ("python", "javascript"):
                    tried = self.store.proved.tried
                    out[lang] = {key: [v, "flagged" if result == "flagged" else "proved" if self.store.proved.get(lang, name, v) else "unproved" if (lang, key, v) in tried else "waiting"]
                                 for key, name, v, result in self.store._rows("SELECT key, name, version, result FROM packages WHERE lang=?", (lang,))}
                self.list, self.listed = gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 6), time.monotonic()
            return self.list

    def draw(self):
        with self.book.lock:
            crates = [r for r in self.book.records.values() if r["source"] == "crates"]
        out = {"rust": self.city(RUST, [(r["name"], r["version"], r["result"], r["downloads"], r["lines"], None) for r in crates])}
        for lang in ("python", "javascript"):
            rows = []
            for name, version, result, downloads, data in self.store._rows("SELECT name, version, result, downloads, data FROM packages WHERE lang=?", (lang,)):
                data = json.loads(data)
                rows.append((name, version, result, downloads, data["lines"], data["needs"]))
            out[lang] = self.city(REACH, rows, lang)
        return out

    def city(self, results, rows, lang=None):
        """names, r: the result as a place in `results`, d: downloads, l: lines, u: the places of the packages that it uses, m: how many more it uses that we haven't read, p: the places of the proved ones"""
        rows = sorted(rows, key=lambda r: (-(r[3] or 0), r[0]))
        out = {"results": list(results), "names": [r[0] for r in rows], "r": "".join(str(results.index(r[2])) for r in rows), "d": [r[3] for r in rows], "l": [r[4] for r in rows]}
        if lang:
            at = {sources.key(lang, r[0]): i for i, r in enumerate(rows)}
            needs = [{sources.key(lang, n) for n in r[5]} - {sources.key(lang, r[0])} for r in rows]
            out["u"] = [sorted(at[n] for n in some if n in at) for some in needs]
            out["m"] = [sum(n not in at for n in some) for some in needs]
            out["p"] = [i for i, r in enumerate(rows) if self.store.proved.get(lang, r[0], r[1])]          # only the very release that was proved
        return out
