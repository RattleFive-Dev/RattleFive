"""PyPI and the npm registry: which release is the newest, which came before it, and their archives. Free, and no key is needed."""
import base64
import hashlib
import io
import json
import re
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = "rattle-verifier-scanner/0.1"
MAX_ARCHIVE = 40 * 1024 * 1024
MAX_LISTING = 60 * 1024 * 1024
LANGUAGES = ("python", "javascript")
HOME = {"python": "PyPI", "javascript": "npm"}
PY_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?")
JS_NAME = re.compile(r"(?:@[A-Za-z0-9~-][A-Za-z0-9._~-]{0,100}/)?[A-Za-z0-9~_-][A-Za-z0-9._~-]{0,110}")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+!_-]{0,99}")
FINAL = re.compile(r"v?(\d+(?:\.\d+)*)(?:\.post\d+)?$")


class NotThere(Exception):
    """The registry has nothing by that name, in words for the visitor."""


def key(lang, name):
    """How a name is filed. PyPI treats -, _ and . alike and ignores case; npm's names are lower case, but for a few old ones."""
    return re.sub(r"[-_.]+", "-", name).lower() if lang == "python" else name


def valid(lang, name):
    return bool((PY_NAME if lang == "python" else JS_NAME).fullmatch(name))


def get(url, limit=MAX_LISTING, accept=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Accept": accept} if accept else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("over the size limit")
    return data


def order(version):
    m = FINAL.match(version)
    return tuple(int(x) for x in m[1].split(".")[:6]) if m and len(m[1]) < 60 else None


def before(version, others):
    """The highest finished release below this one."""
    mine = order(version)
    lower = [(order(v), v) for v in others if order(v) is not None and mine is not None and order(v) < mine]
    return max(lower)[1] if lower else None


# ---- PyPI ----
def _pick(files):
    """The file that most people's pip would take: a wheel for every system, else the smallest one for 64-bit Linux, else the source."""
    files = [f for f in files if not f.get("yanked") and str(f.get("url", "")).startswith("https://files.pythonhosted.org/")]
    wheels = [f for f in files if f["filename"].endswith(".whl")]
    linux = [f for f in wheels if "x86_64" in f["filename"] and "linux" in f["filename"]]
    for some in ([f for f in wheels if f["filename"].endswith("-none-any.whl")], linux, wheels, [f for f in files if f.get("packagetype") == "sdist" and f["filename"].endswith((".tar.gz", ".zip", ".tgz", ".tar.bz2"))]):
        if some:
            f = min(some, key=lambda f: f.get("size") or 0)
            return {"url": f["url"], "sha256": f["digests"]["sha256"], "size": f.get("size") or 0, "file": f["filename"], "wheel": f["filename"].endswith(".whl")}
    return None


def python(name, version=None):
    try:
        d = json.loads(get(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotThere("PyPI has no package with that name.") from None
        raise
    info, releases = d["info"], d.get("releases") or {}
    version = version or info["version"]
    files = releases.get(version) or (d.get("urls") if version == info["version"] else None)
    if not files:
        raise NotThere("PyPI has no such version of it." if version != info["version"] else "It has no files on PyPI.")
    pick = _pick(files)
    if not pick:
        raise NotThere("Every file of that release has been withdrawn.")
    old = before(version, [v for v, f in releases.items() if _pick(f)])
    needs = []
    for r in (info.get("requires_dist") or []) if version == info["version"] else []:
        m = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", r)
        if m and "extra ==" not in r and "extra==" not in r:
            needs.append(m[0])
    when = min((f.get("upload_time_iso_8601") or "" for f in files), default="")
    return {"name": info["name"], "version": version, "latest": version == info["version"], "archive": pick, "released": when[:10] or None, "needs": list(dict.fromkeys(needs))[:80],
            "before": {"version": old, "archive": _pick(releases[old])} if old else None, "about": (info.get("summary") or "")[:200]}


# ---- npm ----
def _dist(v):
    d = v.get("dist") or {}
    url = str(d.get("tarball") or "")
    return {"url": url, "integrity": d.get("integrity"), "shasum": d.get("shasum"), "size": d.get("unpackedSize") or 0, "file": url.rsplit("/", 1)[-1], "wheel": False} \
        if url.startswith("https://registry.npmjs.org/") else None


def javascript(name, version=None):
    try:
        d = json.loads(get("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"), accept="application/vnd.npm.install-v1+json"))
    except urllib.error.HTTPError as e:
        if e.code in (404, 405):
            raise NotThere("npm has no package with that name.") from None
        raise
    versions, newest = d.get("versions") or {}, (d.get("dist-tags") or {}).get("latest")
    version = version or newest
    if not version or version not in versions or not _dist(versions[version]):
        raise NotThere("npm has no such version of it." if version and version != newest else "It has no files on npm.")
    old = before(version, [v for v in versions if _dist(versions[v])])
    return {"name": d.get("name") or name, "version": version, "latest": version == newest, "archive": _dist(versions[version]), "released": None,
            "needs": list(versions[version].get("dependencies") or {})[:80], "before": {"version": old, "archive": _dist(versions[old])} if old else None, "about": ""}


FIND = {"python": python, "javascript": javascript}


def archive(a):
    """An archive's bytes, checked against the hash that the registry gives for it."""
    data = get(a["url"], MAX_ARCHIVE, timeout=90)
    if a.get("sha256"):
        ok = hashlib.sha256(data).hexdigest() == a["sha256"]
    elif a.get("integrity"):
        kind, _, want = a["integrity"].split()[0].partition("-")
        ok = kind in ("sha512", "sha384", "sha256", "sha1") and base64.b64encode(hashlib.new(kind, data).digest()).decode() == want
    else:
        ok = bool(a.get("shasum")) and hashlib.sha1(data).hexdigest() == a["shasum"]
    if not ok:
        raise RuntimeError("the download doesn't match the registry's hash")
    return data


def advisories(lang, pairs):
    """Which of these (name, version) pairs OSV lists, as {(name, version): [ids]}. An id that starts with MAL- is a report of malware."""
    out, pairs = {}, list(dict.fromkeys(pairs))
    for i in range(0, len(pairs), 500):
        some = pairs[i:i + 500]
        body = json.dumps({"queries": [{"package": {"name": n, "ecosystem": HOME[lang]}, "version": v} for n, v in some]}).encode()
        req = urllib.request.Request("https://api.osv.dev/v1/querybatch", data=body, headers={"Content-Type": "application/json", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            for pair, res in zip(some, json.load(r).get("results", [])):
                ids = [x["id"] for x in res.get("vulns", [])]
                if ids:
                    out[pair] = ids
    return out


def downloads(name):
    """An npm package's downloads in the last month."""
    try:
        return int(json.loads(get("https://api.npmjs.org/downloads/point/last-month/" + urllib.parse.quote(name, safe="@/"), 100_000))["downloads"])
    except (urllib.error.HTTPError, KeyError, TypeError):
        return None


def most_used(lang, n):
    """[(name, downloads in the last 30 days or None)], most used first. Both lists are kept by volunteers."""
    if lang == "python":
        return [(r["project"], int(r["download_count"])) for r in json.loads(get("https://hugovk.dev/top-pypi-packages/top-pypi-packages.min.json"))["rows"][:n]]
    dist = _dist(json.loads(get("https://registry.npmjs.org/npm-high-impact/latest")))
    with tarfile.open(fileobj=io.BytesIO(archive(dist)), mode="r:gz") as t:
        text = t.extractfile("package/lib/top-download.js").read(MAX_LISTING).decode()     # a plain list of names; read as text
    return [(x, None) for x in re.findall(r"^\s*'([^'\n]+)',?$", text, re.M) if valid(lang, x)][:n]


class News:
    """Names of packages that have just had a release."""

    def __init__(self):
        self.seen, self.seq = set(), None

    def python(self):
        links = [i.findtext("link") or "" for i in ET.fromstring(get("https://pypi.org/rss/updates.xml", 5_000_000)).iter("item")]
        found = [re.match(r"https://pypi\.org/project/([^/]+)/[^/]+/$", x) for x in links if x not in self.seen]
        self.seen = set(links) | (self.seen if len(self.seen) < 5000 else set())
        return list(dict.fromkeys(m[1] for m in found if m))

    def javascript(self):
        url = "https://replicate.npmjs.com/registry/_changes?"
        if self.seq is None:
            self.seq = json.loads(get(url + "limit=1&descending=true", 5_000_000))["last_seq"]
            return []
        out = []
        for _ in range(5):
            d = json.loads(get(url + f"limit=2000&since={self.seq}", 20_000_000))
            out += [r["id"] for r in d["results"] if not r.get("deleted")]
            self.seq = d["last_seq"]
            if len(d["results"]) < 2000:
                break
        return list(dict.fromkeys(out))
