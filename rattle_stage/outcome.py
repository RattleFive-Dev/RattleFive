"""Read what `bazel build //:CRATE` said about a crate.

Rattle's docs say a passing build prints nothing about its proofs except any axioms, that open goals
are printed with what is known, and that some safe code gets "no proof can be generated yet". The
exact wording of real logs still has to be checked against a live build; until then every pattern
here is a reading of the docs, and anything unrecognised is reported as "error", never as verified.
"""
import re

UNSUPPORTED = re.compile(r"no proof can be generated yet|proof that doesn't check", re.I)
GOAL = re.compile(r"^\s{2,}goal\b.*$", re.M)
ERROR = re.compile(r"^(?:ERROR|error)\b.*$", re.M)
AXIOM = re.compile(r"^\s*(?:axiom|Axiom)s?\b.*$", re.M)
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
    errors = [e.strip() for e in ERROR.findall(log)][:50]
    axioms = [a.strip() for a in AXIOM.findall(log)]
    if exit_code == 0 and not COMPLETED.search(log):
        status = "error"  # a pass needs Bazel's own word that the target built
    elif exit_code == 0:
        status = "axioms" if axioms else "verified"
    elif UNSUPPORTED.search(log):
        status = "unsupported"
    elif goals:
        status = "open_goals"
    elif errors and any(DIALECT_REFUSAL.search(e) for e in errors):
        status = "refused"
    else:
        status = "error"
    return {"status": status, "goals": goals, "errors": errors, "axioms": axioms}
