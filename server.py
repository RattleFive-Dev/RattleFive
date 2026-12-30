"""Live scan server: finds public Rust repositories, scans them read-only, and
streams every step to the terminal page. It also reads Python and JavaScript
packages (reach/) and answers AI agents (agents.py).

    python server.py            # http://127.0.0.1:8787
    python server.py --port 9000 --pace 0.12

Nothing from a scanned repository is written to disk or executed.
"""
import argparse
import collections
import gzip
import hashlib
import hmac
import json
import os
import pathlib
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agents import Agents
from history.db import Past
from history.site import Answers, Taker, features
from rattle_stage.precheck import Prechecker
from reach import sources as packages
from reach.store import Store
from reach.worker import Reacher
from scanner.atlas import Atlas
from scanner import asked, scan, sources, verdict
from scanner.book import SIZES, Book
from history import counts
from research import jobs
from scanner.holders import STAY, Holders, No
from scanner.projects import Projects
from scanner.nightly import Nightly
from scanner.registry import PROOF_STATUSES, Registry
from scanner.skin import Skin
from scanner.rules import redact

HERE = pathlib.Path(__file__).parent
AGENT = "RATTLE 5"
LICENSES = ["mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause", "isc", "zlib", "unlicense", "0bsd"]
QUERY = "language:Rust license:{lic} size:<1500 stars:>=3 archived:false fork:false"
MAX_FILE_EVENTS = 28
# Our own build of Rattle's compiler, from Anthropic's source. The SHA-256 is the one other people's builds report.
COMPILER = {"commit": "3237c1496bb7566637d2bacf51c67d8c984d4e56", "built": "2026-12-22",
            "sha256": "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"}
GITHUB_KEEP = 30      # GitHub requests an hour held back for what visitors paste
GITHUB_EVERY = 8      # one target in eight comes from GitHub search, the rest from crates.io


def human(n):
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}"
    return str(n)
STATIC = {"/style.css": "text/css; charset=utf-8", "/app.js": "text/javascript; charset=utf-8",
          "/snakes.js": "text/javascript; charset=utf-8", "/book.js": "text/javascript; charset=utf-8",
          "/lock.js": "text/javascript; charset=utf-8", "/walks.js": "text/javascript; charset=utf-8", "/research.js": "text/javascript; charset=utf-8", "/watch.js": "text/javascript; charset=utf-8", "/holders.js": "text/javascript; charset=utf-8", "/packages.js": "text/javascript; charset=utf-8", "/map.js": "text/javascript; charset=utf-8", "/time.js": "text/javascript; charset=utf-8", "/world.js": "text/javascript; charset=utf-8", "/evidence.js": "text/javascript; charset=utf-8", "/example.lock": "text/plain; charset=utf-8", "/banner.webp": "image/webp",
          "/home.js": "text/javascript; charset=utf-8", "/cascadia.woff2": "font/woff2",
          **{f"/{n}.webp": "image/webp" for n in ("snake-head-0", "snake-head-1", "snake-body", "snake-tail", "snake-rattle", "city")},
          "/icon.svg": "image/svg+xml", "/card.jpg": "image/jpeg", "/robots.txt": "text/plain; charset=utf-8"}


class World:
    """web/world.js as it is, compressed, and the tag that names this copy. Read once, and again if the file changes."""

    def __init__(self):
        self.seen, self.kept = None, None

    def get(self):
        file = HERE / "web" / "world.js"
        seen = file.stat().st_mtime_ns
        if seen != self.seen:
            data = file.read_bytes()
            self.kept, self.seen = (data, gzip.compress(data, 9), 'W/"' + hashlib.sha256(data).hexdigest()[:20] + '"'), seen
        return self.kept


WORLD = World()


class Hub:
    """Fans events out to every connected terminal and keeps recent history."""

    def __init__(self):
        self.clients = set()
        self.history = collections.deque(maxlen=500)
        self.latest = {}              # the newest state, target and file: a long run of log lines pushes them out of the history
        self.lock = threading.Lock()
        self.seq = 0

    def emit(self, kind, payload, keep=True):
        with self.lock:
            self.seq += 1
            ev = {"id": self.seq, "t": time.time(), "kind": kind, **payload}
            if keep:
                self.history.append(ev)
                if kind in ("stats", "repo", "file"):
                    self.latest[kind] = ev
            for q in list(self.clients):
                try:
                    q.put_nowait(ev)
                except queue.Full:
                    pass
        return ev

    def subscribe(self):
        q = queue.Queue(maxsize=2000)
        with self.lock:
            backlog = list(self.history)
            backlog = sorted((e for e in self.latest.values() if e["id"] < backlog[0]["id"]), key=lambda e: e["id"]) + backlog if backlog else backlog
            self.clients.add(q)
        return q, backlog

    def unsubscribe(self, q):
        with self.lock:
            self.clients.discard(q)


