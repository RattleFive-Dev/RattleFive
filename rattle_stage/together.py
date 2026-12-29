# SPDX-License-Identifier: Apache-2.0
"""Works out which other crates one crate needs, down to the last one, so that compiler/batch.py can check them all together.

It asks crates.io's index for versions and reads the crates' sources as text. Nothing is run. Of the versions that fit it takes one that has
passed before, if there is one, and otherwise the newest. A crate that the scan flags is never brought in.
"""
import hashlib
import json
import re
import urllib.error
import urllib.request

from rattle_stage.linked import Missing, NotPortable, build_linked, plan
from scanner import scan, verdict
from scanner.sources import CratesIO

MOST = 30


def number(v):
    core, _, pre = v.split("+")[0].partition("-")
    return tuple(int(x) for x in core.split("."))[:3], pre


def _one(requirement, version):
    m = re.match(r"\s*(\^|~|>=|<=|>|<|=)?\s*(.*?)\s*$", requirement)
    op, want = m[1] or "^", m[2].split("+")[0]
    n, pre = number(version)
    if want in ("", "*"):
        return not pre
    want, _, wpre = want.partition("-")
    parts = want.split(".")
    a = tuple(int(p) for p in parts if p not in ("*", "x", "X"))
    f = (a + (0, 0, 0))[:3]
    if pre and not (wpre and f == n):                       # a pre-release only fits if it was asked for
        return False
    if op == "=" or len(a) < len(parts) and op == "^":
        return n[:len(a)] == a and pre == wpre
    if op == "~":
        return n >= f and n[:min(2, len(a))] == a[:2]
    if op == "^":
        if n < f or n == f and pre and pre < wpre:
            return False
        first = next((i for i in range(len(a)) if f[i]), len(a) - 1)
        return n[:first + 1] == f[:first + 1]
    return {">=": n >= f, "<=": n[:len(a)] <= a, ">": n[:len(a)] > a, "<": n < f}[op]


def fits(requirement, version):
    """Whether a version is one that Cargo would take for a requirement."""
    try:
        return all(_one(r, version) for r in requirement.split(","))
    except ValueError:
        return False


def index(crate):
    """{version: its line in crates.io's index}"""
    n = crate.lower()
    folder = f"{len(n)}" if len(n) < 3 else f"3/{n[0]}" if len(n) == 3 else f"{n[:2]}/{n[2:4]}"
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://index.crates.io/{folder}/{n}", headers={"User-Agent": "rattle5"}), timeout=30) as r:
            return {e["vers"]: e for e in map(json.loads, filter(str.strip, r.read().decode().splitlines()))}
    except urllib.error.HTTPError as e:
        if e.code in (404, 410, 451):
            return {}
        raise


class Planner:
    def __init__(self, passed=(), index=index, download=lambda c, v: CratesIO.download(None, c, v)):
        """`passed` has the (crate, version) pairs that Rattle has verified."""
        self.passed, self._index, self._download, self.lists, self.files = set(passed), index, download, {}, {}

    def of(self, crate):
        if crate not in self.lists:
            self.lists[crate] = self._index(crate)
        return self.lists[crate]

    def pull(self, crate, version, root=False):
        if (crate, version) not in self.files:
            data = self._download(crate, version)
            if hashlib.sha256(data).hexdigest() != self.of(crate)[version]["cksum"]:
                raise NotPortable(f"{crate} {version}: the download isn't the one that crates.io publishes")
            if not root:
                s = scan.scan_archive(data)
                if s["metrics"].get("proc_macro"):
                    raise NotPortable(f"needs {crate}, a procedural macro, which Rattle doesn't have")
                if verdict.decide([f for f in s["findings"] if f["rule"] != "typosquat"], s["metrics"], s["metrics"].get("license"))["status"] == "flagged":
                    raise NotPortable(f"needs {crate} {version}, which our scan flagged")
            self.files[crate, version] = data
        return self.files[crate, version]

    def pick(self, crate, requirement):
        some = [v for v, e in self.of(crate).items() if not e["yanked"] and fits(requirement, v)]
        if not some:
            raise NotPortable(f"no version of {crate} fits {requirement}")
        return max(some, key=lambda v: ((crate, v) in self.passed, number(v)[0], not number(v)[1], number(v)[1]))

    def grow(self, archives, root, most):
        for _ in range(most):
            try:
                return plan(archives, root)[0]
            except Missing as m:
                v = self.pick(m.package, m.requirement)
                archives[m.package, v] = self.pull(m.package, v)
        raise NotPortable(f"needs more than {most} crates")

    def together(self, crate, version):
        """[{"crate", "version", "sha256"}, ...] for the crates that it needs. NotPortable says why it can't be set up."""
        archives = {(crate, version): self.pull(crate, version, root=True)}
        group, tried = self.grow(archives, crate, MOST), set()
        while todo := [x for it in group.values() for x in it["lacks"] if x not in tried]:       # crates that only its tests name, where they can be had
            tried.add(todo[0])
            more = dict(archives)
            try:
                v = self.pick(*todo[0])
                more[todo[0][0], v] = self.pull(todo[0][0], v)
                grown = self.grow(more, crate, 8)
                build_linked(more, crate)
                archives, group = more, grown
            except NotPortable:
                pass
        chosen = dict(archives.keys())
        for name, it in group.items():
            for _, d, _ in it["asks"]:
                if not all(fits(q, chosen[d["package"]]) for q in d["versions"]):
                    raise NotPortable(f"{name} wants another version of {d['package']} than the rest")
        return [{"crate": x["crate"], "version": x["version"], "sha256": self.of(x["crate"])[x["version"]]["cksum"]} for x in build_linked(archives, crate)[1]["with"]]
