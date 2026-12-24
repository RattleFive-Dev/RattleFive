"""Walks PyPI and npm from the most used package down, watches for new releases of the ones it has read, and answers what visitors ask for."""
import collections
import json
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.error

from . import sources
from .kinds import KINDS

RUN = pathlib.Path(__file__).with_name("run.py")
RULES = 2                      # goes up when the checks change, so that every package is read again
MOST = 10_000                  # packages of each language that are read without being asked for
WATCH_EVERY = 300              # seconds between looks at what's new
LISTS_EVERY = 7 * 86400
SECONDS = 120                  # the longest that reading one package may take
SAYS = {"flagged": "FLAGGED for a person to look at", "reaches": "reaches out", "unclear": "can't tell", "leans": "keeps to itself; uses other packages", "closed": "keeps to itself"}
SHORT = {"install": "runs at install", "network": "network", "programs": "other programs", "code": "makes code", "env": "environment", "files": "files", "storage": "browser storage", "host": "computer details",
         "native": "compiled code", "hidden": "something we can't follow"}
TONE = {"flagged": "high", "reaches": "", "unclear": "medium", "leans": "ok", "closed": "ok"}


def read(lang, archive):
    """What one archive's code can reach, worked out in a process of its own."""
    data = sources.archive(archive)
    try:
        done = subprocess.run([sys.executable, "-I", str(RUN), lang, "wheel" if archive["wheel"] else "source"], input=data, capture_output=True, timeout=SECONDS)
    except subprocess.TimeoutExpired:
        done = None
    if done is None or done.returncode:
        return {"result": "unclear", "note": "Reading it took too long or used too much memory, so we stopped.", "reach": {}, "flags": [], "uses": [], "files": 0, "lines": 0}
    return json.loads(done.stdout)


def gained(new, old):
    """Kinds that the older release's code had no sign of. When either couldn't be read in full, there's nothing to compare."""
    if new["note"] or old["note"]:
        return []
    out = [k for k in KINDS if k in new["reach"] and k not in old["reach"] and k != "hidden"]
    return out


class Reacher(threading.Thread):
    def __init__(self, store, asked, log, pace=1.5, walk=True):
        super().__init__(daemon=True)
        self.store, self.asked, self.log, self.pace, self.walk = store, asked, log, pace, walk
        self.lists, self.fresh, self.news, self.known = {}, collections.deque(), sources.News(), {}
        self.looked = self.listed = 0.0
        self.turn = 0

    # ---- one package ----
    def check(self, lang, name, downloads=None, info=None):
        """Reads the newest release and the one before it, and saves what it finds. Raises NotThere."""
        info = info or sources.FIND[lang](name)
        new = read(lang, info["archive"])
        old = None
        if info["before"] and not new["note"]:
            try:
                old = read(lang, info["before"]["archive"])
            except Exception:                                # the comparison is extra: the check stands without it
                old = None
        try:
            ids = sources.advisories(lang, [(info["name"], info["version"])]).get((info["name"], info["version"]), [])
        except Exception:
            ids = None
        bad = [i for i in ids or [] if i.startswith("MAL-")]
        if bad:
            new["flags"].insert(0, {"title": f"OSV, a public list of security reports, says this release is malware ({', '.join(bad)[:80]})", "path": "", "line": None})
            new["result"] = "flagged"
        if downloads is None and lang == "javascript":
            try:
                downloads = sources.downloads(info["name"])
            except Exception:
                downloads = None
        elif downloads is None:
            downloads = self.known.get(("python", sources.key("python", info["name"])))
        answer = {**new, "gained": gained(new, old) if old else [], "before": info["before"]["version"] if old else None, "advisories": ids, "needs": info["needs"],
                  "released": info["released"], "file": info["archive"]["file"]}
        self.store.save(lang, info, answer, downloads, RULES)
        self.known.setdefault((lang, "names"), set()).add(sources.key(lang, info["name"]))
        what = ", ".join(SHORT[k] for k in KINDS if k in new["reach"])
        self.log(f"{info['name']} {info['version']}  {SAYS[new['result']]}" + (f": {what}" if new["result"] == "reaches" else ""), TONE[new["result"]], sources.HOME[lang].lower())
        if answer["gained"]:
            self.log(f"  new since {answer['before']}: {', '.join(KINDS[k].lower() for k in answer['gained'])}", "medium", sources.HOME[lang].lower())
        return info["name"]

    def answer(self, ask):
        lang, name, key = ask["kind"], ask["name"], ask["key"]
        try:
            self.asked.done(key, [self.check(lang, name)])
        except sources.NotThere as e:
            self.asked.fail(key, str(e))
        except ValueError:
            self.asked.fail(key, "It's too large to read here.")
        except Exception as e:
            self.asked.fail(key, "The check failed on our side. Try again later.")
            self.log(f"error   a visitor's check: {type(e).__name__}", "high", "error")

    # ---- what to read next ----
    def load_lists(self):
        for lang in sources.LANGUAGES:
            rows = sources.most_used(lang, MOST)
            self.lists[lang] = collections.deque(rows)
            for name, n in rows:
                if n is not None:
                    self.known[(lang, sources.key(lang, name))] = n
            self.known[(lang, "names")] = self.store.names(lang)
        self.listed = time.time()

    def look_for_news(self):
        self.looked = time.time()
        for lang in sources.LANGUAGES:
            ours = self.known.get((lang, "names"), set())
            some = [n for n in getattr(self.news, lang)() if sources.key(lang, n) in ours]
            self.fresh.extend((lang, n) for n in some if (lang, n) not in self.fresh)

    def next(self):
        """(language, name, downloads) or None when there's nothing to do for now."""
        if not self.walk:
            return None
        if not self.lists or time.time() - self.listed > LISTS_EVERY:
            self.load_lists()
        if time.time() - self.looked > WATCH_EVERY:
            self.look_for_news()
        if self.fresh:
            return (*self.fresh.popleft(), None)
        for _ in range(2):                                   # Python and JavaScript take turns
            self.turn += 1
            lang = sources.LANGUAGES[self.turn % 2]
            rows = self.lists[lang]
            while rows:
                name, n = rows.popleft()
                have = self.store.has(lang, name)
                if not have or have[1] != RULES:
                    return lang, name, n
        return None

    def run(self):
        while True:
            try:
                ask = self.asked.next(sources.LANGUAGES)
                if ask:
                    self.answer(ask)
                    continue
                todo = self.next()
                if not todo:
                    time.sleep(1)
                    continue
                lang, name, n = todo
                try:
                    info = sources.FIND[lang](name)
                    have = self.store.has(lang, name)
                    if not have or have != (info["version"], RULES):
                        self.check(lang, name, n, info)
                except (sources.NotThere, ValueError):       # withdrawn, or too large to fetch
                    continue
                self.rest()
            except Exception as e:
                said = re.sub(r"https?://\S+", "(address)", str(e))[:120]
                self.log(f"error   {type(e).__name__}: {said}", "high", "error")
                self.rest(20)

    def rest(self, seconds=None):
        """Waits, but not while a visitor does."""
        until = time.time() + (self.pace if seconds is None else seconds)
        while time.time() < until and not self.asked.ready(sources.LANGUAGES):
            time.sleep(0.2)