class Worker(threading.Thread):
    def __init__(self, hub, registry, pace, public=False, book=None):
        super().__init__(daemon=True)
        self.hub, self.reg, self.pace, self.public, self.book = hub, registry, pace, public, book or Book(registry)
        self.gh = sources.GitHub(use_cli=not public)
        self.asked = asked.Asked(limited=public)
        self.cursor = [0, 1]          # license index, page
        self.pending = collections.deque()
        self.crates = sources.CratesIO()
        self.crate_pending = collections.deque()
        self.turn = 0
        self.resumed = False
        self.github_paused_until = 0.0
        self.state = "starting"

    # ---- output helpers ----
    def log(self, text, tone="", tag="rattle5"):
        self.hub.emit("log", {"text": text, "tone": tone, "tag": tag})

    def stats(self):
        self.hub.emit("stats", {"counts": self.reg.counts(), "precheck": self.reg.precheck_counts(), "state": self.state,
                                "api_remaining": self.gh.remaining, "api_limit": self.gh.limit})

    def wait(self, seconds):
        time.sleep(seconds * self.pace / 0.12 if self.pace else 0)

    # ---- discovery ----
    @staticmethod
    def crate_key(c):
        if not c["repo"]:
            return f"crates.io › {c['crate']}"
        repo_name = c["repo"].split("/")[1]
        return c["repo"] if c["crate"].lower() == repo_name.lower() else f"{c['repo']} › {c['crate']}"

    def next_repo(self):
        ask = self.asked.next()
        if ask:
            return {"ask": ask}
        self.turn += 1
        if self.turn % GITHUB_EVERY == 0 and time.time() >= self.github_paused_until and self.gh.spare(GITHUB_KEEP):
            return self.next_github()
        try:
            return self.next_crate()
        except sources.RateLimited:
            raise
        except Exception as e:
            if time.time() < self.github_paused_until:
                raise
            self.log(f"crates.io unavailable ({type(e).__name__}); using GitHub search", "medium", "crates")
            return self.next_github()

    def resume_crates(self):
        """After a restart, go back to the page of the crates.io list that the scan had reached."""
        saved = self.reg.get_meta("crates_cursor")
        if saved:
            self.crates.next_page, self.crates.page_no = saved
            self.log(f"resume  crates.io list from page {self.crates.page_no + 1}", "dim", "crates")
        else:
            reached = self.reg.last_downloads()
            if reached and self.reg.counts()["scanned"] > 1000:
                self.log(f"resume  skipping ahead to crates with about {human(reached)} downloads", "dim", "crates")
                part_way = self.reg.get_meta("crates_skip")
                if part_way:
                    self.crates.next_page, self.crates.page_no = part_way
                while True:
                    here = [self.crates.next_page, self.crates.page_no]
                    self.reg.set_meta("crates_skip", here)  # a restart carries on skipping from here
                    items, _ = self.crates.page()
                    if self.crates.page_no == 0 or (items and items[-1]["downloads"] <= reached * 1.02):
                        self.crates.next_page, self.crates.page_no = here
                        break
                    if self.crates.page_no % 25 == 0 and items:
                        self.log(f"resume  page {self.crates.page_no}, {human(items[-1]['downloads'])} downloads", "dim", "crates")
        self.resumed = True

    def next_crate(self):
        """Most-downloaded crates first; only those with no required dependencies are scanned."""
        while True:
            while not self.crate_pending:
                if not self.resumed:
                    self.resume_crates()
                here = [self.crates.next_page, self.crates.page_no]
                items, n = self.crates.page()
                self.reg.set_meta("crates_cursor", here)  # a restart reads this page again
                fresh = [c for c in items if not self.reg.seen(self.crate_key(c))]
                self.log(f"crates  page {self.crates.page_no} by downloads: {n} crates, {len(items)} built from GitHub, "
                         f"{len(fresh)} not yet in the registry", "dim", "crates")
                self.crate_pending.extend(fresh)
            ask = self.asked.next()                 # a long run of skipped crates shouldn't keep a visitor waiting
            if ask:
                return {"ask": ask}
            c = self.crate_pending.popleft()
            deps = self.crates.required_deps(c["crate"], c["version"])
            if deps:
                more = "…" if len(deps) > 4 else ""
                self.log(f"skip    {c['crate']} {c['version']} needs {len(deps)} crate{'s' if len(deps) != 1 else ''} "
                         f"({', '.join(deps[:4])}{more})",
                         "dim", "crates")
                continue
            self.log(f"select  {c['crate']} {c['version']} has no required dependencies", "", "crates")
            return {**c, "source": "crates"}

    def next_github(self):
        while not self.pending:
            lic = LICENSES[self.cursor[0] % len(LICENSES)]
            q = QUERY.format(lic=lic)
            self.log(f"search  {q}  page {self.cursor[1]}", "dim", "github")
            items = self.gh.search_repos(q, self.cursor[1])
            self.cursor[0] += 1
            if self.cursor[0] % len(LICENSES) == 0:
                self.cursor[1] = self.cursor[1] % 30 + 1
            fresh = [i for i in items if not self.reg.seen(i["full_name"])]
            self.log(f"{len(items)} results, {len(fresh)} not yet in the registry", "dim", "github")
            self.pending.extend(fresh)
            time.sleep(2.5)  # search allows 30 requests a minute
        return self.pending.popleft()

    # ---- what visitors paste ----
    def look_up(self, kind, name):
        """The item to scan for a pasted name. Raises Refused with words for the visitor."""
        if kind == "repo":
            owner, repo = name.split("/")
            c = self.crates.one(repo) if asked.CRATE.fullmatch(repo) else None
            if c and c["version"] and (c["repo"] or "").lower() == name.lower():
                return {**c, "source": "crates"}    # published under its own name: that release is what Rattle can check
            if time.time() < self.github_paused_until:
                raise sources.RateLimited(self.github_paused_until)
            try:
                r = self.gh.repo(name)
            except urllib.error.HTTPError as e:
                if e.code in (403, 404, 451):
                    raise asked.Refused("GitHub has no public repository there.") from None
                raise
            if r.get("private"):
                raise asked.Refused("GitHub has no public repository there.")
            if r.get("language") != "Rust":
                what = f"mostly {r['language']}" if r.get("language") else "without code it recognises"
                raise asked.Refused(f"GitHub lists this repository as {what}. Rattle 5 only reads Rust.")
            return r
        c = self.crates.one(name)
        if not c:
            raise asked.Refused("crates.io has no crate with that name.")
        if not c["version"]:
            raise asked.Refused("Every release of that crate has been withdrawn.")
        return {**c, "source": "crates"}

    def answer(self, ask):
        """Scan what a visitor asked for, the same way as everything else."""
        key = ask["key"]
        try:
            item = self.look_up(ask["kind"], ask["name"])
            full = self.crate_key(item) if item.get("source") == "crates" else item["full_name"]
            if not self.reg.seen(full):
                self.log(f"asked   {full}: a visitor asked for this one", "", "asked")
                self.process(item)
            self.asked.done(key, [full])
        except asked.Refused as e:
            self.asked.fail(key, str(e))
        except sources.RateLimited as e:
            self.github_paused_until = max(self.github_paused_until, e.reset_at + 2)
            when = time.strftime("%H:%M UTC", time.gmtime(e.reset_at))
            self.asked.later(key, e.reset_at + 2, f"GitHub's hourly limit is used up. This one goes ahead at {when}.")
        except ValueError as e:
            self.asked.fail(key, "It's too large to read here." if " over " in str(e) else "Its files couldn't be read.")
        except Exception as e:
            self.asked.fail(key, "The check failed on our side. Try again later.")
            self.log(f"error   a visitor's check: {type(e).__name__}", "high", "error")

    # ---- one repository ----
    def process(self, item):
        if item.get("source") == "crates":
            return self.process_crate(item)
        full = item["full_name"]
        lic = (item.get("license") or {}).get("spdx_id") or "NOASSERTION"
        stars = item.get("stargazers_count", 0)
        self.hub.emit("repo", {"full_name": full, "url": item["html_url"], "license": lic, "stars": stars,
                               "size_kb": item.get("size", 0), "description": (item.get("description") or "")[:160]})
        self.log(f"target  {full}   ★{stars}   {lic}   {item.get('size', 0)} KB", "bold")
        sha = self.gh.head_sha(full, item.get("default_branch") or "main")
        self.log(f"pinned  commit {sha[:12]} on {item.get('default_branch')}", "dim", "github")
        data = self.gh.archive(full, sha)
        self.log(f"fetched {len(data) / 1024:.0f} KB archive into memory. nothing written to disk, nothing executed", "dim", "github")
        self.wait(0.3)
        return self.scan_and_decide(item, data, lic, sha)

    def process_crate(self, c):
        key = self.crate_key(c)
        html = f"https://github.com/{c['repo']}" if c["repo"] else f"https://crates.io/crates/{c['crate']}"
        self.hub.emit("repo", {"full_name": key, "url": html, "downloads": c["downloads"],
                               "crate": f"{c['crate']} {c['version']}", "description": c["description"][:160]})
        self.log(f"target  {key}   {human(c['downloads'])} downloads   crate {c['crate']} {c['version']}", "bold")
        data = self.crates.download(c["crate"], c["version"])
        self.log(f"fetched {len(data) / 1024:.0f} KB published crate from crates.io into memory. "
                 "nothing written to disk, nothing executed", "dim", "crates")
        self.wait(0.3)
        item = {"full_name": key, "html_url": html, "stargazers_count": 0}
        extra = {"source": "crates", "crate": c["crate"], "version": c["version"], "downloads": c["downloads"]}
        return self.scan_and_decide(item, data, None, None, extra)

    def scan_and_decide(self, item, data, lic, sha, extra=None):
        files_emitted, skipped = [], [0]

        def on_file(kind, payload):
            interesting = payload["findings"] or payload["context"] == "build"
            if interesting or len(files_emitted) < MAX_FILE_EVENTS:
                files_emitted.append(payload["path"])
                self.hub.emit("file", payload)
                for f in payload["findings"]:
                    self.log(f"  {f['severity'].upper():8} {f['title']}  {payload['path']}:{f['line']}",
                             f["severity"], "scan")
                self.wait(0.12)
            else:
                skipped[0] += 1

        self.log("scan    static read of every file: build scripts, macros, cargo config, binaries, blobs, endpoints", "", "scan")
        try:
            result = scan.scan_archive(data, on_file)
        except scan.ArchiveTooLarge as e:
            return self.finish(item, sha or "", lic or "NOASSERTION", "unverifiable", None,
                               [f"archive too large to scan ({e})"], [], extra or {})
        if skipped[0]:
            self.log(f"  ...and {skipped[0]} more files, nothing to report", "dim", "scan")

        findings, m = result["findings"], result["metrics"]
        self.check_lookalikes(findings)
        shown = set(files_emitted)
        for f in findings:  # findings outside source files: manifests, cargo config, binaries
            if f["path"] not in shown:
                where = f"{f['path']}:{f['line']}" if f["line"] else f["path"]
                self.log(f"  {f['severity'].upper():8} {f['title']}  {where}", f["severity"], "scan")
        if result["lock_packages"]:
            self.log(f"osv     checking {len(result['lock_packages'])} locked dependency versions against advisories",
                     "dim", "osv")
            try:
                hits = sources.osv_lookup(result["lock_packages"])
            except Exception as e:  # OSV being down must not stop the scan
                hits = {}
                self.log(f"  osv lookup failed: {e}", "medium", "osv")
            vulnerable = 0
            for (name, ver), ids in hits.items():
                mal = [i for i in ids if i.startswith("MAL-")]
                if mal:
                    findings.append({"rule": "osv_malicious", "title": f"Dependency {name} {ver} is a known malicious package",
                                     "severity": "critical", "path": "Cargo.lock", "line": None,
                                     "evidence": ", ".join(mal), "context": "build"})
                    self.log(f"  CRITICAL {name} {ver} is listed as malicious ({', '.join(mal)})", "critical", "osv")
                else:
                    vulnerable += 1
            if vulnerable:
                findings.append({"rule": "osv_vuln", "title": f"{vulnerable} locked dependency version{'s have' if vulnerable != 1 else ' has'} published advisories",
                                 "severity": "low", "path": "Cargo.lock", "line": None, "evidence": "", "context": "code"})
                self.log(f"  note: {vulnerable} locked version{'s have' if vulnerable != 1 else ' has'} advisories "
                         "(a vulnerability, not malice)", "low", "osv")

        if sha is None:
            vcs = result.get("vcs") or {}
            sha = vcs.get("sha") or ""
            m["path"] = vcs.get("path") or ""
            where = f" ({m['path']}/)" if m["path"] else ""
            self.log(f"pinned  published from commit {sha[:12]}{where}" if sha else
                     "pinned  this release records no source commit", "dim", "crates")
        if lic is None:
            lic = m.get("license") or "NOASSERTION"
            self.log(f"license {lic}, from the crate's Cargo.toml", "dim", "scan")
        if extra:
            m.update(extra)
        self.log(f"metrics {m['rs_files']} .rs files, {m['src_lines']} lines of library source ({m['rs_lines']} with tests), {m['unsafe']} unsafe, "
                 f"{m['deps']} required deps ({m.get('optional_deps', 0)} optional), build script {'yes' if m['build_script'] else 'no'}, "
                 f"proc macro {'yes' if m['proc_macro'] else 'no'}, FFI blocks {m['extern_c']}", "dim", "scan")
        v = verdict.decide(findings, m, lic)
        return self.finish(item, sha, lic, v["status"], v["severity"], v["reasons"], findings, m)

    def check_lookalikes(self, findings):
        """A look-alike name is only a typosquat if the crate is obscure. Widely used
        crates (md-5, sha1, ...) are dropped; if crates.io can't be asked, the finding
        is downgraded so nothing is flagged on an unchecked guess."""
        keep = []
        for f in findings:
            if f["rule"] != "typosquat":
                keep.append(f)
                continue
            name = f["title"].split("'")[1]
            try:
                dl = sources.crates_io_downloads(name)
                time.sleep(1)  # crates.io asks for at most one request a second
            except Exception:
                f["severity"], f["title"] = "low", f["title"] + " (crates.io unreachable, unchecked)"
                keep.append(f)
                continue
            if dl is not None and dl >= 100_000:
                self.log(f"  checked  {name} is a real crate with {dl:,} downloads; not a typosquat", "dim", "scan")
                continue
            f["evidence"] = "not on crates.io" if dl is None else f"only {dl:,} downloads on crates.io"
            keep.append(f)
        findings[:] = keep

    def finish(self, item, sha, lic, status, severity, reasons, findings, metrics):
        row = {"full_name": item["full_name"], "url": item["html_url"], "sha": sha, "license": lic,
               "stars": item.get("stargazers_count", 0), "status": status, "severity": severity,
               "reasons": reasons, "findings": findings, "metrics": metrics}
        self.reg.save(row)
        words = {"flagged": ("FLAGGED critical: matches a known-malicious pattern. Stops here; never goes to Rattle"
                             if severity == "critical" else
                             "FLAGGED for review: risky build-time behaviour, not confirmed malicious. Never goes to Rattle"),
                 "unverifiable": "CLEAN, but cannot go through Rattle yet",
                 "ready": "CLEAN and in scope; queued for the Rattle stage"}
        tone = {"flagged": severity or "high", "unverifiable": "medium", "ready": "ok"}[status]
        self.log(f"verdict {words[status]}", tone, "verdict")
        for r in reasons:
            self.log(f"  - {r}", "dim", "verdict")
        if status == "ready":
            self.log("rattle  queued for the Rattle build machine", "dim", "rattle")
        self.hub.emit("verdict", {"row": row})
        self.stats()

    def rattle_result(self, report, row):
        name = f"{report['crate']} {report['version']}"
        st = report["status"]
        if st == "verified":
            secs = report.get("seconds")
            self.log(f"rattle  {name}  VERIFIED, R1 safe as written", "ok", "rattle")
            self.log(f"        Rattle's compiler generated and checked the proofs"
                     f"{f' in {secs:.0f}s' if isinstance(secs, (int, float)) else ''} "
                     f"(Rattle {str(report.get('rattle_commit', ''))[:7]})", "dim", "rattle")
            self.log("        no undefined behaviour for any input; it may still panic", "dim", "rattle")
        elif st == "uncounted":
            self.log(f"rattle  {name}  passed, not counted: {(report.get('errors') or [''])[0][:160]}", "medium", "rattle")
        elif st == "error":
            self.log(f"rattle  {name}  the check did not run to an answer; it stays in Ready", "dim", "rattle")
        else:
            self.log(f"rattle  {name}  not verified: {row['reasons'][0][len('Rattle R1: '):][:160]}", "medium", "rattle")
            for line in (report.get("goals") or report.get("errors") or [])[1:4]:
                self.log(f"        {redact(line)[:160]}", "dim", "rattle")
        self.hub.emit("verdict", {"row": row})
        self.stats()

    def run(self):
        self.state = "scanning"
        self.log(f"{AGENT} · scan stage online. Independent project, not affiliated with Anthropic.", "bold")
        self.log("mode    read-only. Repository code is never extracted, built or run.", "dim")
        self.log(f"rattle  compiler built {COMPILER['built']} from Anthropic's source at {COMPILER['commit'][:7]}", "dim", "rattle")
        self.log(f"github  token {'found' if self.gh.token else 'missing: 60 requests/hour only'}", "dim", "github")
        self.stats()
        while True:
            item = None
            try:
                item = self.next_repo()
                if "ask" in item:
                    self.answer(item["ask"])
                    continue
                self.process(item)
                self.wait(1.5)
            except sources.RateLimited as e:
                # Only GitHub turns wait; crates.io scanning carries on meanwhile.
                self.github_paused_until = e.reset_at + 2
                resume = time.strftime("%H:%M UTC", time.gmtime(e.reset_at))
                self.log(f"github  hourly limit reached; GitHub turns pause until {resume}, crates.io continues",
                         "medium", "github")
                if isinstance(item, dict) and item.get("source") != "crates":
                    self.pending.appendleft(item)
                self.stats()
            except Exception as e:
                name = item.get("full_name") if isinstance(item, dict) else item
                self.log(f"error   {name}: {type(e).__name__}: {str(e)[:200]}", "high", "error")
                time.sleep(3)


