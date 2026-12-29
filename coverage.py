"""How much of a project's lock file has been checked, at exactly the versions it uses. One file, Python 3.11 or newer, nothing to install.

    python coverage.py Cargo.lock                            prints the counts
    python coverage.py Cargo.lock --at-least 25              ends with 1 if fewer than 25% are checked
    python coverage.py package-lock.json --badge proof.svg   also draws a badge
    python coverage.py uv.lock --index index.json            uses an index you saved before, and no network at all

The lock file never leaves this computer. The only thing asked of the network is the public list of everything that has been checked, which is the
same for everybody. Rust packages count when Rattle's compiler verified them, Python and JavaScript ones when Quixote or Hail proved that they
can't reach outside themselves on their own. Neither says that a package is safe, or anything about the project as a whole.

Ends with 0 if all is well, 1 below --at-least, 2 if the file can't be read, 3 if the list can't be had.
"""
import argparse
import datetime
import gzip
import html
import json
import re
import sys
import tomllib
import urllib.request

INDEX = "https://rattlefive.com/api/proofs/index"
CRATES = ("registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/")
NPM = re.compile(r"https://registry\.(?:npmjs\.org|yarnpkg\.com)/")
NPM_NAME, VERSION, PY_NAME = re.compile(r"(?:@[\w.~-]+/)?[\w.~-]+", re.A), re.compile(r"[0-9A-Za-z.+-]{1,100}"), re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?")
PINNED = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:(===?|~=|>=|<=|!=|<|>)\s*([0-9A-Za-z.+!*-]+)[^;]*)?(?:;.*|\s--hash.*)?")


class Unreadable(Exception):
    pass


def read_lock(text):
    """(language, [(name, version), ...] from the public registry, how many are the project's own or from elsewhere). The same rules as web/lock.js."""
    text, seen, left = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n"), {}, 0
    if text.lstrip().startswith("{"):
        try:
            d = json.loads(text)
        except ValueError:
            raise Unreadable("that isn't JSON") from None

        def take(name, p):
            nonlocal left
            r = p.get("resolved")
            if p.get("link") or p.get("inBundle") and not r:
                return
            v = p.get("version")
            if isinstance(name, str) and isinstance(v, str) and len(name) <= 214 and NPM_NAME.fullmatch(name) and VERSION.fullmatch(v) and (r is None or isinstance(r, str) and NPM.match(r)):
                seen[name, v] = True
            else:
                left += 1
        if isinstance(d.get("packages"), dict):
            for path, p in d["packages"].items():
                if isinstance(p, dict) and "node_modules/" in path:
                    take(p.get("name") or path[path.rindex("node_modules/") + 13:], p)
        elif d.get("lockfileVersion") and isinstance(d.get("dependencies"), dict):
            line = [d["dependencies"]]
            while line:
                for name, p in line.pop().items():
                    if isinstance(p, dict):
                        take(name, p)
                        line.append(p.get("dependencies") or {})
        return "javascript", list(seen), left
    if re.search(r"^\[\[package\]\][ \t]*$", text, re.M):
        try:
            rows = tomllib.loads(text)["package"]
        except (tomllib.TOMLDecodeError, KeyError):
            raise Unreadable("that isn't a lock file we know") from None
        uv = any(isinstance(p.get("source"), dict) and not p["source"].get("type") for p in rows)
        python = uv or any("python-versions" in p for p in rows)
        for p in rows:
            name, version, source = p.get("name"), p.get("version"), p.get("source")
            if not isinstance(version, str):
                left += uv
                continue
            if uv:
                good = str(source.get("registry", "")).rstrip("/") == "https://pypi.org/simple" and set(source) == {"registry"} if isinstance(source, dict) else False
            elif python:
                good = source is None
            else:
                good = source in CRATES and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and VERSION.fullmatch(version)
            if good and (not python or PY_NAME.fullmatch(name) and len(version) <= 100):
                seen[name, version] = True
            else:
                left += 1
        return "python" if python else "rust", list(seen), left
    if re.search(r"^\[", text, re.M):
        raise Unreadable("that isn't a lock file we know")
    lines = [x for x in (re.sub(r"(?:^|\s)#.*$", "", x).strip() for x in re.sub(r"\\\n", " ", text).split("\n")) if x]
    pinned = [PINNED.fullmatch(x) for x in lines]
    if not lines or sum(map(bool, pinned)) < len(lines) / 2:
        raise Unreadable("we couldn't find a list of packages in that")
    for x, m in zip(lines, pinned):
        if m and PY_NAME.fullmatch(m[1]):
            seen[m[1], m[3] if (m[2] or "").startswith("==") and "*" not in m[3] else ""] = True
        elif not x.startswith("-") or re.match(r"-e\b", x):
            left += 1
    return "python", list(seen), left


