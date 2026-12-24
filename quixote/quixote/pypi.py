"""Downloads wheels from PyPI and checks them against the hashes it gives. They are only ever read."""
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

LIMIT = 40 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?")


class NotFound(Exception):
    pass


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "quixote/0.1"}), timeout=60) as r:
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise NotFound("it's too large to read here")
    return data


def key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel(name, version=None):
    """(bytes, sha256, names of the packages it needs). Only wheels made for every system, since others hold compiled code."""
    if not NAME.fullmatch(name):
        raise NotFound("that isn't a package's name")
    try:
        d = json.loads(get("https://pypi.org/pypi/" + urllib.parse.quote(name) + (f"/{urllib.parse.quote(version, safe='')}" if version else "") + "/json"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotFound("PyPI has no such package or version") from None
        raise
    files = [f for f in d["urls"] if f["filename"].endswith("-none-any.whl") and not f.get("yanked") and f["url"].startswith("https://files.pythonhosted.org/")]
    if not files:
        raise NotFound("it has no wheel for every system, so it probably has compiled code")
    data, want = get(files[0]["url"]), files[0]["digests"]["sha256"]
    if hashlib.sha256(data).hexdigest() != want:
        raise NotFound("the download doesn't match PyPI's hash")
    needs = [re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", r)[0] for r in d["info"].get("requires_dist") or [] if not re.search(r"extra\s*==", r)]
    return data, want, list(dict.fromkeys(needs))


def with_needs(name, version=None, most=40):
    """The package first, then the newest release of everything that it says it needs."""
    data, sha, needs = wheel(name, version)
    out, seen, todo, missing = [(data, sha)], {key(name)}, needs, []
    while todo:
        n = todo.pop(0)
        if key(n) in seen:
            continue
        seen.add(key(n))
        if len(out) >= most:
            missing.append(n)
            continue
        try:
            data, sha, more = wheel(n)
        except NotFound:
            missing.append(n)                                        # the prover refuses whatever imports it
            continue
        out.append((data, sha))
        todo += more
    return out, missing
