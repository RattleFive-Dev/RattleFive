"""Set up a crate together with the crates that it needs, so that Rattle proves them all.

Each crate becomes a Bazel package of its own, with its published source unchanged. Rattle refuses to prove a crate whose
dependency isn't proved, so a pass covers the whole group. Features are worked out as Cargo would: each crate gets the ones
that the crates above it ask for, and its default ones unless they all say otherwise. A feature can turn on an optional crate,
which then joins the group. So does a crate that only the tests in src/ name, if it is given, since Rattle always checks those
tests too. If it isn't given and they do need it, the compiler refuses the tests, so leaving it out can't make a crate pass.

A build script is never run, so a crate that needs what its script would have made is refused by the compiler.
"""
import functools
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


class Missing(NotPortable):
    """The group lacks a crate. The planner catches this, picks a version and tries again."""

    def __init__(self, by, package, requirement):
        super().__init__(f"{by} needs {package}, which the list doesn't give")
        self.by, self.package, self.requirement = by, package, requirement


def listed(manifest, kind="dependencies"):
    """{name in Cargo.toml: {"package", "versions", "features", "default", "optional"}} for 64-bit Linux."""
    out = {}
    for table in [manifest.get(kind, {})] + [t.get(kind, {}) for k, t in manifest.get("target", {}).items() if for_linux(k)]:
        for name, spec in table.items():
            spec = spec if isinstance(spec, dict) else {"version": spec}
            it = out.setdefault(name, {"package": spec.get("package", name), "renamed": "package" in spec, "versions": [], "features": set(),
                                       "default": False, "optional": True})
            it["versions"].append(spec.get("version", "*"))
            it["features"] |= set(spec.get("features", []))
            it["default"] |= spec.get("default-features", spec.get("default_features", True))
            it["optional"] &= bool(spec.get("optional"))
    return out


def turned_on(manifest, wanted):
    """(features to set, {name of each crate it then needs: features asked of it})"""
    table, deps = manifest.get("features", {}), listed(manifest)
    elsewhere = {n for t in manifest.get("target", {}).values() for n in t.get("dependencies", {})} | set(manifest.get("dependencies", {}))
    named = {x for f in table.values() for x in f if x.startswith("dep:")}
    features, crates, weak = set(), {n: set() for n, d in deps.items() if not d["optional"]}, []
    todo, seen = list(wanted), set()
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        crate, slash, feature = f.partition("/")
        if f.startswith("dep:"):
            if f[4:] in deps:
                crates.setdefault(f[4:], set())
        elif slash and crate.endswith("?"):
            weak.append((crate[:-1], feature))
        elif slash:
            if crate in deps:
                crates.setdefault(crate, set()).add(feature)
                if deps[crate]["optional"] and (crate in table or "dep:" + crate not in named):
                    todo.append(crate)
        elif f in table:
            features.add(f)
            todo += table[f]
        elif f in elsewhere:  # an optional crate is a feature by itself
            features.add(f)
            if f in deps:
                crates.setdefault(f, set())
        elif f != "default":
            raise NotPortable(f"has no feature {f}, which another crate asks for")
    for crate, feature in weak:
        if crate in crates:
            crates[crate].add(feature)
    return features, crates


def crate_name(manifest):
    lib = manifest.get("lib") if isinstance(manifest.get("lib"), dict) else {}
    return (lib.get("name") or manifest["package"]["name"]).replace("-", "_")


def named_in(text, name):
    """Whether code uses a crate: `name::`, `name!`, or `use name` and `extern crate name` with whatever follows."""
    return re.search(rf"\b{re.escape(name)}\s*(?:::|!)|\b(?:use|extern\s+crate)\s+{re.escape(name)}\b", text) is not None


def test_lines(source):
    """The line ranges under #[cfg(test)] or #[test], found by matching braces."""
    lines, out = source.splitlines(), []
    for i, line in enumerate(lines):
        if re.match(r"\s*#\[(cfg\(test\)|cfg\(all\(test|test\])", line):
            depth, opened = 0, False
            for j in range(i + 1, len(lines)):
                depth += lines[j].count("{") - lines[j].count("}")
                opened |= "{" in lines[j]
                if (opened and depth <= 0) or (not opened and lines[j].rstrip().endswith(";")):
                    break
            else:
                j = len(lines) - 1
            out.append((i + 1, j + 1))
    return out


@functools.lru_cache(maxsize=200)
def opened(data):
    """(manifest, the code in src/ that is only for tests). A plan asks for the same archives many times."""
    files, tests = read_archive(data)[0], []
    for path, blob in files.items():
        if path.startswith("src/") and path.endswith(".rs"):
            text = blob.decode("utf-8", "replace")
            lines = text.splitlines()
            if re.search(r"(?:^|/)tests?(?:/|\.rs$)", path):
                tests += lines
            else:
                tests += [line for a, b in test_lines(text) for line in lines[a - 1:b]]
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', re.sub(r"//[^\n]*", "", "\n".join(tests)))
    return tomllib.loads(files["Cargo.toml"].decode("utf-8")), code


