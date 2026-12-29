"""What we know about Python and JavaScript packages: one row for each, about the newest release that we've read."""
import json
import threading
import time

from . import sources
from .kinds import KINDS, RESULTS
from .proved import Proved

PER_PAGE = 50
SCHEMA = """
CREATE TABLE IF NOT EXISTS packages (
    lang TEXT NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL, version TEXT NOT NULL, result TEXT NOT NULL, gained TEXT NOT NULL DEFAULT '',
    downloads INTEGER, rules INTEGER NOT NULL, at REAL NOT NULL, data TEXT NOT NULL, PRIMARY KEY (lang, key));
CREATE TABLE IF NOT EXISTS tries (lang TEXT NOT NULL, key TEXT NOT NULL, version TEXT NOT NULL, proved INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (lang, key, version));   -- what the nightly runs of Quixote and Hail said
CREATE INDEX IF NOT EXISTS packages_find ON packages (lang, key, result, gained, downloads, at);
"""


class Store:
    def __init__(self, registry, proved=None):
        self.reg, self.proved = registry, proved or Proved()
        self.kept, self.lock = {}, threading.Lock()
        with registry.lock:
            registry.db.executescript(SCHEMA)
            registry.db.commit()
            for lang, name, version, good, day in registry.db.execute("SELECT lang, key, version, proved, day FROM tries ORDER BY day").fetchall():
                self.proved.take(lang, {"name": name, "version": version, **dict.fromkeys(("proved", "prover", "checker"), good == 1)}, day)

    def _rows(self, sql, args=()):
        with self.reg.lock:
            return self.reg.db.execute(sql, args).fetchall()

    def save(self, lang, info, answer, downloads, rules):
        """`answer` is what reach/worker.py put together. `gained` lists the kinds that the release before it didn't have."""
        row = (lang, sources.key(lang, info["name"]), info["name"], info["version"], answer["result"], ",".join(answer["gained"]), downloads, rules, time.time(), json.dumps(answer))
        with self.reg.lock:
            self.reg.db.execute("INSERT INTO packages VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (lang, key) DO UPDATE SET name=excluded.name, version=excluded.version, result=excluded.result, "
                                "gained=excluded.gained, downloads=COALESCE(excluded.downloads, downloads), rules=excluded.rules, at=excluded.at, data=excluded.data", row)
            self.reg.db.commit()

    def take(self, lang, rows, day):
        """What one night's run of Quixote or Hail said. A row counts as proved only if both of its programs agreed."""
        good = lambda r: r["proved"] is True and r["prover"] is True and r["checker"] is True
        with self.reg.lock:
            self.reg.db.executemany("INSERT OR REPLACE INTO tries VALUES (?,?,?,?,?)", [(lang, sources.key(lang, r["name"]), r["version"], good(r), day) for r in rows])
            self.reg.db.commit()
        for r in rows:
            self.proved.take(lang, r, day)

    def to_prove(self, lang, most):
        """[[name, version], ...] that Quixote or Hail hasn't tried: first new releases of packages that were proved before, then the ones that we
        found nothing in, then the rest, most used first."""
        before = {k for k, _ in self.proved.releases(lang)}
        rows = [r for r in self._rows("SELECT key, name, version, result, downloads FROM packages WHERE lang=? AND result != 'flagged'", (lang,)) if (lang, r[0], r[2]) not in self.proved.tried]
        rows.sort(key=lambda r: (r[0] not in before, r[3] not in ("closed", "leans"), -(r[4] or 0), r[0]))
        return [[r[1], r[2]] for r in rows[:most]]

    def has(self, lang, name):
        """(version, rules) of what we have, or None."""
        found = self._rows("SELECT version, rules FROM packages WHERE lang=? AND key=?", (lang, sources.key(lang, name)))
        return found[0] if found else None

    def names(self, lang):
        return {k for (k,) in self._rows("SELECT key FROM packages WHERE lang=?", (lang,))}

    def one(self, lang, name):
        found = self._rows("SELECT name, version, result, gained, downloads, at, data FROM packages WHERE lang=? AND key=?", (lang, sources.key(lang, name)))
        if not found:
            return None
        name, version, result, gained, downloads, at, data = found[0]
        out = {"language": lang, "name": name, "version": version, "result": result, "downloads": downloads, "at": at, **json.loads(data), "proved": self.proved.get(lang, name, version)}
        out["gained"] = [g for g in gained.split(",") if g]
        out["needs"] = [{"name": n, "result": r and r["result"], "version": r and r["version"]} for n, r in zip(out["needs"], self.versions(lang, [[n, ""] for n in out["needs"]]))]
        return out

    def versions(self, lang, packages):
        """What we have for each [name, version], in the same order: the result and the version that it's about, which may be another one."""
        have, keys = {}, [sources.key(lang, n) for n, _ in packages]
        for i in range(0, len(keys), 400):
            some = keys[i:i + 400]
            for k, *r in self._rows(f"SELECT key, name, version, result, gained, downloads, data FROM packages WHERE lang=? AND key IN ({','.join('?' * len(some))})", (lang, *some)):
                have[k] = {"name": r[0], "version": r[1], "result": r[2], "gained": [g for g in r[3].split(",") if g], "downloads": r[4], "reach": list(json.loads(r[5])["reach"])}
        return [have.get(k) for k in keys]

    def find(self, lang, q="", result="", gained=False, page=1, proved=False):
        """One page of the table, most used first, and how many packages each result has under the same search."""
        ask = (lang, q, result, gained, page, proved)
        with self.lock:
            kept = self.kept.get(ask)
            if kept and time.time() - kept[0] < 5:
                return kept[1]
        where, args = "lang=?", [lang]
        if q:
            where += " AND key LIKE ? ESCAPE '!'"
            args.append("%" + "".join("!" + c if c in "!%_" else c for c in sources.key(lang, q)) + "%")
        counts = dict.fromkeys(RESULTS, 0) | dict(self._rows(f"SELECT result, COUNT(*) FROM packages WHERE {where} GROUP BY result", args))
        fresh = self._rows(f"SELECT COUNT(*) FROM packages WHERE {where} AND gained != ''", args)[0][0]
        pairs = self.proved.releases(lang)
        among = f" AND (key, version) IN (VALUES {','.join(['(?,?)'] * len(pairs))})" if pairs else " AND 0", [x for p in pairs for x in p]
        sure = self._rows(f"SELECT COUNT(*) FROM packages WHERE {where}{among[0]}", (*args, *among[1]))[0][0]
        if proved:
            where, args = where + among[0], args + among[1]
        if result in RESULTS:
            where += " AND result=?"
            args.append(result)
        if gained:
            where += " AND gained != ''"
        total = self._rows(f"SELECT COUNT(*) FROM packages WHERE {where}", args)[0][0]
        pages = max(1, -(-total // PER_PAGE))
        page = min(max(1, page), pages)
        keys = self._rows(f"SELECT key FROM packages WHERE {where} ORDER BY key=? DESC, {'at DESC' if gained else 'downloads DESC NULLS LAST'}, key LIMIT ? OFFSET ?",
                          (*args, sources.key(lang, q), PER_PAGE, (page - 1) * PER_PAGE))
        found = {k: r for k, *r in self._rows(f"SELECT key, name, version, result, gained, downloads, at, data FROM packages WHERE lang=? AND key IN ({','.join('?' * len(keys))})", (lang, *(k for k, in keys)))}
        rows = [found[k] for k, in keys if k in found]          # in two steps, so that sorting never has to read the saved answers
        out = {"language": lang, "total": total, "page": page, "pages": pages, "counts": counts, "gained": fresh, "proved": sure, "rows": []}
        for name, version, res, new, downloads, at, data in rows:
            out["rows"].append({"name": name, "version": version, "result": res, "gained": [g for g in new.split(",") if g], "downloads": downloads, "at": at, "proved": bool(self.proved.get(lang, name, version)),
                                "reach": [k for k in KINDS if k in json.loads(data)["reach"]]})
        with self.lock:
            if len(self.kept) > 200:
                self.kept.clear()
            self.kept[ask] = (time.time(), out)
        return out
