# SPDX-License-Identifier: Apache-2.0
"""Research jobs: small pieces of work with a role, fixed inputs, a time limit and a record of what came out.

    python -m research.jobs add --db PATH ROLE '{"name": ...}' [--seconds N]
    python -m research.jobs run --db PATH [--network] [--most N]
    python -m research.jobs cancel --db PATH ID
    python -m research.jobs list --db PATH
    python -m research.jobs notebook --db PATH OUT.json          what may be shown to everybody

There are five roles. What does the work here is ordinary code on this machine, without any AI model, so one role has nobody to fill it yet:

    atlas       finds every result that we have for a release, and says if they were about the same files
    euclid      proposes what a package should be proved to do. Not available
    davinci     proposes an edited copy of a crate that we've been given. It only ever proposes
    socrates    has Quixote or Hail try a release again and compares the answer with the one we published
    mnemosyne   writes the monthly report and the yearly list of files

Nobody vouches for their own work. The word `checked` can only come from socrates, and there it's the answer of the two programs, not an opinion.
Socrates runs on our machines, so that's us repeating ourselves and not a check by someone else. The notebook says so.
A package's code is never run. A job has no network unless its role needs it and `--network` allows it.
"""
import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent.parent
BACKEND = "ordinary code on our machine, no AI model"
ROLES = {"atlas": "done", "euclid": None, "davinci": "proposed", "socrates": "checked", "mnemosyne": "written"}     # how a job that worked out ends
NETWORK = {"socrates"}
TRIES, LEASE, BEAT, OUTPUT = 3, 90, 20, 1 << 20
OVER = ("done", "proposed", "checked", "written", "failed", "cancelled", "unavailable")
WHY = {"time": "It ran out of time.", "broke": "The program stopped before it had an answer.", "large": "It wrote more than we keep.", "refused": "These inputs can't be used.",
       "nobody": "There's nothing here yet that can do this.", "network": "It needs the network, which wasn't allowed.", "tries": f"It was started {TRIES} times and never finished."}
