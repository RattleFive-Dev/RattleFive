"""What the long snake on the front page is made of: one scale for each crate, the most downloaded ones of every result,
in the same mix as the whole registry. The page works out which scale is whose."""
import gzip
import json
import threading
import time

from .book import RESULTS

KEEP = 60                   # seconds that one answer is reused
SCALES = 3000               # more than the longest snake has


class Skin:
    def __init__(self, book):
        self.book, self.lock, self.made, self.body = book, threading.Lock(), None, b""

    def gzipped(self):
        """The answer to /api/skin. One request makes it and the others share it."""
        with self.lock:
            if self.made is None or time.monotonic() - self.made > KEEP:
                self.body, self.made = gzip.compress(json.dumps(self.draw(), separators=(",", ":")).encode(), 6), time.monotonic()
            return self.body

    def draw(self):
        """counts: every crate and repository, by result. scales: [name, lines, downloads] of crates, by result, most downloaded first"""
        with self.book.lock:
            rows = list(self.book.records.values())
        by = {k: [] for k in RESULTS}
        for r in rows:
            by[r["result"]].append(r)
        out = {}
        for k, some in by.items():
            most = -(-SCALES * len(some) // len(rows)) if rows else 0       # rounded up, so that a rare result still has a scale
            crates = sorted((r for r in some if r["source"] == "crates"), key=lambda r: (-(r["downloads"] or 0), r["name"]))
            out[k] = [[r["name"], r["lines"], r["downloads"]] for r in crates[:most]]
        return {"counts": {k: len(v) for k, v in by.items()}, "scales": out}
