"""Read a repository archive in memory and run the static rules over it.

The archive is streamed from bytes held in memory. No file is written to disk,
nothing is built, imported or executed, and symlinks are never followed.
"""
import io
import json
import posixpath
import re
import tarfile
import tomllib

from . import rules

MAX_TOTAL_BYTES = 80 * 1024 * 1024   # stop reading an archive past this many uncompressed bytes
MAX_FILE_BYTES = 1_500_000           # read at most this much of any one file
MAX_FILES = 6000
SNIPPET_LINES = 60


class ArchiveTooLarge(Exception):
    pass


def read_archive(data):
    """Return {path: bytes} for regular files, plus notes about skipped entries."""
    files, notes, total = {}, [], 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as tf:
        for member in tf:
            parts = member.name.split("/", 1)
            if len(parts) < 2 or not parts[1]:
                continue
            path = posixpath.normpath(parts[1])
            if path.startswith("..") or path.startswith("/"):
                notes.append(("unsafe_path", member.name))
                continue
            if member.issym() or member.islnk():
                notes.append(("link", path))
                continue
            if not member.isfile():
                continue
            if len(files) >= MAX_FILES:
                raise ArchiveTooLarge(f"more than {MAX_FILES} files")
            fh = tf.extractfile(member)
            if fh is None:
                continue
            blob = fh.read(MAX_FILE_BYTES)
            total += len(blob)
            if total > MAX_TOTAL_BYTES:
                raise ArchiveTooLarge(f"more than {MAX_TOTAL_BYTES // (1024 * 1024)} MB uncompressed")
            files[path] = blob
    return files, notes


def _text(blob):
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _load_toml(blob):
    t = _text(blob)
    if t is None:
        return None
    try:
        return tomllib.loads(t)
    except tomllib.TOMLDecodeError:
        return None


def _snippet(lines, hit_lines):
    if hit_lines:
        first = min(hit_lines)
        start = max(0, first - 12)
    else:
        start = 0
    end = min(len(lines), start + SNIPPET_LINES)
    out = []
    for i in range(start, end):
        out.append([i + 1, rules.redact(lines[i][:220])])
    return out


MOD_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", re.M)
PATH_ATTR_RE = re.compile(r"#\[path\s*=\s*\"([^\"]+)\"\]")
INCLUDE_RE = re.compile(r"include!\s*\(\s*\"([^\"]+)\"\s*\)")


def _follow_modules(files, build_time_files):
    """A build script can keep its real work in other files through `mod`,
    `#[path]` or `include!`. Mark every file it reaches as build-time code too."""
    todo = list(build_time_files)
    while todo:
        path = todo.pop()
        text = _text(files.get(path, b"")) or ""
        here = posixpath.dirname(path)
        stem = posixpath.splitext(posixpath.basename(path))[0]
        # build.rs, main.rs and mod.rs own their directory; foo.rs owns foo/
        sub_dir = here if stem in ("build", "main", "mod", "lib") else posixpath.join(here, stem)
        found = []
        for rel in PATH_ATTR_RE.findall(text) + INCLUDE_RE.findall(text):
            found.append(posixpath.normpath(posixpath.join(here, rel)))
        for name in MOD_RE.findall(text):
            found += [posixpath.join(sub_dir, f"{name}.rs"), posixpath.join(sub_dir, name, "mod.rs")]
        for f in found:
            if f in files and f not in build_time_files:
                build_time_files.add(f)
                todo.append(f)
    return build_time_files