NAME, VERSION = r"@?[A-Za-z0-9][A-Za-z0-9._/~-]{0,213}", r"[0-9A-Za-z][0-9A-Za-z.+!_-]{0,99}"
INPUTS = {"atlas": {"kind": "rattle|linked|repaired|quixote|hail", "name": NAME, "version": VERSION}, "euclid": {"name": NAME, "version": VERSION},
          "davinci": {"crate": r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", "version": VERSION, "sha256": "[0-9a-f]{64}"}, "socrates": {"tool": "quixote|hail", "name": NAME, "version": VERSION}, "mnemosyne": {"when": r"20\d\d(-(0[1-9]|1[0-2]))?"}}
TABLE = """CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, role TEXT NOT NULL, inputs TEXT NOT NULL, seconds INTEGER NOT NULL, status TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0,
  lease REAL, beat REAL, holder TEXT, artifact TEXT, reason TEXT, spent REAL NOT NULL DEFAULT 0, backend TEXT, made REAL NOT NULL, ended REAL)"""


class Refused(Exception):
    pass


def checked_inputs(role, inputs):
    """The inputs, if they're exactly what the role takes. Nothing else ever reaches a job."""
    want = INPUTS.get(role)
    if want is None or not isinstance(inputs, dict) or set(inputs) != set(want):
        raise Refused(WHY["refused"])
    if not all(isinstance(v, str) and re.fullmatch(want[k], v) and ".." not in v for k, v in inputs.items()):
        raise Refused(WHY["refused"])
    return inputs


# ---------- the work itself. Each runs in a process of its own ----------

def atlas(i, root=HERE):
    from history import counts
    found = []
    for pattern in counts.KINDS[i["kind"]][1]:
        for file in sorted(root.glob(pattern)):
            for line in file.read_text("utf-8").splitlines():
                r = json.loads(line)
                if (r.get("crate") or r.get("name")) == i["name"] and r.get("version") == i["version"]:
                    found.append({"file": file.relative_to(root).as_posix(), "sha256": r.get("sha256"), "result": r.get("group") or ("proved" if r.get("proved") else "not proved")})
    return {"found": found, "same_files": len({f["sha256"] for f in found}) <= 1}


def davinci(i, folder=None):
    folder = folder or os.environ.get("RATTLE5_ARCHIVES")
    if not folder:
        raise Refused(WHY["refused"])
    data = (pathlib.Path(folder) / f"{i['crate']}-{i['version']}.crate").read_bytes()
    if hashlib.sha256(data).hexdigest() != i["sha256"]:
        raise Refused(WHY["refused"])
    from rattle_stage import repair
    _, what = repair.copy(data, i["crate"], i["version"])
    return {**what, "original_sha256": i["sha256"], "note": "A proposal. Rattle hasn't seen it, and nobody has compared how it behaves."}


def socrates(i):
    from nightly import reach
    from review.again import LANGUAGE, compare, recorded
    old, file = recorded(i["tool"], i["name"], i["version"])
    if not old:
        raise Refused(WHY["refused"])
    sys.path[:0] = [str(HERE / "quixote"), str(HERE / "hail")]
    new = getattr(reach, LANGUAGE[i["tool"]])(i["name"], i["version"])
    if new.get("tried") is False:
        raise RuntimeError("no answer")
    off = compare(old, new)
    return {"published": f"{i['tool']}/results/{file}", "proved": new["proved"], "prover": new["prover"], "checker": new["checker"], "sha256": new.get("sha256"), "same": not off, "differs": sorted(off), "by_someone_else": False}


def mnemosyne(i):
    from research import report
    return {"month": i["when"], "text": report.month(i["when"])} if "-" in i["when"] else report.year(i["when"])


# ---------- the list of jobs ----------

class Jobs:
    def __init__(self, path, clock=time.time, can=None):
        self.path, self.clock = str(path), clock
        self.can = can if can is not None else {"atlas", "socrates", "mnemosyne"} | ({"davinci"} if os.environ.get("RATTLE5_ARCHIVES") else set())
        with self._db() as db:
            db.execute(TABLE)

    @contextlib.contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def add(self, role, inputs, seconds=300):
        """The job's id. The same role and inputs always give the same job, so asking twice doesn't do the work twice."""
        if role not in ROLES or not 1 <= seconds <= 3600:
            raise Refused(WHY["refused"])
        text = json.dumps(checked_inputs(role, inputs), sort_keys=True)
        if role == "mnemosyne" and inputs["when"] >= time.strftime("%Y-%m-%d", time.gmtime(self.clock()))[:len(inputs["when"])]:
            raise Refused("That isn't over yet.")            # the same job always gives the same report, so its results have to be final
        key = hashlib.sha256(f"{role} {text}".encode()).hexdigest()[:20]
        ok = role in self.can and ROLES[role]
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO jobs (id, role, inputs, seconds, status, reason, backend, made, ended) VALUES (?,?,?,?,?,?,?,?,?)",
                       (key, role, text, seconds, "waiting" if ok else "unavailable", None if ok else WHY["nobody"], BACKEND if ok else None, self.clock(), None if ok else self.clock()))
        return key

    def take(self, holder, network=False):
        """The next job, or None. One whose holder went quiet is taken over, until it has been started three times."""
        now = self.clock()
        with self._db() as db:
            db.execute("UPDATE jobs SET status='failed', reason=?, ended=?, holder=NULL WHERE status='running' AND lease<? AND tries>=?", (WHY["tries"], now, now, TRIES))
            away = () if network else tuple(NETWORK)
            r = db.execute(f"SELECT * FROM jobs WHERE (status='waiting' OR status='running' AND lease<?) AND role NOT IN ({','.join('?' * len(away))}) ORDER BY made, id LIMIT 1", (now, *away)).fetchone()
            if not r:
                return None
            db.execute("UPDATE jobs SET status='running', holder=?, lease=?, beat=?, tries=tries+1 WHERE id=?", (holder, now + LEASE, now, r["id"]))
            return {**dict(r), "inputs": json.loads(r["inputs"]), "tries": r["tries"] + 1}

    def beat(self, job, holder):
        """Still at it. False means stop: it was cancelled, or someone else has it now."""
        now = self.clock()
        with self._db() as db:
            return db.execute("UPDATE jobs SET beat=?, lease=? WHERE id=? AND holder=? AND status='running'", (now, now + LEASE, job, holder)).rowcount == 1

    def end(self, job, holder, artifact=None, why=None, spent=0.0):
        """Writes down what came out. The ending follows from the role: a job can't choose the word for its own result."""
        now = self.clock()
        with self._db() as db:
            r = db.execute("SELECT role, tries FROM jobs WHERE id=? AND holder=? AND status='running'", (job, holder)).fetchone()
            if not r:
                return False
            again = why == "broke" and r["tries"] < TRIES
            status = ROLES[r["role"]] if artifact is not None else "waiting" if again else "failed"
            db.execute("UPDATE jobs SET status=?, artifact=?, reason=?, spent=spent+?, holder=NULL, lease=NULL, ended=? WHERE id=?",
                       (status, json.dumps(artifact) if artifact is not None else None, WHY[why] if why else None, spent, None if again else now, job))
            return True

    def cancel(self, job):
        with self._db() as db:
            return db.execute(f"UPDATE jobs SET status='cancelled', holder=NULL, lease=NULL, ended=? WHERE id=? AND status NOT IN ({','.join('?' * len(OVER))})", (self.clock(), job, *OVER)).rowcount == 1

    def all(self):
        with self._db() as db:
            return [{**dict(r), "inputs": json.loads(r["inputs"]), "artifact": json.loads(r["artifact"]) if r["artifact"] else None} for r in db.execute("SELECT * FROM jobs ORDER BY made, id")]

    def notebook(self):
        """What everybody may see. Every reason is one of our own sentences, so nothing that a program printed gets in."""
        day = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t)) if t else None
        rows = [{"id": r["id"], "role": r["role"], "inputs": r["inputs"], "status": r["status"], "artifact": r["artifact"], "reason": r["reason"], "tries": r["tries"], "seconds": round(r["spent"], 1), "day": day(r["ended"] or r["made"])} for r in self.all()]
        return {"backend": BACKEND, "roles": {role: bool(ROLES[role]) and role in self.can for role in ROLES}, "jobs": rows}