def key(language, name):
    return re.sub(r"[-_.]+", "-", name).lower() if language == "python" else name


def measure(language, packages, left, index):
    """Every package from the public registry is in the total, the ones that nobody has checked too. Repaired and linked checks are counted apart."""
    known = index[language]
    kinds = [set(known.get(key(language, n), {}).get(v, ())) for n, v in packages]
    yes, total = sum(bool(k & {"rattle", "quixote", "hail"}) for k in kinds), len(packages)
    return {"language": language, "checked": yes, "total": total, "percent": round(100 * yes / total, 2) if total else None, "linked_only": sum(k <= {"linked", "repaired"} and "linked" in k for k in kinds),
            "repaired_copy_only": sum(k == {"repaired"} for k in kinds), "without_an_exact_version": sum(not v for _, v in packages), "left_out": left, "as_of": datetime.datetime.fromtimestamp(index["until"], datetime.timezone.utc).strftime("%Y-%m-%d"), "record": index["rev"],
            "unchecked": sorted(f"{n} {v}".strip() for (n, v), k in zip(packages, kinds) if not k)}


def badge(m):
    left = "verified by Rattle" if m["language"] == "rust" else "proved by Quixote" if m["language"] == "python" else "proved by Hail"
    right = f"{m['checked']} of {m['total']}" if m["total"] else "N/A"
    say = f"{left}: {right} packages at the versions in the lock file, as of {m['as_of']}"
    a, b = 7 * len(left) + 16, 7 * len(right) + 16
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{a + b}" height="20" role="img" aria-label="{html.escape(say)}"><title>{html.escape(say)}</title><rect width="{a + b}" height="20" rx="3" fill="#0b0f0e"/>'
            f'<rect x="{a}" width="{b}" height="20" rx="3" fill="#74e3a0"/><g font-family="Consolas,Menlo,monospace" font-size="11"><text x="8" y="14" fill="#eef5f0" textLength="{a - 16}">{left}</text><text x="{a + 8}" y="14" fill="#04110a" textLength="{b - 16}">{right}</text></g></svg>\n')


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rattle5-coverage/1", "Accept-Encoding": "gzip"}), timeout=60) as r:
        data = r.read(50_000_000)
        return gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data


def main(args=None):
    ap = argparse.ArgumentParser(description="How much of a lock file has been checked, at exactly the versions it uses")
    ap.add_argument("lock")
    ap.add_argument("--index", help="a saved copy of " + INDEX)
    ap.add_argument("--at-least", type=float, help="percent that have to be checked")
    ap.add_argument("--badge", help="draw an SVG badge here")
    ap.add_argument("--json", action="store_true", help="print everything as JSON")
    a = ap.parse_args(args)
    try:
        with open(a.lock, encoding="utf-8") as f:
            language, packages, left = read_lock(f.read())
    except (OSError, UnicodeDecodeError, Unreadable) as e:
        print(f"Can't read {a.lock}: {e}", file=sys.stderr)
        return 2
    try:
        if a.index:
            with open(a.index, encoding="utf-8") as f:
                index = json.load(f)
        else:
            index = json.loads(fetch(INDEX))
        m = measure(language, packages, left, index)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"The list of checked packages can't be had right now: {type(e).__name__}", file=sys.stderr)
        return 3
    if a.badge:
        with open(a.badge, "w", encoding="utf-8", newline="\n") as f:
            f.write(badge(m))
    if a.json:
        print(json.dumps(m, indent=1))
    else:
        print(f"{m['checked']} of {m['total']} packages are {'verified by Rattle' if language == 'rust' else 'proved by ' + ('Quixote' if language == 'python' else 'Hail')} at the versions used here ({'N/A' if m['percent'] is None else str(m['percent']) + '%'}), as of {m['as_of']}.")
        for n, text in ((m["linked_only"], "only checked together with other packages"), (m["repaired_copy_only"], "only checked as a repaired copy, which says nothing about the original"), (m["without_an_exact_version"], "without an exact version, so counted as not checked"), (left, "the project's own or from elsewhere, not counted")):
            if n:
                print(f"  {n} {text}")
    return 1 if a.at_least is not None and m["total"] and m["percent"] < a.at_least else 0


if __name__ == "__main__":
    sys.exit(main())