def scan_archive(data, emit=lambda kind, payload: None):
    """Scan one repository archive. Returns a dict of findings and metrics."""
    files, notes = read_archive(data)
    findings = []

    def add(rule, title, severity, path, line=None, evidence="", context="code"):
        findings.append({
            "rule": rule, "title": title, "severity": severity, "path": path,
            "line": line, "evidence": rules.redact(evidence.strip())[:180], "context": context,
        })

    for kind, path in notes:
        if kind == "unsafe_path":
            add("archive_path", "Archive entry escapes the repository root", "high", path)

    # ---- crates, build scripts and proc macros (build-time code) ----
    manifests = {p: _load_toml(b) for p, b in files.items() if posixpath.basename(p) == "Cargo.toml"}
    build_time_files, build_time_dirs = set(), set()
    deps, dev_deps, build_deps, proc_macro, has_build_script = {}, {}, {}, False, False
    optional_deps, package_license = {}, None
    for mpath, man in manifests.items():
        root = posixpath.dirname(mpath)
        if man is None:
            add("manifest", "Cargo.toml does not parse", "low", mpath)
            continue
        pkg = man.get("package", {}) if isinstance(man.get("package"), dict) else {}
        if mpath == "Cargo.toml" and isinstance(pkg.get("license"), str):
            package_license = pkg["license"]
        build = pkg.get("build")
        candidates = []
        if isinstance(build, str):
            candidates.append(posixpath.normpath(posixpath.join(root, build)))
        elif build is not False:
            candidates.append(posixpath.normpath(posixpath.join(root, "build.rs")))
        for c in candidates:
            if c in files:
                build_time_files.add(c)
                has_build_script = True
        lib = man.get("lib", {})
        if isinstance(lib, dict) and (lib.get("proc-macro") or lib.get("proc_macro")):
            proc_macro = True
            build_time_dirs.add(posixpath.join(root, "src") if root else "src")
        tables = [man]
        targets = man.get("target", {})
        if isinstance(targets, dict):  # [target.'cfg(...)'.dependencies]
            tables += [t for t in targets.values() if isinstance(t, dict)]
        for tbl in tables:
            for table, store in (("dependencies", deps), ("dev-dependencies", dev_deps),
                                 ("build-dependencies", build_deps)):
                section = tbl.get(table, {})
                if isinstance(section, dict):
                    for name, spec in section.items():
                        if store is deps and isinstance(spec, dict) and spec.get("optional"):
                            optional_deps[name] = spec
                        else:
                            store[name] = spec

    _follow_modules(files, build_time_files)

    for name, spec in {**deps, **optional_deps, **build_deps}.items():
        real = spec.get("package", name) if isinstance(spec, dict) else name
        target = rules.typosquat_of(real)
        if target:
            add("typosquat", f"Dependency '{real}' is one edit away from '{target}'", "high", "Cargo.toml",
                evidence=f"{name} = ...")
        if isinstance(spec, dict) and "git" in spec:
            add("git_dep", f"Dependency '{name}' comes from a git URL, not crates.io", "medium",
                "Cargo.toml", evidence=str(spec.get("git")))
        if isinstance(spec, dict) and "registry" in spec:
            add("alt_registry", f"Dependency '{name}' comes from another registry", "medium",
                "Cargo.toml", evidence=str(spec.get("registry")))

    # ---- .cargo/config: runs programs whenever cargo builds ----
    for p, b in files.items():
        if re.fullmatch(r"(?:.*/)?\.cargo/config(?:\.toml)?", p):
            t = _text(b) or ""
            for i, line in enumerate(t.splitlines(), 1):
                s = line.strip()
                if re.match(r"(rustc-wrapper|rustc-workspace-wrapper|rustc)\s*=", s):
                    add("cargo_wrapper", "Cargo config swaps in another compiler program", "high", p, i, s, "build")
                elif re.match(r"(runner|linker)\s*=", s):
                    local = re.search(r"=\s*\[?\s*\"(\.{0,2}/|[A-Za-z0-9_-]+/)", s)
                    sev = "high" if local else "low"
                    add("cargo_runner", "Cargo config sets a runner or linker program", sev, p, i, s, "build")

    # ---- pattern rules over code ----
    rs_lines = src_lines = unsafe_count = extern_c = rs_files = 0
    lock_packages = []
    for path in sorted(files):
        blob = files[path]
        head = blob[:1024]
        kind = rules.executable_kind(head)
        if kind:
            referenced = any(posixpath.basename(path) in (_text(files[b]) or "") for b in build_time_files)
            add("binary", f"Committed {kind}", "high" if referenced else "medium", path,
                evidence=f"{len(blob)} bytes", context="build" if referenced else "code")
            continue
        if posixpath.basename(path) == "Cargo.lock":
            lock = _load_toml(blob) or {}
            for pkg in lock.get("package", []) if isinstance(lock.get("package"), list) else []:
                if isinstance(pkg, dict) and "name" in pkg and "version" in pkg:
                    lock_packages.append((pkg["name"], pkg["version"]))
            continue
        ext = posixpath.splitext(path)[1].lower()
        if ext not in rules.CODE_EXT:
            continue
        text = _text(blob)
        if text is None:
            continue
        lines = text.splitlines()
        build_ctx = path in build_time_files or any(path.startswith(d + "/") for d in build_time_dirs)
        ctx = "build" if build_ctx else "code"
        if ext == ".rs":
            rs_files += 1
            rs_lines += len(lines)
            parts = path.split("/")
            if "src" in parts and not {"tests", "benches", "examples", "fuzz", "test", "bench"} & set(parts):
                src_lines += len(lines)
            unsafe_count += len(re.findall(r"\bunsafe\b", text))
            extern_c += len(re.findall(r"extern\s+\"C\"\s*\{", text))

        hits, seen = [], set()
        for i, line in enumerate(lines, 1):
            if len(line) > 4000:
                line = line[:4000]
            stripped = line.lstrip()
            if ext == ".rs" and stripped.startswith("//"):
                continue
            for rid, title, rx, sev_build, sev_else in rules.PATTERNS:
                sev = sev_build if build_ctx else sev_else
                if sev is None or (rid, path) in seen:
                    continue
                if rx.search(line):
                    seen.add((rid, path))
                    add(rid, title, sev, path, i, line, ctx)
                    hits.append(i)
            for rx, label in ((rules.B64_BLOB, "base64"), (rules.HEX_ESC_BLOB, "escaped bytes"),
                              (rules.BYTE_ARRAY_BLOB, "byte array")):
                m = rx.search(line)
                if m and ("blob", path) not in seen:
                    if label == "base64" and rules.entropy(m.group(0)) < 5.0:
                        continue
                    seen.add(("blob", path))
                    add("blob", f"Large encoded blob ({label}, {len(m.group(0))} chars)",
                        "high" if build_ctx else "medium", path, i, m.group(0)[:60], ctx)
                    hits.append(i)

        file_findings = [f for f in findings if f["path"] == path]
        emit("file", {
            "path": path, "lines": len(lines), "context": ctx,
            "snippet": _snippet(lines, hits), "hits": sorted(set(hits)),
            "findings": [{"severity": f["severity"], "title": f["title"], "line": f["line"]} for f in file_findings],
        })

    metrics = {
        "files": len(files), "rs_files": rs_files, "rs_lines": rs_lines, "src_lines": src_lines,
        "unsafe": unsafe_count, "extern_c": extern_c, "crates": len(manifests),
        "deps": len(deps), "optional_deps": len(optional_deps), "dev_deps": len(dev_deps),
        "build_deps": len(build_deps), "license": package_license,
        "build_script": has_build_script, "proc_macro": proc_macro,
    }
    vcs = {}
    info = _text(files.get(".cargo_vcs_info.json", b"")) or ""
    if info:
        try:
            raw = json.loads(info)
            vcs = {"sha": str((raw.get("git") or {}).get("sha1") or "")[:40], "path": str(raw.get("path_in_vcs") or "")}
        except ValueError:
            pass
    return {"findings": findings, "metrics": metrics, "lock_packages": lock_packages, "vcs": vcs}
