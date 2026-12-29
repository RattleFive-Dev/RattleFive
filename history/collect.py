"""Collects the dated record: when every release came out, which public repository a package names, who had pull requests merged there, and our own checks.

    python -m history.collect run     --db FILE --site https://rattlefive.com     everything below, within its limits
    python -m history.collect dates   --db FILE ...                                releases from crates.io, PyPI and npm
    python -m history.collect merges  --db FILE ...                                merged pull requests from GitHub. Needs GITHUB_TOKEN; any token that can read public data
    python -m history.collect checks  --db FILE                                    our own results, from this repository's files
    python -m history.collect status  --db FILE                                    what is read and what is missing. Changes nothing
    python -m history.collect leave-out --db FILE --account ID / --repo ID         take one out

It asks for public facts about releases and merged pull requests. It downloads no code and runs none. Every step can be stopped and started again.
Accounts are kept by GitHub's own number, never matched by name, address or anything else. Bots, forks and private repositories are left out.
"""
import argparse
import collections
import concurrent.futures
import datetime
import hashlib
import itertools
import json
import os
import pathlib
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import db as record

HERE = pathlib.Path(__file__).resolve().parent.parent
AGENT = "rattle5-history/1.0"
MOST_BYTES = 60_000_000
AGAIN = 6 * 86400                    # a package's releases are read again after this long
AT_ONCE = 12
BOTS = {"dependabot-preview", "renovate-bot", "greenkeeperio-bot", "bors", "bors-servo", "rust-timer", "rustbot", "pyup-bot", "snyk-bot", "imgbot", "allcontributors", "semantic-release-bot", "github-actions", "web-flow", "mergify",
        "pre-commit-ci", "rust-highfive", "bors-diem", "homu", "k8s-ci-robot", "googlebot", "copybara-service", "npm-cli-bot", "nodejs-github-bot", "angular-robot", "babel-bot", "typescript-bot", "vercel-release-bot", "rust-lang-owner"}
REPO = re.compile(r"(?:git\+)?(?:https?|git|ssh)://(?:[\w.-]+@)?(?:www\.)?github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?/?(?:[#?/].*)?$|git@github\.com:([\w.-]+)/([\w.-]+?)(?:\.git)?$|^github:([\w.-]+)/([\w.-]+)$|^([\w-]+)/([\w.-]+)$", re.I)


def address(url):
    """owner/name from the address that a package gives, or None if it isn't on GitHub."""
    m = REPO.match(url.strip()) if isinstance(url, str) and len(url) < 400 else None
    pair = [x for x in m.groups() if x] if m else []
    return "/".join(pair) if len(pair) == 2 and pair[0].lower() not in ("sponsors", "orgs", "topics", "apps", "marketplace", "features") and not set(pair[1]) <= {"."} else None