def plan(archives, root):
    """What each crate in the group needs: {crate: {"features", "links": {name: package}, "tests": {name: package}, "lacks": [...], "asks": [...]}}.
    `archives` maps (crate, version) to its published archive, with one version of each crate."""
    manifests, texts = {}, {}
    for (crate, version), data in archives.items():
        try:
            manifests[crate], texts[crate] = opened(data)
        except (KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            raise NotPortable(f"{crate} has no readable Cargo.toml") from None
    if len(manifests) != len(archives):
        raise NotPortable("needs two versions of one crate, which can't share a build in Rattle yet")

    wanted = {root: {"default"}}
    while True:
        group = {}
        for crate in wanted:
            features, crates = turned_on(manifests[crate], wanted[crate])
            deps, tests, lacks = listed(manifests[crate]), {}, []
            for name, dev in listed(manifests[crate], "dev-dependencies").items():
                here = name.replace("-", "_")
                if name not in crates and dev["package"] != crate and named_in(texts[crate], here):
                    if dev["package"] in manifests:
                        tests[name] = dev
                    else:
                        lacks.append((dev["package"], ",".join(dev["versions"])))
            asks = [(n, deps[n], deps[n]["features"] | crates[n]) for n in sorted(crates)] + [(n, d, d["features"]) for n, d in sorted(tests.items())]
            group[crate] = {"features": features, "links": {n: deps[n]["package"] for n in crates},
                            "tests": {n: d["package"] for n, d in tests.items()}, "lacks": lacks, "asks": asks}
        grown = {root: {"default"}}
        for crate, it in group.items():
            for name, dep, features in it["asks"]:
                if dep["package"] not in manifests:
                    raise Missing(crate, dep["package"], ",".join(dep["versions"]))
                grown.setdefault(dep["package"], set()).update(features | ({"default"} if dep["default"] else set()))
        if grown == wanted:
            return group, manifests
        wanted = {c: wanted.get(c, set()) | grown[c] for c in grown}


def build_linked(archives, root):
    """Returns ({path: bytes}, info) for `root` and all that it needs."""
    group, manifests = plan(archives, root)
    versions = {c: v for c, v in archives if c in group}
    order, open_ = [], []  # every crate after all that it needs

    def visit(crate):
        if crate in open_:
            raise NotPortable("its crates need each other in a circle, counting those that only tests name")
        if crate not in order:
            open_.append(crate)
            for package in list(group[crate]["links"].values()) + list(group[crate]["tests"].values()):
                visit(package)
            order.append(open_.pop())
    visit(root)

    names = {root: crate_name(manifests[root])}
    for crate in order:
        for name, dep, _ in group[crate]["asks"]:
            here = name.replace("-", "_") if dep["renamed"] else crate_name(manifests[dep["package"]])
            if names.setdefault(dep["package"], here) != here:
                raise NotPortable(f"{dep['package']} goes by two names")
    if len(set(names.values())) != len(names) or LIBRARY & set(names.values()):
        raise NotPortable("two of its crates have the same name in Rattle")

    files, each = {}, {}
    label = lambda package: f"//job/deps/{names[package]}"
    for crate in order:
        it = group[crate]
        try:
            part, info = build_module(archives[crate, versions[crate]], crate, versions[crate], links={n: label(p) for n, p in it["links"].items()},
                                      features=it["features"], name=names[crate], test_links=sorted({label(p) for p in it["tests"].values()}))
        except NotPortable as e:
            raise NotPortable(str(e) if crate == root else f"{crate} {versions[crate]}, which it needs, {e}") from None
        if crate == root and any(path.startswith("deps/") for path in part):
            raise NotPortable("has a deps folder of its own")
        files.update({("" if crate == root else f"deps/{names[crate]}/") + path: blob for path, blob in part.items()})
        each[crate] = info
    others = [{"crate": c, "version": versions[c], "features": each[c]["features"], "only_tests": c not in below(group, root),
               "workspace_sha256": each[c]["workspace_sha256"]} for c in order[:-1]]
    return files, {**each[root], "left_out": [], "with": others, "tests_lack": sorted({p for it in group.values() for p, _ in it["lacks"]}), "files": len(files),
                   "build_files": ["BUILD.bazel"] + [f"deps/{names[c]}/BUILD.bazel" for c in order[:-1]]}


def below(group, root):
    """The crates that the code itself needs, without those that only tests name."""
    seen, todo = set(), [root]
    while todo:
        for package in group[todo.pop()]["links"].values():
            if package not in seen:
                seen.add(package)
                todo.append(package)
    return seen
