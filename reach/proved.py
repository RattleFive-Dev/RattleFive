"""What Quixote and Hail proved, from the results files in their folders: that a release can't reach outside itself on its own.

A proof holds for the very release that was read and no other. A package without one was either never tried or not proved, and neither
means that something is wrong with it.
"""
import json
import pathlib

from . import sources

HERE = pathlib.Path(__file__).parent.parent
BY = {"python": ("Quixote", "quixote"), "javascript": ("Hail", "hail")}


class Proved:
    def __init__(self, folder=HERE):
        self.found = {}                      # (language, key, version): the day it was proved
        self.tried = set()                   # the same for every release that was tried, proved or not
        for lang, (_, name) in BY.items():
            for file in sorted((pathlib.Path(folder) / name / "results").glob("*.jsonl"), key=lambda f: f.stem):
                for line in file.read_text(encoding="utf-8").splitlines():
                    self.take(lang, json.loads(line), file.stem[:10])

    def take(self, lang, r, day):
        """One row of the results. A later one has the last word."""
        at = (lang, sources.key(lang, r["name"]), r["version"])
        self.tried.add(at)
        if r["proved"] is True and r["prover"] is True and r["checker"] is True:
            self.found[at] = day
        else:
            self.found.pop(at, None)

    def get(self, lang, name, version):
        """{"by": "Hail", "on": "2026-12-24"}, or None."""
        on = self.found.get((lang, sources.key(lang, name), version)) if lang in BY else None
        return on and {"by": BY[lang][0], "on": on}

    def releases(self, lang):
        """[(key, version), ...] for one language."""
        return [(k, v) for l, k, v in list(self.found) if l == lang]
