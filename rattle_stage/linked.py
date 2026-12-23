"""Set up a crate together with the crates that it needs, so that Rattle proves them all.

Each crate becomes a Bazel package of its own, with its published source unchanged. Rattle refuses to prove a crate whose
dependency isn't proved, so a pass covers the whole group. Features are worked out as Cargo would: each crate gets the ones
that the crates above it ask for, and its default ones unless they all say otherwise.
"""
import re
import tomllib

from rattle_stage.workspace import NotPortable, build_module
from scanner.scan import read_archive

LINUX = {"unix", "panic = \"unwind\"", 'target_os = "linux"', 'target_arch = "x86_64"', 'target_family = "unix"', 'target_env = "gnu"',
         'target_pointer_width = "64"', 'target_endian = "little"', 'target_vendor = "unknown"', "debug_assertions",
         'target_has_atomic = "8"', 'target_has_atomic = "16"', 'target_has_atomic = "32"', 'target_has_atomic = "64"', 'target_has_atomic = "ptr"'}
LIBRARY = {"access", "alloc", "arena", "bump", "core", "global", "heap", "os", "std"}  # Rattle's own crates


def for_linux(target):
    """Whether a [target.X.dependencies] table counts on 64-bit Linux. X is a triple or a cfg(...)."""
    target = target.strip()
    if not target.startswith("cfg("):
        return target == "x86_64-unknown-linux-gnu"
    tokens = re.findall(r'\w+\s*=\s*"[^"]*"|\w+|[(),]', target[4:-1])

    def expression(i):
        word = tokens[i]
        if word in ("all", "any", "not") and i + 1 < len(tokens) and tokens[i + 1] == "(":
            values, i = [], i + 2
            while tokens[i] != ")":
                value, i = expression(i)
                values.append(value)
                i += tokens[i] == ","
            return {"all": all(values), "any": any(values), "not": not all(values)}[word], i + 1
        return re.sub(r"\s*=\s*", " = ", word) in LINUX, i + 1
    try:
        return expression(0)[0]
    except IndexError:
        raise NotPortable(f"can't read the condition {target}") from None


def needs(manifest):
    """{name in Cargo.toml: (package, version requirement, its table)} for what a normal build on 64-bit Linux always needs."""
    tables = [manifest.get("dependencies", {})] + [t.get("dependencies", {}) for k, t in manifest.get("target", {}).items() if for_linux(k)]
    out = {}
    for table in tables:
        for name, spec in table.items():
            spec = spec if isinstance(spec, dict) else {"version": spec}
            if not spec.get("optional"):
                out[name] = (spec.get("package", name), spec.get("version", "*"), spec)
    return out


def features_on(manifest, wanted):
    """(features to set, {needed crate: features asked of it}, features left out because they need an optional crate)"""
    table, required = manifest.get("features", {}), needs(manifest)
    every = [manifest.get("dependencies", {})] + [t.get("dependencies", {}) for t in manifest.get("target", {}).values()]
    optional = {n for t in every for n, s in t.items() if n not in required}
    on, asked, out, todo = set(), {}, set(), list(wanted)
    while todo:
        f = todo.pop()
        if f in on or f in out or "?/" in f and f.split("?/")[0] not in required:
            continue
        crate, slash, feature = f.replace("?/", "/").partition("/")
        if slash and crate in required:
            asked.setdefault(crate, set()).add(feature)
        elif slash or f.startswith("dep:"):
            if f.removeprefix("dep:") not in required:
                out.add(f)
        elif f in table:
            on.add(f)
            todo += table[f]
        elif f in optional:
            out.add(f)
        elif f != "default":
            raise NotPortable(f"has no feature {f}, which another crate asks for")
    return on, asked, out


def crate_name(manifest):
    lib = manifest.get("lib") if isinstance(manifest.get("lib"), dict) else {}
    return (lib.get("name") or manifest["package"]["name"]).replace("-", "_")


def build_linked(archives, root):
    """`archives` maps (crate, version) to its published archive, with one version of each crate. Returns ({path: bytes}, info)."""
    manifests = {}
    for (crate, version), data in archives.items():
        try:
            manifests[crate] = tomllib.loads(read_archive(data)[0]["Cargo.toml"].decode("utf-8"))
        except (KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            raise NotPortable(f"{crate} has no readable Cargo.toml") from None
    if len(manifests) != len(archives):
        raise NotPortable("needs two versions of one crate, which can't share a build in Rattle yet")
    versions = {c: v for c, v in archives}
    needed = {c: needs(m) for c, m in manifests.items()}

    order, open_ = [], []  # every crate after all that it needs

    def visit(crate):
        if crate in open_:
            raise NotPortable("its crates need each other in a circle")
        if crate not in order:
            open_.append(crate)
            for package, _, _ in needed[crate].values():
                if package not in manifests:
                    raise NotPortable(f"{crate} needs {package}, which the list doesn't give")
                visit(package)
            order.append(open_.pop())
    visit(root)

    names = {root: crate_name(manifests[root])}
    for crate in order:
        for name, (package, _, spec) in needed[crate].items():
            here = name.replace("-", "_") if "package" in spec else crate_name(manifests[package])
            if names.setdefault(package, here) != here:
                raise NotPortable(f"{package} goes by two names")
    if len(set(names.values())) != len(names) or LIBRARY & set(names.values()):
        raise NotPortable("two of its crates have the same name in Rattle")

    wanted, on, missing = {c: set() for c in order}, {}, {}
    wanted[root].add("default")
    for crate in reversed(order):  # each crate comes after all those that ask something of it
        on[crate], asked, missing[crate] = features_on(manifests[crate], wanted[crate])
        for name, (package, _, spec) in needed[crate].items():
            wanted[package] |= set(spec.get("features", [])) | asked.get(name, set())
            if spec.get("default-features", spec.get("default_features", True)):
                wanted[package].add("default")

    files, each = {}, {}
    for crate in order:
        links = {n: f"//job/deps/{names[p]}" for n, (p, _, _) in needed[crate].items()}
        try:
            part, info = build_module(archives[crate, versions[crate]], crate, versions[crate], links=links, features=on[crate], name=names[crate])
        except NotPortable as e:
            raise NotPortable(str(e) if crate == root else f"{crate} {versions[crate]}, which it needs, {e}") from None
        if crate == root and any(path.startswith("deps/") for path in part):
            raise NotPortable("has a deps folder of its own")
        files.update({("" if crate == root else f"deps/{names[crate]}/") + path: blob for path, blob in part.items()})
        each[crate] = info
    others = [{"crate": c, "version": versions[c], "features": each[c]["features"], "left_out": sorted(missing[c]),
               "workspace_sha256": each[c]["workspace_sha256"]} for c in order[:-1]]
    return files, {**each[root], "left_out": sorted(missing[root]), "with": others, "files": len(files),
                   "build_files": ["BUILD.bazel"] + [f"deps/{names[c]}/BUILD.bazel" for c in order[:-1]]}
