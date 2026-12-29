"""Turn a published crate into a Bazel module that Rattle can check (rung R1: safe as written).

The crate's own `.rs` files go in unchanged, as Rattle's Rust dialect. Every build file is written
here: nothing from the crate's Cargo or build setup is used, and the BUILD file never carries
`proved = False`, `unproved` or `axioms`, so a passing build is a real verdict.

Formats follow rattle/docs/GUIDE.md, rattle/tests/dialect/README.md, rattle/tests/outside and
rattle/bazel/rules.bzl at Rattle's first release.
"""
import hashlib
import json
import posixpath
import re
import tomllib

from scanner.scan import read_archive

EDITIONS = {"2015", "2018", "2021", "2024"}
INCLUDE_STR_RE = re.compile(r"include_str!\s*\(\s*\"([^\"]+)\"\s*\)")
INCLUDE_BYTES_RE = re.compile(r"include_bytes!\s*\(")
CARGO_VAR_RE = re.compile(r"\bCARGO_[A-Z_]+\b")
FORBIDDEN_IN_BUILD = ("proved", "unproved", "axioms")


class NotPortable(Exception):
    """The crate can't be set up for R1; the message says why."""


def bazel_name(crate):
    name = re.sub(r"[^A-Za-z0-9_]", "_", crate)
    return name if not name[0].isdigit() else "c_" + name


def default_features(manifest, optional_deps):
    """Resolve `default` to plain feature names, dropping any that turn on an optional dependency,
    since R1 builds the crate with no dependencies at all. `dep?/feature` turns nothing on by itself, so it is passed over."""
    table = manifest.get("features", {}) if isinstance(manifest.get("features"), dict) else {}
    out, todo, seen = [], list(table.get("default", [])), set()
    while todo:
        f = todo.pop(0)
        if f in seen:
            continue
        seen.add(f)
        if f.startswith("dep:") or "/" in f or f in optional_deps:
            continue  # needs a dependency
        if f not in table:
            continue  # an implicit feature of an optional dependency
        names = [x for x in table[f] if "?/" not in x]
        if any(x.startswith("dep:") or "/" in x or x in optional_deps for x in names):
            continue  # this feature pulls in a dependency
        out.append(f)
        todo.extend(names)
    return sorted(out)


def cargo_env(pkg, lib, texts):
    """What Cargo would tell the crate about itself through `env!`, for the variables that its source names."""
    word = lambda k: pkg[k] if isinstance(pkg.get(k), str) else ""
    version = word("version")
    numbers, _, pre = version.partition("+")[0].partition("-")
    major, minor, patch = (numbers.split(".") + ["", "", ""])[:3]
    authors = pkg.get("authors") if isinstance(pkg.get("authors"), list) else []
    known = {"CARGO_PKG_NAME": word("name"), "CARGO_PKG_VERSION": version, "CARGO_PKG_VERSION_MAJOR": major,
             "CARGO_PKG_VERSION_MINOR": minor, "CARGO_PKG_VERSION_PATCH": patch, "CARGO_PKG_VERSION_PRE": pre,
             "CARGO_PKG_AUTHORS": ":".join(str(a) for a in authors), "CARGO_PKG_DESCRIPTION": word("description"),
             "CARGO_PKG_HOMEPAGE": word("homepage"), "CARGO_PKG_REPOSITORY": word("repository"),
             "CARGO_PKG_LICENSE": word("license"), "CARGO_PKG_LICENSE_FILE": word("license-file"),
             "CARGO_PKG_RUST_VERSION": word("rust-version"), "CARGO_PKG_README": word("readme"),
             "CARGO_CRATE_NAME": lib.get("name") if isinstance(lib.get("name"), str) else word("name").replace("-", "_"),
             "CARGO_MANIFEST_DIR": "/crate"}  # with Cargo it is wherever the crate was unpacked
    named = {v for text in texts for v in CARGO_VAR_RE.findall(text)}
    env = {k: v for k, v in sorted(known.items()) if k in named}
    if any(ord(c) < 32 and c != "\n" for v in env.values() for c in v):
        raise NotPortable("its Cargo.toml has control characters in a field that the code reads")
    return env


def _starlark_list(items):
    return "[" + ", ".join(json.dumps(i) for i in items) + "]"


