# SPDX-License-Identifier: Apache-2.0
"""The monthly report and the yearly archive, written from the result files in this repo and nothing else. The same files give the same text.

    python -m research.report 2026-12          prints the report for a month
    python -m research.report 2026             prints the list of files for a year, with their hashes
"""
import hashlib
import json
import pathlib
import re
import sys

from history import counts

HERE = pathlib.Path(__file__).resolve().parent.parent


def month(when, root=HERE):
    """What was tried in a month and what passed for the first time in it."""
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", when):
        raise ValueError("a month looks like 2026-12")
    lines = [f"# What was checked in {when}", "", "| | Versions tried | Passed | Passed for the first time |", "|---|---|---|---|"]
    for kind, words in counts.WORDS.items():
        every = list(counts.rows(kind, root))
        now = [r for r in every if r[3][:7] == when]
        if now:
            before, good = {r[:2] for r in every if r[2] and r[3][:7] < when}, {r[:2] for r in now if r[2]}
            lines.append(f"| {words} | {len({r[:2] for r in now}):,} | {len(good):,} | {len(good - before):,} |")
    if len(lines) == 4:
        return "\n".join([lines[0], "", "Nothing was checked.", ""])
    return "\n".join([*lines, "", "A version that didn't pass isn't faulty: most of them use something that the check doesn't accept yet. Quixote and Hail have not been reviewed by anyone outside the project.", ""])


def year(when, root=HERE):
    """Everything someone needs to add a year up again: each result file with its hash, and the totals at the end of the year."""
    if not re.fullmatch(r"20\d\d", when):
        raise ValueError("a year looks like 2026")
    files, totals = [], {}
    for kind, (_, patterns) in counts.KINDS.items():
        for file in sorted(f for p in patterns for f in root.glob(p)):
            day = re.search(r"(\d{4})-\d\d-\d\d", file.name)
            if day and day[1] == when:
                # With \n line ends, as they are in the repo, so that the hash is the same on Windows
                body = file.read_bytes().replace(b"\r\n", b"\n")
                files.append({"kind": kind, "file": file.relative_to(root).as_posix(), "sha256": hashlib.sha256(body).hexdigest(), "lines": body.count(b"\n")})
        every = [r for r in counts.rows(kind, root) if r[3][:4] <= when]
        totals[kind] = {"versions": len({r[:2] for r in every}), "versions_passed": len({r[:2] for r in every if r[2]}), "packages_passed": len({r[0] for r in every if r[2]})}
    return {"year": when, "files": files, "totals": totals, "how": "history/counts.py says what is counted. evidence/COUNTS.md explains the figures from before it."}


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) == 2 else sys.exit(__doc__)
    print(month(a) if "-" in a else json.dumps(year(a), indent=1))
