# SPDX-License-Identifier: Apache-2.0
"""Has a built Rattle compiler check many crates from crates.io, one after another.

    python3 compiler/batch.py COMPILER LIST.jsonl SHARD SHARDS FOLDER [--prepare-only]

Each line of LIST names a crate, a version and the SHA-256 that crates.io publishes. A crate's source goes in unchanged,
with a build file that Rattle 5 writes. Bazel compiles and proves it; nothing here runs any of its code. Results go to
FOLDER/results.jsonl as they come, with each crate's whole log in FOLDER/logs. Rattle's own example is built first: if
that fails, the setup is wrong and no crate has been judged.
"""
import hashlib, json, os, pathlib, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from rattle_stage import linked, outcome, repair, workspace  # noqa: E402
from scanner.sources import CratesIO  # noqa: E402

COMMIT = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
KNOWN = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
PER_CRATE = 30 * 60       # seconds, unless the list gives a crate its own limit; after that it is left without an answer
STOP_AFTER = 4 * 3600     # no new crate is started after this
sha = lambda b: hashlib.sha256(b).hexdigest()


def unsafe_path(files, ours=("BUILD.bazel",)):
    """A path that could leave the package's folder or bring the crate's own build files to Bazel, if there is one.
    `ours` has the build files that Rattle 5 wrote."""
    for path in files:
        parts = path.split("/")
        build = parts[-1].upper().startswith(("BUILD", "WORKSPACE", "MODULE")) and "." + parts[-1].rpartition(".")[2] != ".rs"
        if path not in ours and (build or path.lower().endswith((".bzl", ".bazel", ".bazelrc")) or "\\" in path
                                      or any(x in ("", ".", "..") for x in parts)):
            return path


def fetch(row):
    """The crate's Bazel package, or why it can't be set up. Every download has to match crates.io's hash.
    A row's `with` lists the other crates that it needs, down to the last one, and then all of them are set up together.
    A row with `repaired` is about a copy with rattle_stage/repair.py's edits, never about the crate as published."""
    archives = {}
    for part in [row] + row.get("with", []):
        for wait in (2, 8, None):
            try:
                data = archives[part["crate"], part["version"]] = CratesIO.download(None, part["crate"], part["version"])
                break
            except OSError as e:
                if wait is None:
                    return row, None, {"status": "error", "errors": [f"download failed: {e}"[:200]]}
                time.sleep(wait)
        if sha(data) != part["sha256"]:
            return row, None, {"status": "error", "errors": ["the download's SHA-256 is not the one crates.io publishes"]}
    try:
        copy = {}
        if row.get("repaired"):
            data, copy = repair.copy(archives[row["crate"], row["version"]], row["crate"], row["version"])
            if not data:
                return row, None, {"status": "not_portable", "errors": ["the edits change nothing in it"]}
        if "with" in row:
            package = linked.build_linked(archives, row["crate"])
        else:
            package = workspace.build_module(data, row["crate"], row["version"], layout="inside")
        package[1].update(copy)
        bad = unsafe_path(package[0], package[1].get("build_files", ("BUILD.bazel",)))
        return (row, None, {"status": "not_portable", "errors": [f"has a file that Rattle 5 won't unpack: {bad}"[:200]]}) if bad else (row, package, None)
    except workspace.NotPortable as e:
        return row, None, {"status": "not_portable", "errors": [str(e)]}


def bazel(src, target, limit):
    """Build one target. Returns (exit code, log, seconds)."""
    start = time.time()
    p = subprocess.Popen(["bazel", "build", "--color=no", "--curses=no", "--show_progress_rate_limit=60", target], cwd=src,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        text, code = p.communicate(timeout=limit)[0], p.returncode
    except subprocess.TimeoutExpired:
        p.terminate()  # Bazel cancels the build and keeps its server
        try:
            text = p.communicate(timeout=60)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            text = p.communicate()[0]
        code, text = 124, text + f"\nRattle 5 stopped this check after {limit} seconds\n".encode()
    return code, text.decode("utf-8", "replace"), round(time.time() - start, 1)


def checkout(compiler, work):
    src = work / "rattle-src"
    if not (src / ".git").is_dir():
        git = lambda *a: subprocess.run(["git", "-C", str(src), *a], check=True)
        subprocess.run(["git", "init", "-q", str(src)], check=True)
        git("remote", "add", "origin", "https://github.com/anthropics/rattle")
        git("fetch", "-q", "--depth", "1", "origin", COMMIT)
        git("checkout", "-q", "--detach", "FETCH_HEAD")
    (src / "rattle/build").mkdir(exist_ok=True)
    shutil.copy(compiler, src / "rattle/build/rattle")
    os.chmod(src / "rattle/build/rattle", 0o755)
    return src / "rattle"


def main(compiler, listing, shard, shards, folder, *flags):
    work = pathlib.Path(folder).resolve()
    (work / "logs").mkdir(parents=True, exist_ok=True)
    rows = [json.loads(line) for line in open(listing, encoding="utf-8")][int(shard)::int(shards)]
    prepare_only = "--prepare-only" in flags
    if not prepare_only:
        got = sha(pathlib.Path(compiler).read_bytes())
        print("compiler", got, flush=True)
        if got != KNOWN:
            sys.exit(f"this is not the compiler that other builds of {COMMIT} report, {KNOWN}")
    with ThreadPoolExecutor(4) as pool:
        ready = list(pool.map(fetch, rows))
    print(f"{sum(p is not None for _, p, _ in ready)} of {len(rows)} crates set up", flush=True)
    if prepare_only:
        for row, _, problem in ready:
            if problem:
                print(row["crate"], row["version"], problem)
        return

    src, began = checkout(compiler, work), time.time()
    code, text, seconds = bazel(src, "//tests/programs/cat", 90 * 60)
    (work / "logs/_setup.log").write_text(text, encoding="utf-8")
    print(f"Rattle's own example: exit {code} in {seconds}s", flush=True)
    if code:
        print(text[-6000:])
        sys.exit("setup failed: no crate was judged")
    tally, job = {}, src / "job"
    with open(work / "results.jsonl", "w", encoding="utf-8") as out:
        for row, package, problem in ready:
            if time.time() - began > STOP_AFTER:
                print("out of time: the rest have no answer", flush=True)
                break
            result, seconds, info = problem, 0, {}
            if package:
                files, info = package
                shutil.rmtree(job, ignore_errors=True)
                for path, blob in files.items():
                    dest = job / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(blob)
                code, text, seconds = bazel(src, "//job:" + info["target"], row.get("limit", PER_CRATE))
                (work / f"logs/{row['crate']}-{row['version']}{row.get('tag', '')}.log").write_text(text, encoding="utf-8")
                result = outcome.read(code, text)
            report = {**row, "status": result["status"], "goals": result.get("goals", [])[:20], "errors": result["errors"][:20],
                      "axioms": result.get("axioms", [])[:20], "features": info.get("features", []), "env": info.get("env", {}), "seconds": seconds,
                      "workspace_sha256": info.get("workspace_sha256", ""), "rattle_commit": COMMIT}
            report.update({k: info[k] for k in ("repaired_sha256", "patch_sha256", "rules") if k in info})
            if "with" in info:
                report.update({"with": info["with"], "left_out": info["left_out"], "tests_lack": info["tests_lack"]})
            out.write(json.dumps(report) + "\n")
            out.flush()
            tally[report["status"]] = tally.get(report["status"], 0) + 1
            print(f"{report['status']:<13}{row['crate']} {row['version']}  {seconds}s  {(result['errors'] or [''])[0][:140]}", flush=True)
    print("TOTAL", json.dumps(tally), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