def limits():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))


def stop(p):
    os.killpg(p.pid, signal.SIGKILL) if os.name == "posix" else p.kill()


def work(jobs, job, holder, command=None):
    """Runs one job in a process of its own, with no secrets in its surroundings, and writes down what came out."""
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "RATTLE5_ARCHIVES")}
    start, more = time.monotonic(), {"start_new_session": True, "preexec_fn": limits} if os.name == "posix" else {}
    p = subprocess.Popen(command or [sys.executable, "-B", "-m", "research.jobs", "one", job["role"]], cwd=HERE, env={**keep, "PYTHONIOENCODING": "utf-8"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **more)
    over, said, why = threading.Event(), [], []

    def watch():
        while not over.wait(min(BEAT, max(.05, job["seconds"] - (time.monotonic() - start)))):
            late = time.monotonic() - start >= job["seconds"]
            if late or not jobs.beat(job["id"], holder):
                why.append("time" if late else "gone")
                return stop(p)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        with contextlib.suppress(OSError):
            p.stdin.write(json.dumps(job["inputs"]).encode())
            p.stdin.close()
        said = p.stdout.read(OUTPUT + 1)
        if len(said) > OUTPUT:
            why.append("large")
            stop(p)
        p.wait()
    finally:
        over.set()
        t.join()
        p.stdout.close()
    spent, artifact = time.monotonic() - start, None
    if not why:
        try:
            artifact = json.loads(said) if p.returncode == 0 else None
        except ValueError:
            pass
        if not isinstance(artifact, dict):
            artifact = None
            why.append("refused" if p.returncode == 4 else "broke")
    if "gone" in why:
        return None
    jobs.end(job["id"], holder, artifact, why[0] if why else None, spent)
    return artifact


def main(args=None):
    a = argparse.ArgumentParser(prog="python -m research.jobs")
    s = a.add_subparsers(dest="do", required=True)
    for name in ("add", "run", "cancel", "list", "notebook"):
        p = s.add_parser(name)
        p.add_argument("--db", required=True)
        if name == "add":
            p.add_argument("role", choices=list(ROLES))
            p.add_argument("inputs")
            p.add_argument("--seconds", type=int, default=300)
        if name == "run":
            p.add_argument("--network", action="store_true")
            p.add_argument("--most", type=int, default=20)
        if name in ("cancel", "notebook"):
            p.add_argument("what")
    o = a.parse_args(args)
    jobs = Jobs(o.db)
    if o.do == "add":
        print(jobs.add(o.role, json.loads(o.inputs), o.seconds))
    elif o.do == "run":
        holder = f"{os.getpid()}-{time.time_ns()}"
        for _ in range(o.most):
            job = jobs.take(holder, o.network)
            if not job:
                break
            work(jobs, job, holder)
    elif o.do == "cancel":
        print("cancelled" if jobs.cancel(o.what) else "there was nothing to cancel")
    elif o.do == "notebook":
        pathlib.Path(o.what).write_text(json.dumps(jobs.notebook(), indent=1) + "\n", encoding="utf-8", newline="\n")
    for r in jobs.all() if o.do in ("run", "list") else ():
        print(r["id"], r["role"], r["status"], json.dumps(r["inputs"]), r["reason"] or "")


if __name__ == "__main__":
    if sys.argv[1:2] == ["one"]:
        try:
            print(json.dumps({"atlas": atlas, "davinci": davinci, "socrates": socrates, "mnemosyne": mnemosyne}[sys.argv[2]](checked_inputs(sys.argv[2], json.load(sys.stdin)))))
        except (Refused, FileNotFoundError):
            sys.exit(4)
    else:
        main()
