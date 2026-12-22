"""Read what `bazel build //:CRATE` said about a crate.

Rattle's docs say a passing build prints nothing about its proofs except any axioms, that open goals
are printed with what is known, and that some safe code gets "no proof can be generated yet". The
patterns for a pass and for refused code are checked against real logs of 22 December 2026 (adler2, itoa
and rand_core). Open goals and axioms are still a reading of the docs. Anything unrecognised is
reported as "error", never as verified.
"""
import re

UNSUPPORTED = re.compile(r"no proof can be generated yet|proof that doesn't check", re.I)
GOAL = re.compile(r"^\s{2,}goal\b.*$", re.M)
ERROR = re.compile(r"^(?:ERROR|error)\b.*$", re.M)
AXIOM = re.compile(r"^\s*(?:axiom|Axiom)s?\b.*$", re.M)
COMPILER_ERROR = re.compile(r"^error: .*$", re.M)          # Rattle's own; Bazel's say ERROR
REFUSED_COUNT = re.compile(r"^found \d+ errors?$", re.M)  # how Rattle ends a list of its errors
COMPLETED = re.compile(r"^INFO: Build completed successfully", re.M)
DIALECT_REFUSAL =re.compile(r"\b(?:is refused|isn't supported|not supported|can't be)\b", re.I)


def read(exit_code, log):
    """Return {"status", "goals", "errors", "axioms"}.

    status is one of:
      verified     exit 0 and no axioms printed
      axioms       exit 0, but the build printed axioms (not verified: R1 allows none)
      open_goals   proofs left goals open
      unsupported  the compiler can't generate a proof for some code yet
      refused      the dialect or the front end refused the code
      error        anything else, including a log this reader doesn't recognise
    """
    goals = [g.strip() for g in GOAL.findall(log)][:200]
    errors = list(dict.fromkeys(e.strip() for e in COMPILER_ERROR.findall(log) or ERROR.findall(log)))[:50]
    axioms = [a.strip() for a in AXIOM.findall(log)]
    if exit_code == 0 and not COMPLETED.search(log):
        status = "error"  # a pass needs Bazel's own word that the target built
    elif exit_code == 0:
        status = "axioms" if axioms else "verified"
    elif UNSUPPORTED.search(log):
        status = "unsupported"
    elif goals:
        status = "open_goals"
    elif COMPILER_ERROR.search(log) and REFUSED_COUNT.search(log):
        status = "refused"
    elif errors and any(DIALECT_REFUSAL.search(e) for e in errors):
        status = "refused"
    else:
        status = "error"
    return {"status": status, "goals": goals, "errors": errors, "axioms": axioms}
