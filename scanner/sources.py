"""Network sources: the GitHub REST API (free) and the OSV advisory database (free).

The GitHub token is read from GITHUB_TOKEN, or from the GitHub CLI if that is
signed in. It is only ever sent to api.github.com: archive downloads redirect to
codeload.github.com without it. It is never logged.
"""
import json
import os
import re
import threading
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
UA = "rattle-verifier-scanner/0.1"
MAX_ARCHIVE_BYTES = 40 * 1024 * 1024


class RateLimited(Exception):
    def __init__(self, reset_at):
        super().__init__(f"GitHub rate limit, resets at {reset_at}")
        self.reset_at = reset_at


def _cli_token():
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


class GitHub:
    def __init__(self, use_cli=True):
        self.token = os.environ.get("GITHUB_TOKEN") or (_cli_token() if use_cli else None)
        self.remaining = None
        self.limit = None
        self.reset_at = 0.0

    def spare(self, keep):
        """Whether this hour's requests stretch to more than the `keep` that are held back."""
        return self.remaining is None or self.remaining > keep or time.time() > self.reset_at

    def _open(self, url, accept="application/vnd.github+json"):
        req = urllib.request.Request(url, headers={
            "Accept": accept, "User-Agent": UA, "X-GitHub-Api-Version": "2022-11-28"})
        if self.token:
            req.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) and (e.headers.get("X-RateLimit-Remaining") == "0" or e.code == 429):
                reset = int(e.headers.get("X-RateLimit-Reset") or time.time() + 60)
                raise RateLimited(reset) from None
            raise
        rem = resp.headers.get("X-RateLimit-Remaining")
        if rem is not None and "/search/" not in url:
            self.remaining = int(rem)
            self.limit = int(resp.headers.get("X-RateLimit-Limit") or 0)
            self.reset_at = float(resp.headers.get("X-RateLimit-Reset") or 0)
        return resp

    def _json(self, url):
        with self._open(url) as r:
            return json.load(r)

    def search_repos(self, query, page, per_page=30):
        q = urllib.parse.urlencode({"q": query, "sort": "updated", "order": "desc",
                                    "per_page": per_page, "page": page})
        return self._json(f"{API}/search/repositories?{q}").get("items", [])

    def repo(self, full_name):
        return self._json(f"{API}/repos/{full_name}")

    def head_sha(self, full_name, branch):
        url = f"{API}/repos/{full_name}/commits/{urllib.parse.quote(branch, safe='')}"
        with self._open(url, accept="application/vnd.github.sha") as r:
            return r.read(100).decode().strip()

    def archive(self, full_name, sha):
        """Download the repository's tar.gz at one commit into memory."""
        with self._open(f"{API}/repos/{full_name}/tarball/{sha}") as r:
            data = r.read(MAX_ARCHIVE_BYTES + 1)
        if len(data) > MAX_ARCHIVE_BYTES:
            raise ValueError(f"archive is over {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB")
        return data


def osv_lookup(packages):
    """Ask OSV which crate versions have advisories. Returns {(name, version): [ids]}."""
    out = {}
    packages = list(dict.fromkeys(packages))
    for i in range(0, len(packages), 500):
        chunk = packages[i:i + 500]
        body = json.dumps({"queries": [
            {"package": {"name": n, "ecosystem": "crates.io"}, "version": v} for n, v in chunk]}).encode()
        req = urllib.request.Request("https://api.osv.dev/v1/querybatch", data=body,
                                     headers={"Content-Type": "application/json", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            results = json.load(r).get("results", [])
        for (n, v), res in zip(chunk, results):
            ids = [x["id"] for x in res.get("vulns", [])]
            if ids:
                out[(n, v)] = ids
    return out



# ---- crates.io: free, no key; its crawler policy asks for at most one API request a second ----
CRATES_API = "https://crates.io/api/v1"
MAX_CRATE_BYTES = 10 * 1024 * 1024
_crates_lock = threading.Lock()
_crates_last = [0.0]
GITHUB_REPO_RE = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/#?].*)?$")


def _crates_get(url):
    with _crates_lock:
        delay = _crates_last[0] + 1.1 - time.time()
        if delay > 0:
            time.sleep(delay)
        _crates_last[0] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def crates_io_downloads(name):
    """All-time downloads for a crate on crates.io, or None if it does not exist there."""
    try:
        return int(_crates_get(f"{CRATES_API}/crates/{urllib.parse.quote(name)}")["crate"]["downloads"])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def github_repo(url):
    m = GITHUB_REPO_RE.match((url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


class CratesIO:
    """Walks crates.io from the most downloaded down, keeping crates whose source is on GitHub."""

    def __init__(self):
        self.next_page = "?sort=downloads&per_page=100"
        self.page_no = 0

    def page(self):
        data = _crates_get(f"{CRATES_API}/crates{self.next_page}")
        self.page_no += 1
        nxt = (data.get("meta") or {}).get("next_page")
        if nxt:
            self.next_page = nxt
        else:
            self.next_page, self.page_no = "?sort=downloads&per_page=100", 0
        out = []
        for c in data.get("crates", []):
            repo = github_repo(c.get("repository"))
            version = c.get("max_stable_version") or c.get("default_version") or c.get("max_version")
            if repo and version and not c.get("yanked"):
                out.append({"crate": c["name"], "version": version, "repo": repo,
                            "downloads": c.get("downloads", 0), "description": (c.get("description") or "").strip()})
        return out, len(data.get("crates", []))

    @staticmethod
    def one(name):
        """One crate by name, as page() would list it, except that its source may be anywhere. None if crates.io has none."""
        try:
            c = _crates_get(f"{CRATES_API}/crates/{urllib.parse.quote(name)}")["crate"]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        return {"crate": c["name"], "version": None if c.get("yanked") else c.get("max_stable_version") or c.get("default_version") or c.get("max_version"),
                "repo": github_repo(c.get("repository")), "downloads": c.get("downloads", 0), "description": (c.get("description") or "").strip()}

    def required_deps(self, name, version):
        data = _crates_get(f"{CRATES_API}/crates/{urllib.parse.quote(name)}/{urllib.parse.quote(version)}/dependencies")
        return list(dict.fromkeys(d["crate_id"] for d in data.get("dependencies", [])
                                  if d.get("kind") == "normal" and not d.get("optional")))

    def download(self, name, version):
        """The published .crate archive (a tar.gz), into memory. Served from the static CDN, not the API."""
        url = f"https://static.crates.io/crates/{urllib.parse.quote(name)}/{urllib.parse.quote(name)}-{urllib.parse.quote(version)}.crate"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(MAX_CRATE_BYTES + 1)
        if len(data) > MAX_CRATE_BYTES:
            raise ValueError("crate archive is over 10 MB")
        return data