def shown(registry, book, full_name):
    """One crate's page."""
    row = registry.one(full_name)
    if row:
        row["said"] = [redact(str(line))[:300] for line in row["said"]]
        row["result"] = book.records[full_name]["result"]
    return row


PROJECT_PACKAGES, PROJECT_BYTES = 4000, 300_000      # the most that one Cargo.lock can ask about
LISTS_KEPT = 5  # seconds that the page's lists are reused, however many pages ask for them


def make_handler(hub, registry, worker, holders=None, store=None, nightly=None, past=None):
    book = worker.book
    store = store or Store(registry)
    holders = holders or Holders(registry, book)
    ours = lambda name: (HERE / "evidence" / name).read_text("utf-8") if (HERE / "evidence" / name).is_file() else "{}"
    notebook = json.loads(ours("research/notebook.json")) or {"backend": jobs.BACKEND, "roles": {}, "jobs": []}
    counted = counts.valid(ours("counts.json")) or {}         # until the first night brings newer ones
    agents, atlas = Agents(book, store, worker, past=past.past if past and "receipts" in past.on else None, rounds=holders.rounds), Atlas(book, store)
    skin = Skin(book)
    kept, making = {"at": None, "body": b""}, threading.Lock()

    def page_lists():
        """The answer to /api/registry. It is slow to put together, so one request makes it and the others share it."""
        if kept["at"] is not None and time.monotonic() - kept["at"] < LISTS_KEPT:
            return kept["body"]
        if not making.acquire(blocking=kept["at"] is None):
            return kept["body"]                             # another request is making the new one
        try:
            if kept["at"] is None or time.monotonic() - kept["at"] >= LISTS_KEPT:
                started = time.monotonic()
                kept["body"] = json.dumps({"lists": registry.lists(), "counts": registry.counts(),
                                           "precheck": registry.precheck_counts(), "prechecks": registry.prechecks(),
                                           "repair": registry.repair_counts(), "repairs": registry.repairs(),
                                           "compiler": COMPILER | registry.check_counts()}).encode()
                kept["at"] = started
            return kept["body"]
        finally:
            making.release()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", cookie=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400" if ctype.startswith(("image/", "font/")) else "no-store")
            if cookie is not None:                  # scripts can't read it, and other sites' pages can't make a browser send it
                self.send_header("Set-Cookie", f"r5holder={cookie}; Path=/api/; HttpOnly; SameSite=Strict; Max-Age={STAY if cookie else 0}"
                                               + ("; Secure" if worker.public else ""))
            self.end_headers()
            self.wfile.write(data)

        def world(self):
            """The 3D map's code: large, so it goes out compressed, and a browser that has this copy already isn't sent it again."""
            data, packed, tag = WORLD.get()
            same, small = self.headers.get("If-None-Match") == tag, "gzip" in self.headers.get("Accept-Encoding", "")
            data = b"" if same else packed if small else data
            self.send_response(304 if same else 200)
            for k, v in (("Content-Type", STATIC["/world.js"]), ("ETag", tag), ("Cache-Control", "no-cache"), ("Vary", "Accept-Encoding"),
                         *([] if same else [("Content-Length", str(len(data)))]), *([("Content-Encoding", "gzip")] if small and not same else [])):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def past(self, path, query):
            """The dated record: history/site.py. Large answers are compressed, and one about a fixed copy of the record can be kept by the browser."""
            got = past.get(path, urllib.parse.parse_qs(query[:2000], keep_blank_values=True)) if past else None
            if not got:
                return self._send(404, {"error": "not found"})
            status, body, keep = got
            data = json.dumps(body, separators=(",", ":")).encode()
            small = len(data) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "")
            data = gzip.compress(data, 5) if small else data
            self.send_response(status)
            for k, v in (("Content-Type", "application/json"), ("Content-Length", str(len(data))), ("Cache-Control", "public, max-age=3600" if keep and status == 200 else "no-store"), ("Vary", "Accept-Encoding"), *([("Content-Encoding", "gzip")] if small else [])):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def crates(self, args):
            """The table: /api/crates?q=&result=&size=&sort=&order=&page="""
            get = lambda k, d="": args.get(k, [d])[0]
            q, page = get("q").strip()[:200], get("page", "1")
            target = asked.parse(q) if q else None
            target = target if target and target[0] in asked.RUST else None
            repo = bool(target) and target[0] == "repo"
            words = target[1] if target else q
            out = book.find(words, get("result"), get("size") if get("size") in SIZES else "", get("sort", "downloads"), get("order", "desc") != "asc",
                            int(page) if page.isdecimal() and len(page) < 7 else 1, repo)
            # what isn't in the registry yet can be asked for
            missing = target and not book.known(*target) and {"kind": target[0], "name": target[1]}
            return self._send(200, {**out, "missing": missing or None})

        def crate(self, args):
            """One page: /api/crate?crate=NAME or ?repo=OWNER/NAME"""
            kind = "repo" if "repo" in args else "crate"
            ids = book.known(kind, args.get(kind, [""])[0][:200])
            if kind == "repo":
                ids = [i for i in ids if " › " not in i]
            row = shown(registry, book, ids[0]) if ids else None
            name = row["metrics"].get("crate") if row else args.get("crate", [""])[0][:200] if kind == "crate" else None
            others = book.other_releases(name) if name else []
            return self._send(200 if row else 404, {**(row or {"error": "not in the registry"}), "others": others,
                                                    "picked": [{**p, "lane": lane} for lane in ("rust", "linked", "repaired") for p in holders.rounds_of(row["metrics"]["crate"], lane)] if row and row["metrics"].get("crate") else [],
                                                    "beside": holders.ballots.of(name) if name else [],          # also for a crate that we only know from a check together with others
                                                    "tried": bool(ids) and holders.was_tried(book.records[ids[0]])})

        def packages(self, args):
            """Python and JavaScript. The table: /api/packages?language=&q=&result=&gained=&proved=&page="""
            get = lambda k, d="": args.get(k, [d])[0]
            lang, q, page = get("language"), get("q").strip()[:200], get("page", "1")
            if lang not in packages.LANGUAGES:
                return self._send(400, {"error": "language has to be python or javascript"})
            out = store.find(lang, q, get("result"), get("gained") == "1", int(page) if page.isdecimal() and len(page) < 7 else 1, get("proved") == "1")
            missing = q and packages.valid(lang, q) and not store.has(lang, q)
            return self._send(200, {**out, "missing": {"kind": lang, "name": q} if missing else None})

        def package(self, args):
            """One page: /api/package?language=python&name=requests"""
            lang, name = args.get("language", [""])[0], args.get("name", [""])[0][:214]
            row = store.one(lang, name) if lang in packages.LANGUAGES and packages.valid(lang, name) else None
            return self._send(200 if row else 404, {**row, "picked": [{**p, "lane": lang} for p in holders.rounds_of(row["name"], lang)]} if row else {"error": "not read yet"})

        def map(self, data=None):
            """Everything that the map draws. It's always sent compressed; every browser that can draw it can read that."""
            data = data or atlas.gzipped()
            self.send_response(200)
            for k, v in (("Content-Type", "application/json"), ("Content-Encoding", "gzip"), ("Content-Length", str(len(data))), ("Cache-Control", "public, max-age=300")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def mcp(self):
            """POST /mcp: AI agents. See agents.py."""
            origin = self.headers.get("Origin")           # only a browser sends this; an agent on someone's computer or server doesn't
            if origin and origin not in ("https://rattlefive.com",) and (worker.public or not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", origin)):
                return self._send(403, {"jsonrpc": "2.0", "error": {"code": -32600, "message": "This address isn't for web pages"}})
            n = self.headers.get("Content-Length") or ""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._send(415, {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Send JSON"}})
            if not n.isdecimal() or len(n) > 9 or int(n) > 100_000:
                return self._send(413, {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Too large"}})
            try:
                body = json.loads(self.rfile.read(int(n)))
            except (ValueError, RecursionError):
                return self._send(400, {"jsonrpc": "2.0", "error": {"code": -32700, "message": "That isn't JSON"}})
            status, answer = agents.handle(body, self.headers, self.visitor())
            return self._send(status, b"" if answer is None else answer)

        def project(self):
            """POST /api/project {"packages": [["name", "version"], ...], "language": "rust"}: what we know about each one, in the same order. Nothing is kept."""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._send(415, {"error": "send JSON"})
            n = self.headers.get("Content-Length") or ""
            if not n.isdecimal() or len(n) > 9 or int(n) > PROJECT_BYTES:
                return self._send(413, {"error": "That project is too big for this page."})
            try:
                body = json.loads(self.rfile.read(int(n)))
                wanted, lang = body["packages"], body.get("language", "rust")
                ok = (isinstance(wanted, list) and 0 < len(wanted) <= PROJECT_PACKAGES and lang in ("rust", *packages.LANGUAGES)
                      and all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) and len(x) <= (100 if lang == "rust" else 214) for x in p) and p[0] and (p[1] or lang != "rust") for p in wanted))
            except (ValueError, KeyError, TypeError, RecursionError):
                ok = False
            if not ok:
                return self._send(400, {"error": "We couldn't read any packages in that."})
            if lang != "rust":
                return self._send(200, {"packages": store.versions(lang, wanted)})
            return self._send(200, {"packages": book.versions(wanted)})

        def check(self):
            """POST /api/check {"target": "a link or a name", "language": "python"}: what we know, or a place in the line. A name without a language is a crate's."""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":     # other sites' pages can't send this
                return self._send(415, {"error": "send JSON"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if 0 < n <= 2000 else None
                target = asked.parse(body["target"]) if isinstance(body, dict) and isinstance(body.get("target"), str) else None
                lang = body.get("language") if isinstance(body, dict) else None
                if lang in packages.LANGUAGES and "://" not in body["target"]:
                    target = (lang, body["target"].strip()) if packages.valid(lang, body["target"].strip()) else None
            except (ValueError, RecursionError, KeyError, AttributeError, TypeError):
                target = None
            if not target:
                return self._send(400, {"error": "Paste a link to GitHub, crates.io, PyPI or npm, or type a package's name."})
            ids = ([target[1]] if store.has(*target) else []) if target[0] in packages.LANGUAGES else book.known(*target)
            if ids:
                return self._send(200, {"key": ":".join(target), "kind": target[0], "name": target[1], "state": "done", "note": "", "ids": ids})
            try:                                    # a holder's place in the line; everyone else keeps theirs
                wallet = holders.holder(self.cookie()) if self.cookie() else None
            except No:
                wallet = None
            return self._send(*worker.asked.submit(wallet or self.visitor(), *target, holder=bool(wallet)))

        def visitor(self):
            visitor = self.headers.get("X-Real-IP") or self.client_address[0]
            return ":".join(visitor.split(":")[:4]) if ":" in visitor else visitor     # one household has a whole /64 of IPv6 addresses

        def cookie(self):
            found = re.search(r"(?:^|;\s*)r5holder=([A-Za-z0-9_-]{20,80})(?:;|$)", self.headers.get("Cookie") or "")
            return found[1] if found else ""

        def holder(self, what):
            """POST /api/holder/start, finish, vote, check, leave. Each answers with JSON; an error has words for the visitor."""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":     # other sites' pages can't send this
                return self._send(415, {"error": "send JSON"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if 0 < n <= 4000 else None
            except (ValueError, RecursionError):
                body = None
            if not isinstance(body, dict):
                return self._send(400, {"error": "bad request"})
            try:
                if what == "start":
                    return self._send(200, holders.start(self.visitor(), body.get("wallet")))
                if what == "finish":
                    cookie = holders.finish(body.get("wallet"), body.get("code"), body.get("signature"))
                    return self._send(200, holders.show(cookie), cookie=cookie)
                if what == "leave":
                    holders.leave(self.cookie())
                    return self._send(200, holders.show(""), cookie="")
                if what == "vote":
                    if not isinstance(body.get("crate"), str) or not isinstance(body.get("on"), bool):
                        return self._send(400, {"error": "bad request"})
                    holders.vote(self.cookie(), body["crate"][:240], body["on"])
                    return self._send(200, holders.show(self.cookie()))
                if what == "propose" and past and "funding" in past.on:
                    holders.propose(self.cookie(), body)
                    return self._send(200, {"sent": True})
                if what == "check":                 # a whole project's unknown packages in one go
                    names, lang = body.get("crates"), body.get("language", "rust")
                    fits = (lambda x: packages.valid(lang, x)) if lang in packages.LANGUAGES else asked.CRATE.fullmatch
                    if not (lang in ("rust", *packages.LANGUAGES) and isinstance(names, list) and 0 < len(names) <= asked.PER_HOLDER and all(isinstance(x, str) and fits(x) for x in names)):
                        return self._send(400, {"error": f"Send up to {asked.PER_HOLDER} package names."})
                    wallet, lined, why = holders.holder(self.cookie()), [], ""
                    for name in names:
                        if not (book.known("crate", name) if lang == "rust" else store.has(lang, name)):
                            code, said = worker.asked.submit(wallet, "crate" if lang == "rust" else lang, name, holder=True)
                            if code == 429:
                                why = said["error"]
                                break
                            lined.append(name)
                    return self._send(200 if lined or not why else 429, {"lined": lined, **({"error": why} if why else {})})
                if what == "close":
                    return self.close_round()
            except No as e:
                return self._send(e.status, {"error": str(e)})
            return self._send(404, {"error": "not found"})

        def intake(self):
            """Whether the caller has the token. If not, this has answered already."""
            token = os.environ.get("RATTLE5_INTAKE_TOKEN", "")
            if len(token) < 32:
                return self._send(503, {"error": "intake is not configured"})
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {token}".encode()):
                return self._send(401, {"error": "unauthorized"})
            return True

        def close_round(self):
            """Count the round now. Only for us: scanner/nightly.py does it every night."""
            if self.intake():
                self._send(200, holders.close())

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path in ("/api/crates", "/api/crate", "/api/check"):
                args = urllib.parse.parse_qs(query[:1000])
                if path == "/api/check":
                    found = worker.asked.show(args.get("key", [""])[0][:200])
                    return self._send(200 if found else 404, found or {"error": "not in the line"})
                return self.crates(args) if path == "/api/crates" else self.crate(args)
            if path in ("/api/packages", "/api/package"):
                args = urllib.parse.parse_qs(query[:1000])
                return self.packages(args) if path == "/api/packages" else self.package(args)
            if path == "/mcp":
                self.send_response(405)
                self.send_header("Allow", "POST")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if path in ("/", "/index.html"):
                return self._send(200, (HERE / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/world.js":
                return self.world()
            if path in STATIC:
                return self._send(200, (HERE / "web" / path[1:]).read_bytes(), STATIC[path])
            if path == "/config.json":
                return self._send(200, {"public": worker.public, "features": sorted(past.on) if past else []})
            if path.startswith(("/api/history/", "/api/people/", "/api/proofs/")):
                return self.past(urllib.parse.unquote(path[:400]), query)
            if path == "/api/versions" and past and "watches" in past.on:
                return self.map(atlas.versions())
            if path == "/api/counts":
                return self._send(200, {"now": atlas.counts(), "files": registry.get_meta("counts") or counted})
            if path == "/api/map":
                return self.map()
            if path == "/api/skin":
                return self.map(skin.gzipped())
            if path == "/api/registry":
                return self._send(200, page_lists())
            if path.startswith("/api/repair/"):
                found = registry.repair_diff(urllib.parse.unquote(path[len("/api/repair/"):])[:100])
                return self._send(200 if found else 404, found or {"error": "no repair for that crate"})
            if path == "/api/holder/votes":
                return self._send(200, holders.show(self.cookie()))
            if path == "/api/holder/rounds":
                args = urllib.parse.parse_qs(query[:200])
                if args.get("round"):
                    found = holders.rounds.one(int(args["round"][0])) if re.fullmatch(r"\d{1,6}", args["round"][0]) else None
                    return self._send(200 if found else 404, found or {"error": "That round hasn't been counted."})
                return self._send(200, holders.rounds.past(int(args["page"][0]) if re.fullmatch(r"\d{1,6}", args.get("page", ["1"])[0]) and args.get("page") else 1))
            if path == "/api/status" and nightly:
                return self._send(200, nightly.status())
            if path == "/api/holder/find":
                args = urllib.parse.parse_qs(query[:1000])
                try:
                    return self._send(200, holders.find(args.get("q", [""])[0].strip()[:200], args.get("ballot", ["rust"])[0]))
                except No as e:
                    return self._send(e.status, {"error": str(e)})
            if path == "/api/research" and past and "research" in past.on:
                return self._send(200, notebook)
            if path == "/api/funding" and past and "funding" in past.on:
                return self._send(200, holders.funding())
            if path == "/api/nightly" and nightly:
                return self._send(200, nightly.work())
            if path == "/api/rattle/work":
                return self._send(200, {"items": registry.work()})
            if path == "/events":
                return self.stream()
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path == "/api/rattle/verdict":
                return self.rattle_verdict()
            if self.path == "/mcp":
                return self.mcp()
            if self.path == "/api/check":
                return self.check()
            if self.path == "/api/project":
                return self.project()
            if self.path.startswith("/api/holder/"):
                return self.holder(self.path[len("/api/holder/"):])
            self._send(404, {"error": "not found"})

        def rattle_verdict(self):
            if not self.intake():
                return
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= 300_000:
                return self._send(413, {"error": "too large"})
            try:
                rep = json.loads(self.rfile.read(n))
                ok = (isinstance(rep, dict) and rep.get("status") in PROOF_STATUSES and rep.get("rung") == "R1"
                      and all(isinstance(rep.get(k), str) and 0 < len(rep[k]) <= 200
                              for k in ("full_name", "crate", "version")))
            except (ValueError, json.JSONDecodeError):
                ok = False
            if not ok:
                return self._send(400, {"error": "bad report"})
            for k in ("goals", "errors", "axioms", "features"):
                rep[k] = [str(x)[:500] for x in (rep.get(k) or [])][:50]
            for k in ("rattle_commit", "workspace_sha256", "log_tail"):
                rep[k] = str(rep.get(k) or "")[:8000 if k == "log_tail" else 80]
            rep["seconds"] = rep["seconds"] if isinstance(rep.get("seconds"), (int, float)) else None
            if rep.get("release") is True:            # about an exact version that projects use, not the one in the table
                registry.record_release(rep)
                if rep["status"] not in ("error", "not_portable"):
                    book.release({**rep, "at": time.time()})
                return self._send(200, {"recorded": rep["status"]})
            row = registry.record_proof(rep)
            if row is None:
                return self._send(409, {"error": "no Ready crate at that version"})
            worker.rattle_result(rep, row)
            self._send(200, {"recorded": row["status"]})

        def stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q, backlog = hub.subscribe()
            try:
                for ev in backlog:
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                hub.unsubscribe(q)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--pace", type=float, default=0.12, help="seconds between file events (0 = as fast as possible)")
    ap.add_argument("--db", default=str(HERE / "data" / "registry.db"))
    ap.add_argument("--public", action="store_true", help="limit what each visitor can ask for; take the GitHub token from GITHUB_TOKEN only")
    ap.add_argument("--no-precheck", action="store_true", help="leave the Rattle precheck off")
    ap.add_argument("--no-packages", action="store_true", help="read Python and JavaScript packages only when a visitor asks")
    args = ap.parse_args()
    pathlib.Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    hub, registry = Hub(), Registry(args.db)
    worker = Worker(hub, registry, args.pace, args.public)
    worker.start()
    if not args.no_precheck:
        Prechecker(hub, registry, worker.log, worker.crates.download).start()
    store = Store(registry)
    Reacher(store, worker.asked, worker.log, walk=not args.no_packages).start()
    holders = Holders(registry, worker.book, "rattlefive.com" if args.public else f"127.0.0.1:{args.port}", store=store, projects=Projects(registry))
    nightly = None
    if args.public:                                      # only the public site shares its list with the job on GitHub and takes in what comes back
        nightly = Nightly(registry, worker.book, store, holders, worker, COMPILER["commit"])
        nightly.start()
    record = Past(pathlib.Path(args.db).parent / "history", os.environ.get("RATTLE5_LEFT_OUT"))
    past = Answers(record, features(os.environ.get("RATTLE5_FEATURES")), worker.book, store)
    if args.public:
        Taker(record, worker.log).start()
    ThreadingHTTPServer.request_queue_size = 128         # the usual 5 is fewer than one page asks for at once, and the rest could be refused
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(hub, registry, worker, holders, store, nightly, past))
    server.daemon_threads = True
    print(f"terminal at http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