def build_module(crate_archive, crate, version, layout="inside", rattle_path="/opt/rattle-src/rattle", links=None, features=None, name=None, test_links=()):
    """Return ({path: bytes}, info) that check the crate at R1.

    layout "inside": a package to place in Rattle's own workspace (the way Rattle's examples build), checked
    as //r5job:TARGET. layout "outside": a Bazel module of its own that names Rattle with local_path_override.
    linked.py sets up crates that need others: `links` maps each one's name in Cargo.toml to its Bazel label, and it
    gives the features and the target's name too, and in `test_links` the labels of what only the crate's tests name.
    """
    if layout not in ("inside", "outside"):
        raise ValueError(layout)
    rules = "//bazel:rules.bzl" if layout == "inside" else "@rattle//bazel:rules.bzl"
    std = "//library/std" if layout == "inside" else "@rattle//library/std"
    files, _ = read_archive(crate_archive)
    try:
        manifest = tomllib.loads(files["Cargo.toml"].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise NotPortable("no readable Cargo.toml") from None

    pkg = manifest.get("package", {})
    edition = str(pkg.get("edition", "2015"))
    if edition not in EDITIONS:
        raise NotPortable(f"edition {edition} is not one Rattle accepts")

    lib = manifest.get("lib", {}) if isinstance(manifest.get("lib"), dict) else {}
    if lib.get("proc-macro") or lib.get("proc_macro"):
        raise NotPortable("proc-macro crates can't be built: Rattle has no procedural macros")
    root = posixpath.normpath(lib.get("path", "src/lib.rs"))
    if root not in files:
        raise NotPortable(f"no library root at {root}")
    if not root.startswith("src/"):
        raise NotPortable(f"library root {root} is outside src/")

    deps = manifest.get("dependencies", {}) if isinstance(manifest.get("dependencies"), dict) else {}
    required = [n for n, s in deps.items() if not (isinstance(s, dict) and s.get("optional"))]
    required = [n for n in required if n not in (links or {})]
    if required:
        raise NotPortable(f"has required dependencies: {', '.join(sorted(required))}")
    optional = {n for n, s in deps.items() if isinstance(s, dict) and s.get("optional")}

    out = {}
    extra_srcs = []
    for path, blob in files.items():
        if not path.startswith("src/"):
            continue
        out[path] = blob
        if path.endswith(".rs"):
            text = blob.decode("utf-8", errors="replace")
            if INCLUDE_BYTES_RE.search(text):
                raise NotPortable(f"{path} uses include_bytes!, which Rattle doesn't have")
            for rel in INCLUDE_STR_RE.findall(text):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), rel))
                if target.startswith(".."):
                    raise NotPortable(f"{path} includes {rel}, outside the crate")
                if target not in files:
                    raise NotPortable(f"{path} includes {rel}, which the published crate lacks")
                if not target.startswith("src/"):
                    out[target] = files[target]
                    extra_srcs.append(target)

    env = cargo_env(pkg, lib, [b.decode("utf-8", errors="replace") for p, b in out.items() if p.endswith(".rs")])
    name = name or bazel_name(crate)
    features = default_features(manifest, optional) if features is None else sorted(features)
    build = [
        "# Written by Rattle 5. Nothing here comes from the crate's own build files.",
        f'load({json.dumps(rules)}, "rattle_library")',
        "",
        "rattle_library(",
        f"    name = {json.dumps(name)},",
        f'    deps = {_starlark_list([std] + sorted((links or {}).values()))},',
        f"    crate_edition = {json.dumps(edition)},",
        f"    crate_features = {_starlark_list(features)},",
        "    const_eval = True,",  # the guide asks for it where a constant or static calls into the library
    ]
    if test_links:
        build.append(f"    test_deps = {_starlark_list(sorted(test_links))},")
    if env:
        build.append(f"    crate_env = {json.dumps(env, ensure_ascii=False)},")
    if root != "src/lib.rs":
        build.append(f"    root = {json.dumps(root)},")
    if extra_srcs:
        build.append(f'    srcs = glob(["src/**"]) + {_starlark_list(sorted(set(extra_srcs)))},')
    build.append(")")
    build_text = "\n".join(build) + "\n"
    check_build_file(build_text)

    out["BUILD.bazel"] = build_text.encode()
    if layout == "outside":
        out["MODULE.bazel"] = (
            'module(name = "r5_job")\n\n'
            'bazel_dep(name = "rattle")\n'
            f'local_path_override(module_name = "rattle", path = {json.dumps(rattle_path)})\n'
        ).encode()
        out[".bazelversion"] = b"9.3.1\n"
        out[".bazelrc"] = b"build --incompatible_strict_action_env\nbuild --sandbox_default_allow_network=false\n"

    digest = hashlib.sha256()
    for path in sorted(out):
        digest.update(path.encode() + b"\0" + hashlib.sha256(out[path]).digest())
    info = {"crate": crate, "version": version, "target": name, "layout": layout, "edition": edition,
            "features": features, "env": env, "root": root, "files": len(out), "workspace_sha256": digest.hexdigest()}
    return out, info


def check_build_file(text):
    """Refuse any BUILD file that could turn off proofs."""
    for word in FORBIDDEN_IN_BUILD:
        if re.search(rf"\b{word}\s*=", text):
            raise ValueError(f"BUILD file sets {word}, which would make the verdict meaningless")