def stamp(text):
    try:
        return int(datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except (ValueError, AttributeError):
        return None


def fetch(url, body=None, headers=None, tries=5, sleep=time.sleep):
    """JSON or text lines from a public address. Waits and tries again when a server is busy. Returns None for 404 and 410."""
    for i in range(tries):
        try:
            req = urllib.request.Request(url, body, {"User-Agent": AGENT, "Accept": "application/json", **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read(MOST_BYTES + 1)
                if len(data) > MOST_BYTES:
                    raise ValueError("the answer is too large")
                return data
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 451):
                return None
            if e.code not in (403, 408, 429, 500, 502, 503, 504) or i == tries - 1:
                raise
            wait = e.headers.get("Retry-After") or ""
            sleep(min(120, int(wait)) if wait.isdecimal() else 2 ** i + random.random())
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == tries - 1:
                raise
            sleep(2 ** i + random.random())


# ---- when releases came out ----
def spans(releases):
    """[(at, {need, ...}), ...] in order of time, as spans: (need, since, until). The needs at a moment are those of the newest release then."""
    out, open_ = [], {}
    for at, needs in releases:
        for n in [n for n in open_ if n not in needs]:
            if open_[n] != at:
                out.append((n, open_[n], at))
            del open_[n]
        for n in needs:
            open_.setdefault(n, at)
    return out + [(n, since, None) for n, since in open_.items()]


def crates(name):
    low = name.lower()
    folder = str(len(low)) if len(low) < 3 else f"3/{low[0]}" if len(low) == 3 else f"{low[:2]}/{low[2:4]}"
    data = fetch(f"https://index.crates.io/{folder}/{low}")
    if data is None:
        return None
    rows = [json.loads(x) for x in data.decode().splitlines() if x.strip()]
    releases = [(r["vers"], stamp(r.get("pubtime")), bool(r["yanked"])) for r in rows]
    needs = {r["vers"]: {(d.get("package") or d["name"], d.get("kind") or "normal", int(bool(d.get("optional"))), d.get("target") or "", d["req"]) for d in r["deps"]} for r in rows}
    return releases, needs, None


def pypi(name):
    data = fetch(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
    if data is None:
        return None
    d = json.loads(data)
    releases = [(v, min((t for t in (stamp(f.get("upload_time_iso_8601")) for f in files) if t), default=None), bool(files) and all(f.get("yanked") for f in files)) for v, files in d["releases"].items()]
    urls = {k.strip().lower(): address(u) for k, u in {**(d["info"].get("project_urls") or {}), "home": d["info"].get("home_page")}.items()}
    named = [u for k, u in urls.items() if u and re.search(r"source|repo|code|github", k)]
    every = {u.lower(): u for u in (named or [u for u in urls.values() if u])}
    return releases, None, (list(every.values())[0], "declared") if len(every) == 1 else (None, "unclear") if every else None


def npm(name):
    data = fetch("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"))
    if data is None:
        return None
    d = json.loads(data)
    versions, times = d.get("versions") or {}, d.get("time") or {}
    releases = [(v, stamp(t), v not in versions) for v, t in times.items() if v not in ("created", "modified", "unpublished") and isinstance(t, str)]
    kinds = (("dependencies", "normal", 0), ("optionalDependencies", "normal", 1), ("peerDependencies", "peer", 0))
    needs = {v: {(n, kind, opt, "", str(r)[:100]) for key, kind, opt in kinds if isinstance(m.get(key), dict) for n, r in m[key].items()} for v, m in versions.items()}
    where = d.get("repository")
    found = address(where.get("url") if isinstance(where, dict) else where)
    return releases, needs, (found, "declared") if found else None


READ = {"rust": crates, "python": pypi, "javascript": npm}


def dates(db, wanted, most, log=print, now=None, until=None):
    """Read the releases of up to `most` packages of each language: new ones first, then the ones read longest ago."""
    now = now or int(time.time())
    for lang in record.LANGS:
        rows = [w if isinstance(w, list) else [w, None] for w in wanted.get(lang, ())]
        db.execute("BEGIN")
        for name, repo in rows:
            db.execute("INSERT OR IGNORE INTO package (lang, name) VALUES (?,?)", (lang, name))
        db.execute("COMMIT")
        ids = {n: (i, at) for i, n, at in db.execute("SELECT id, name, read_at FROM package WHERE lang=?", (lang,))}
        due = sorted((x for x in enumerate(rows) if (ids[x[1][0]][1] or 0) < now - AGAIN), key=lambda x: (ids[x[1][0]][1] or 0, x[0]))[:most]
        failed = 0
        with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            for some in (due[i:i + 200] for i in range(0, len(due), 200)):
                if until and time.time() > until:
                    log(f"{lang}: out of time, the rest is for the next run")
                    break
                jobs = {pool.submit(READ[lang], name): (name, repo) for _, (name, repo) in some}
                db.execute("BEGIN")
                for job in concurrent.futures.as_completed(jobs):
                    (name, repo), i = jobs[job], ids[jobs[job][0]][0]
                    try:
                        got = job.result()
                    except Exception as e:
                        failed += 1
                        log(f"{lang}: {name}: {type(e).__name__}")
                        continue
                    if got is None:
                        db.execute("UPDATE package SET read_at=?, state='gone' WHERE id=?", (now, i))
                        continue
                    releases, needs, source = got
                    dated = sorted((at, v, gone) for v, at, gone in releases if at and at <= now)
                    db.executemany("INSERT OR REPLACE INTO release VALUES (?,?,?,?)", [(i, v, at, int(gone)) for at, v, gone in dated])
                    if needs is not None:
                        db.execute("DELETE FROM need WHERE package=?", (i,))
                        db.executemany("INSERT OR IGNORE INTO need VALUES (?,?,?,?,?,?,?,?)", [(i, *n, a, b) for n, a, b in spans([(at, needs.get(v, set())) for at, v, _ in dated])])
                    db.execute("UPDATE package SET read_at=?, state=? WHERE id=?", (now, "complete" if len(dated) == len(releases) else "partial", i))
                    source = (repo, "declared") if repo else source
                    if source:
                        db.execute("INSERT INTO source VALUES (?,?,NULL,?,?,?) ON CONFLICT (package) DO UPDATE SET repo=CASE WHEN lower(address)=lower(excluded.address) THEN repo END, state=CASE WHEN lower(address)=lower(excluded.address) THEN state ELSE excluded.state END, address=excluded.address, seen_at=excluded.seen_at",
                                   (i, source[0] or "", source[1], "waiting" if source[0] else "unclear", now))
                db.execute("COMMIT")
        log(f"{lang}: read {len(due) - failed} packages, {failed} didn't answer")


# ---- merged pull requests ----
FIELDS = """nameWithOwner databaseId isFork isPrivate createdAt primaryLanguage { name }
  pullRequests(states: MERGED, first: 100, orderBy: {field: UPDATED_AT, direction: DESC}%s) { pageInfo { hasNextPage endCursor } nodes { number mergedAt updatedAt author { __typename login ... on User { databaseId } } } }"""


class GitHub:
    def __init__(self, token, keep=60, log=print):
        self.token, self.keep, self.log, self.left = token, keep, log, None

    def ask(self, asks):
        """`asks` is [(address, cursor or None)]. Returns a list with each repository, or None where there's no public one."""
        if self.left is not None and self.left <= self.keep:
            raise Paused()
        parts = []
        for i, (where, cursor) in enumerate(asks):
            owner, name = where.split("/")
            parts.append(f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {FIELDS % (', after: ' + json.dumps(cursor) if cursor else '')} }}")
        try:
            data = fetch("https://api.github.com/graphql", json.dumps({"query": "query { rateLimit { remaining } " + " ".join(parts) + " }"}).encode(), {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}, tries=3)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            if len(asks) == 1:
                raise
            self.log(f"github: {type(e).__name__}, asking for fewer at a time")
            half = len(asks) // 2
            return self.ask(asks[:half]) + self.ask(asks[half:])
        d = json.loads(data)
        if not d.get("data"):
            if any(e.get("type") == "RATE_LIMITED" for e in d.get("errors", ())):
                raise Paused()
            raise RuntimeError("GitHub refused the question: " + str(d.get("errors"))[:200])
        self.left = d["data"]["rateLimit"]["remaining"]
        failed = {e["path"][0] for e in d.get("errors", ()) if e.get("path") and e.get("type") != "NOT_FOUND"}
        return [False if f"r{i}" in failed else d["data"].get(f"r{i}") for i in range(len(asks))]


class Paused(Exception):
    """The hour's allowance is used up. What's read so far is kept, and the next run goes on from there."""


def is_bot(author):
    login = (author.get("login") or "").lower()
    return author.get("__typename") != "User" or login in BOTS or re.search(r"(?:^|[-_])(?:bot|robot)$|\[bot\]$", login) is not None


def take(db, r, now, cursor=None, known=None):
    """Put one page of a repository's merged pull requests away. Returns True if there's more to read."""
    i, prs = str(r["databaseId"]), r["pullRequests"]
    db.execute("INSERT INTO repo (id, name, created, language, state, checked_at) VALUES (?,?,?,?,'reading',?) ON CONFLICT (id) DO UPDATE SET name=excluded.name, created=excluded.created, language=excluded.language, checked_at=excluded.checked_at",
               (i, r["nameWithOwner"], stamp(r["createdAt"]), (r["primaryLanguage"] or {}).get("name"), now))
    bots = 0
    for n in prs["nodes"]:
        a, at = n["author"], stamp(n["mergedAt"])
        if not a or not at:
            continue
        if is_bot(a):
            bots += 1
            continue
        who = str(a["databaseId"])
        db.execute("INSERT INTO person VALUES (?,?,?) ON CONFLICT (id) DO UPDATE SET login=excluded.login, seen_at=excluded.seen_at", (who, a["login"], now))
        db.execute("INSERT OR REPLACE INTO merge VALUES (?,?,?,?)", (i, n["number"], who, at))
    more, last = prs["pageInfo"]["hasNextPage"], min((stamp(n["updatedAt"]) for n in prs["nodes"]), default=None)
    if known is None:                       # reading backwards from the newest: everything merged after the last one on this page is in
        db.execute("UPDATE repo SET covered_from=?, cursor=?, state=?, seen_to=COALESCE(seen_to, ?), skipped=skipped+? WHERE id=?", (last + 1 if more else stamp(r["createdAt"]), prs["pageInfo"]["endCursor"] if more else None, "reading" if more else "complete", now, bots, i))
        return more
    if not more or last < known:            # reading what's new: it has met what was there before
        db.execute("UPDATE repo SET seen_to=? WHERE id=?", (now, i))
        return False
    return True


def drop(db, where, why, state="unavailable"):
    for (i,) in db.execute("SELECT DISTINCT repo FROM source WHERE lower(address)=lower(?) AND repo IS NOT NULL", (where,)).fetchall():
        db.execute("DELETE FROM merge WHERE repo=?", (i,))
        db.execute("UPDATE repo SET state=?, reason=?, covered_from=NULL, seen_to=NULL, cursor=NULL WHERE id=?", (state, why, i))
    db.execute("UPDATE source SET state='gone', repo=NULL WHERE lower(address)=lower(?)", (where,))


def merges(db, github, wanted, most, pages, log=print, now=None, until=None):
    """Read the merged pull requests of the `most` repositories with the most used packages, at most `pages` pages of 100 for each in one run."""
    now = now or int(time.time())
    place = {(lang, w[0] if isinstance(w, list) else w): i for lang in record.LANGS for i, w in enumerate(wanted.get(lang, ()))}
    order, seen = [], set()
    for lang, name, where in sorted(db.execute("SELECT p.lang, p.name, s.address FROM source s JOIN package p ON p.id=s.package WHERE s.state IN ('waiting', 'ok') AND p.state!='gone'").fetchall(), key=lambda r: place.get((r[0], r[1]), 1 << 30)):
        if where.lower() not in seen:
            seen.add(where.lower())
            order.append(where)
    order, asked = order[:most], 0
    kept = {a.lower(): r for a, *r in db.execute("SELECT s.address, r.id, r.seen_to, r.cursor, r.state FROM source s JOIN repo r ON r.id=s.repo")}
    line = []                                # (address, cursor, what we had already, pages asked)
    for where in order:
        have = kept.get(where.lower())
        line.append((where, None, have[1] if have and have[1] else None, 0))
        if have and have[3] == "reading" and have[2]:
            line.append((where, have[2], None, 0))
    try:
        while line and not (until and time.time() > until):
            some, line = line[:8], line[8:]
            got = github.ask([(w, c) for w, c, _, _ in some])
            asked += len(some)
            db.execute("BEGIN")
            for (where, cursor, known, n), r in zip(some, got):
                if r is False:
                    log(f"github: no answer about {where}; it's asked again in the next run")
                elif r is None:
                    drop(db, where, "there is no public repository at that address")
                elif r["isFork"] or r["isPrivate"]:
                    drop(db, where, "a fork" if r["isFork"] else "not public", "left out")
                else:
                    more = take(db, r, now, cursor, known)
                    db.execute("UPDATE source SET repo=?, state='ok' WHERE lower(address)=lower(?)", (str(r["databaseId"]), where))
                    if more and n + 1 < pages:
                        line.append((where, r["pullRequests"]["pageInfo"]["endCursor"], known, n + 1))
            db.execute("COMMIT")
    except Paused:
        log("github: the hour's allowance is used up; the next run goes on from here")
    log(f"github: {asked} pages about {len(order)} repositories, {github.left} requests left this hour")


# ---- our own checks ----
ANSWER = {"verified": "verified", "partial": "passed, not counted", "no functions": "passed, not counted", "bundled program": "passed, not counted", "turned down": "turned down", "needs more": "no fair answer"}


def checks(db, root=HERE, log=print):
    """Our results, from the files in this repository. A check is dated by the day in its file's name, never by the release it is about."""
    n, times = 0, collections.Counter()
    db.execute("BEGIN")
    db.execute("DELETE FROM proof")
    for kind, lang, files in (("rattle", "rust", [*root.glob("evidence/rattle-*.jsonl"), *root.glob("evidence/nightly/*.jsonl")]), ("linked", "rust", root.glob("evidence/linked-*.jsonl")), ("repaired", "rust", root.glob("evidence/repaired-*.jsonl")),
                              ("quixote", "python", root.glob("quixote/results/*.jsonl")), ("hail", "javascript", root.glob("hail/results/*.jsonl"))):
        for file in sorted(files):
            day, path = re.search(r"\d{4}-\d\d-\d\d", file.name), file.relative_to(root).as_posix()
            if not day:
                continue
            at = stamp(day[0] + "T00:00:00Z")
            for line, text in enumerate(file.read_text("utf-8").splitlines(), 1):
                if not text.strip():
                    continue
                r = json.loads(text)
                name = r.get("crate") or r.get("name")
                answer = ("proved" if r["proved"] else "not proved") if "proved" in r else ANSWER.get(r.get("group"), "no answer")
                db.execute("INSERT OR IGNORE INTO package (lang, name) VALUES (?,?)", (lang, name))
                (i,), = db.execute("SELECT id FROM package WHERE lang=? AND name=?", (lang, name))
                times[path, name, r["version"]] += 1                  # the line can move when a day's file grows, and the receipt's number has to stay
                key = hashlib.sha256(f"{path}\n{name}\n{r['version']}\n{times[path, name, r['version']]}".encode()).hexdigest()[:16]
                keep = {k: v for k, v in r.items() if k in ("group", "error", "features", "left_out", "seconds", "modules", "files", "lines", "functions", "uses", "stops", "prover", "checker", "linked", "needs", "patch_sha256", "repaired_sha256", "edits")}
                db.execute("INSERT OR REPLACE INTO proof VALUES (?,?,?,?,?,?,?,?,?)", (key, i, r["version"], kind, answer, at, f"{path}#L{line}", r.get("sha256"), json.dumps(keep, separators=(",", ":"))))
                n += 1
    db.execute("COMMIT")
    log(f"checks: {n} results")


def status(db):
    count = lambda sql: dict(db.execute(sql).fetchall())
    return {"packages": {lang: count(f"SELECT state, COUNT(*) FROM package WHERE lang='{lang}' GROUP BY state") for lang in record.LANGS}, "releases": db.execute("SELECT COUNT(*) FROM release").fetchone()[0],
            "sources": count("SELECT state, COUNT(*) FROM source GROUP BY state"), "repositories": count("SELECT state, COUNT(*) FROM repo GROUP BY state"), "merged_pull_requests": db.execute("SELECT COUNT(*) FROM merge").fetchone()[0],
            "accounts": db.execute("SELECT COUNT(*) FROM person").fetchone()[0], "checks": db.execute("SELECT COUNT(*) FROM proof").fetchone()[0]}


def main(args=None):
    ap = argparse.ArgumentParser(description="Collect the dated record behind the time slider and the People view")
    ap.add_argument("what", choices=("run", "dates", "merges", "checks", "status", "leave-out"))
    ap.add_argument("--db", required=True)
    ap.add_argument("--site", help="where the list of packages comes from")
    ap.add_argument("--wanted", help="the same list, from a file")
    ap.add_argument("--packages", type=int, default=6000, help="packages of each language to read in one run")
    ap.add_argument("--repos", type=int, default=600, help="repositories to follow")
    ap.add_argument("--pages", type=int, default=10, help="pages of 100 pull requests to read for each repository in one run")
    ap.add_argument("--minutes", type=float, default=40, help="start nothing new after this long")
    ap.add_argument("--account", action="append", default=[])
    ap.add_argument("--repo", action="append", default=[])
    ap.add_argument("--dry-run", action="store_true", help="say what would be read, and read nothing")
    a = ap.parse_args(args)
    db, now, end = record.create(a.db), int(time.time()), time.time() + a.minutes * 60
    if a.what == "status":
        return print(json.dumps(status(db), indent=1))
    if a.what == "leave-out":
        record.leave_out(db, a.account, a.repo)
        return print("done")
    wanted = {}
    if a.what != "checks":
        wanted = json.loads(pathlib.Path(a.wanted).read_text("utf-8") if a.wanted else fetch(a.site.rstrip("/") + "/api/history/wanted")) if a.wanted or a.site else ap.error("give --site or --wanted")
    if a.dry_run:
        return print(json.dumps({"packages_in_the_list": {k: len(v) for k, v in wanted.items()}, "at_most_this_run": {"packages": a.packages, "repositories": a.repos, "pages": a.pages}, "now": status(db)}, indent=1))
    if a.what in ("run", "dates"):
        dates(db, wanted, a.packages, now=now, until=time.time() + a.minutes * 60 * (0.6 if a.what == "run" else 1))
    if a.what in ("run", "merges"):
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            merges(db, GitHub(token), wanted, a.repos, a.pages, now=now, until=end)
        else:
            print("github: no GITHUB_TOKEN, so merged pull requests are left as they were")
    if a.what in ("run", "checks"):
        checks(db)
    left = os.environ.get("PEOPLE_LEFT_OUT", "").split()                      # numbers of accounts that asked, kept as a secret of the job
    record.leave_out(db, left)
    db.execute("INSERT OR REPLACE INTO meta VALUES ('until', ?)", (json.dumps(now),))
    db.execute("PRAGMA optimize")
    print(json.dumps(status(db)))


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    main()
