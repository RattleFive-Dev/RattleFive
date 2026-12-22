"""Turn scan findings into one of the registry's lists.

flagged       the security scan found a critical or high finding; the repo stops here
unverifiable  clean, but out of scope for a Rattle port (each reason is listed)
ready         clean and in scope; waiting for the Rattle stage
verified      set only by the Rattle stage, never by this module
"""
import re

from .rules import SEV_RANK

PERMISSIVE = {"MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Zlib", "0BSD",
              "Unlicense", "BSL-1.0", "CC0-1.0", "Unicode-DFS-2016", "Unicode-3.0"}
MAX_DEPS = 0          # the pilot ports only crates with no dependencies
MAX_RS_LINES = 6000


def license_ok(expr):
    """Is an SPDX license expression satisfiable with permissive licenses only?
    OR needs one permissive side, AND needs both, parentheses group, WITH adds an
    exception to a license. Old crates write 'MIT/Apache-2.0', which means OR."""
    if not expr or not isinstance(expr, str):
        return False
    tokens = re.findall(r"\(|\)|[^\s()/]+|/", expr)
    tokens = ["OR" if t == "/" else t for t in tokens]
    pos = [0]

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def take():
        pos[0] += 1
        return tokens[pos[0] - 1]

    def factor():
        t = take()
        if t == "(":
            v = disj()
            if take() != ")":
                raise ValueError("unbalanced")
            return v
        if t in ("AND", "OR", "WITH", ")", None):
            raise ValueError("bad token")
        if peek() == "WITH":
            take()
            take()
        return t.rstrip("+") in PERMISSIVE

    def conj():
        v = factor()
        while peek() == "AND":
            take()
            v = factor() and v
        return v

    def disj():
        v = conj()
        while peek() == "OR":
            take()
            v = conj() or v
        return v

    try:
        result = disj()
        return result and pos[0] == len(tokens)
    except (ValueError, IndexError):
        return False


def decide(findings, metrics, license_id):
    top = max((SEV_RANK[f["severity"]] for f in findings), default=0)
    if top >= SEV_RANK["high"]:
        label = "critical" if top == SEV_RANK["critical"] else "high"
        worst = [f for f in findings if SEV_RANK[f["severity"]] == top]
        return {
            "status": "flagged",
            "severity": label,
            "reasons": [f"{f['title']} ({f['path']}{':' + str(f['line']) if f['line'] else ''})" for f in worst[:4]],
        }

    reasons = []
    if not license_ok(license_id):
        reasons.append(f"license {license_id or 'missing'} is not on the permissive list")
    if metrics["rs_lines"] == 0:
        reasons.append("no Rust source")
    if metrics["crates"] > 1:
        reasons.append(f"workspace of {metrics['crates']} crates")
    if metrics["build_script"]:
        reasons.append("has a build script")
    if metrics["proc_macro"]:
        reasons.append("is a proc-macro crate")
    if metrics["deps"] > MAX_DEPS:
        reasons.append(f"depends on {metrics['deps']} crates that would need porting first")
    if metrics["extern_c"]:
        reasons.append("calls C through FFI, which Rattle takes on trust")
    src = metrics.get("src_lines", metrics["rs_lines"])
    if metrics["rs_lines"] and not src:
        reasons.append("no library source under src/")
    elif src > MAX_RS_LINES:
        reasons.append(f"{src} lines of library source is past the pilot's {MAX_RS_LINES}")
    if reasons:
        return {"status": "unverifiable", "severity": None, "reasons": reasons}
    return {"status": "ready", "severity": None,
            "reasons": [f"{metrics.get('src_lines', metrics['rs_lines'])} lines of library source, {metrics['unsafe']} unsafe, no required dependencies"
                        + (f" ({metrics['optional_deps']} optional)" if metrics.get("optional_deps") else "")]}
