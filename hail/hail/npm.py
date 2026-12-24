"""Downloads packages from npm and checks them against the hashes it gives. They are only ever read."""
import base64
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .package import fits, number

LIMIT = 60 * 1024 * 1024
NAME = re.compile(r"(?:@[A-Za-z0-9~-][A-Za-z0-9._~-]{0,100}/)?[A-Za-z0-9~_-][A-Za-z0-9._~-]{0,110}")


class NotFound(Exception):
    pass


def get(url, accept="*/*"):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hail/0.1", "Accept": accept}), timeout=60) as r:
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise NotFound("it's too large to read here")
    return data


def fetch(name, wanted=None):
    """(bytes, {package it needs: range}). The newest release that fits `wanted`, or npm's `latest`."""
    if not NAME.fullmatch(name):
        raise NotFound("that isn't a package's name")
    try:
        d = json.loads(get("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"), "application/vnd.npm.install-v1+json"))
    except urllib.error.HTTPError as e:
        if e.code in (404, 405):
            raise NotFound("npm has no package with that name") from None
        raise
    versions, latest = d.get("versions") or {}, (d.get("dist-tags") or {}).get("latest")
    if wanted is None or latest in versions and fits(latest, wanted):
        pick = latest
    else:
        pick = max((v for v in versions if fits(v, wanted)), key=lambda v: number(v) or (0, 0, 0), default=None)
    if pick not in versions:
        raise NotFound("npm has no such version of it")
    dist = versions[pick]["dist"]
    if not dist["tarball"].startswith("https://registry.npmjs.org/"):
        raise NotFound("its files aren't on npm")
    data = get(dist["tarball"])
    if dist.get("integrity"):
        kind, _, want = dist["integrity"].split()[0].partition("-")
        good = kind in ("sha512", "sha384", "sha256", "sha1") and base64.b64encode(hashlib.new(kind, data).digest()).decode() == want
    else:
        good = hashlib.sha1(data).hexdigest() == dist.get("shasum")
    if not good:
        raise NotFound("the download doesn't match npm's hash")
    return data, {**(versions[pick].get("peerDependencies") or {}), **(versions[pick].get("optionalDependencies") or {}), **(versions[pick].get("dependencies") or {})}


def with_needs(name, version=None, most=60):
    """The package first, then one release of everything that it says it needs."""
    data, needs = fetch(name, version)
    out, seen, todo, missing = [data], {name}, list(needs.items()), []
    while todo:
        n, wanted = todo.pop(0)
        if n in seen:
            continue
        seen.add(n)
        if len(out) >= most:
            missing.append(n)
            continue
        try:
            data, needs = fetch(n, wanted)
        except NotFound:
            missing.append(n)                                        # the prover refuses whatever loads it
            continue
        out.append(data)
        todo += needs.items()
    return out, missing
