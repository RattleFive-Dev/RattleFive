"""Opens npm packages and works out which files belong together. Reads only."""
import hashlib, json, pathlib, posixpath, re
from . import archive
TRUSTED = set(json.loads((pathlib.Path(__file__).parent / "library.json").read_text())["modules"].split())
BUILTIN = set("assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns domain events fs http http2 https inspector module net os path perf_hooks process punycode querystring readline repl stream string_decoder sys timers tls trace_events tty url util v8 vm wasi worker_threads zlib".split())


def number(v):
    m = re.match(r"^v?(\d+)(?:\.(\d+|x|\*))?(?:\.(\d+|x|\*))?(-[\w.-]+)?", v)
    return m and tuple(int(x) if x and x.isdigit() else 0 for x in m.groups()[:3])


def fits(version, wanted):
    """Whether npm would accept this version for that range. Anything unusual counts as no."""
    v = number(version)
    if "-" in version or not v: return version == wanted
    for one in wanted.split("||"):
        one = re.sub(r"([<>=~^]+)\s+", r"\1", one.strip())
        if one in ("", "*", "x", "latest"): return True
        ok = True
        if " - " in one: one = ">=" + one.replace(" - ", " <=")
        for part in one.split():
            m = re.match(r"^([<>=~^]*)(.+)$", part); n = m and number(m[2])
            if not n: ok = False; break
            op, given = m[1], len([x for x in re.split(r"[.]", m[2].split("-")[0].lstrip("v")) if x.isdigit()])
            if op == "^": top = (n[0] + 1, 0, 0) if n[0] else (0, n[1] + 1, 0) if n[1] else (0, 0, n[2] + 1); ok &= n <= v < top
            elif op == "~" or op == "" and given < 3 or op == "=" and given < 3: ok &= n <= v and v[:min(given, 2)] == n[:min(given, 2)]
            elif op in ("", "="): ok &= v == n
            elif op in (">=", ">", "<=", "<"): ok &= {">=": v >= n, ">": v > n, "<=": v <= n, "<": v < n}[op]
            else: ok = False
        if ok: return True
    return False


class Package:
    def __init__(self, data):
        self.sha256 = hashlib.sha256(data).hexdigest()
        files = archive.read(data, lambda p: p.endswith((".js", ".cjs", ".mjs", ".json", ".node")))
        tops = {p.split("/")[0] for p in files}
        self.files = {p.split("/", 1)[1]: b for p, b in files.items() if "/" in p} if len(tops) == 1 and "package.json" not in files else files
        self.info = json.loads(self.files["package.json"])
        self.name, self.version = self.info["name"], self.info["version"]

    def kind(self, f):
        if f.endswith((".json", ".mjs", ".cjs")): return {"json": "json", ".mjs": "module", ".cjs": "script"}[f[-4:]]
        at = posixpath.dirname(f)
        while at:                                        # a folder inside can have its own package.json with a type
            if at + "/package.json" in self.files:
                try: return "module" if json.loads(self.files[at + "/package.json"]).get("type") == "module" else "script?"
                except ValueError: break
            at = posixpath.dirname(at)
        return "module" if self.info.get("type") == "module" else "script?"

    def file(self, p):
        p = posixpath.normpath(p)
        for q in (p, p + ".js", p + ".cjs", p + ".mjs", p + ".json", p + "/index.js", p + "/index.cjs", p + "/index.mjs", p + "/index.json") if p != "." else ("index.js",):
            if q in self.files: return q
        inner = p + "/package.json"
        if inner in self.files:
            try: return self.file(p + "/" + json.loads(self.files[inner])["main"])
            except (ValueError, KeyError, TypeError): pass

    def targets(self, x):
        """Every file that a value in `exports` may stand for, whatever the conditions."""
        if isinstance(x, str):
            if "*" in x:
                a, b = x[2:].split("*", 1); return [f for f in self.files if f.startswith(a) and f.endswith(b) and f.endswith((".js", ".cjs", ".mjs"))]
            f = self.file(x) if not x.endswith((".d.ts", ".d.cts", ".d.mts", ".ts")) else None
            return [f] if f else []
        if isinstance(x, (dict, list)): return [f for y in (x.values() if isinstance(x, dict) else x) for f in self.targets(y)]
        return []

    def entries(self):
        out = list(self.targets(self.info["exports"])) if self.info.get("exports") else []
        for k in ("main", "module"):
            if isinstance(self.info.get(k), str) and self.file(self.info[k]): out.append(self.file(self.info[k]))
        if isinstance(self.info.get("browser"), str) and self.file(self.info["browser"]): out.append(self.file(self.info["browser"]))
        if not out and "index.js" in self.files: out = ["index.js"]
        return sorted(set(out))

    def subpath(self, sub):
        """The files that `require("name/sub")` may give."""
        e = self.info.get("exports")
        if e:
            keyed = isinstance(e, dict) and any(k.startswith(".") for k in e); key = "./" + sub if sub else "."
            if not keyed: return self.targets(e) if not sub else []
            if key in e: return self.targets(e[key])
            for k, v in e.items():
                if "*" in k:
                    a, b = k.split("*", 1)
                    if key.startswith(a) and key.endswith(b): return [f for f in self.targets(json.loads(json.dumps(v).replace("*", key[len(a):len(key) - len(b)])))]
            return []
        if sub: f = self.file(sub); return [f] if f else []
        return self.entries()


class World:
    """Every package at hand, by name. Where two have the same name, the first one counts."""

    def __init__(self, archives):
        self.packages, self.order = {}, []
        for data in archives:
            try: p = Package(data)
            except (archive.Unreadable, ValueError, KeyError, TypeError): continue
            self.packages.setdefault(p.name, p); self.order.append(p.name)

    def resolve(self, p, f, asked):
        """A list of (package, file), True for a trusted module, or a text saying why not."""
        bare = asked.removeprefix("node:")
        if asked.startswith("."):
            got = p.file(posixpath.join(posixpath.dirname(f), asked))
            return [(p.name, got)] if got and not posixpath.normpath(posixpath.join(posixpath.dirname(f), asked)).startswith("..") else f"loads {asked}, which isn't there"
        if bare.split("/")[0] in BUILTIN or asked.startswith("node:"): return True if bare in TRUSTED else f"loads {bare}"
        if asked.startswith("#"):
            got = p.targets(p.info.get("imports", {}).get(asked)); return [(p.name, g) for g in got] or f"loads {asked}"
        parts = asked.split("/"); cut = 2 if asked.startswith("@") else 1; name, sub = "/".join(parts[:cut]), "/".join(parts[cut:])
        wanted = {**p.info.get("peerDependencies", {}), **p.info.get("optionalDependencies", {}), **p.info.get("dependencies", {})}.get(name)
        if name == p.name: q = p
        else:
            q = self.packages.get(name)
            if not isinstance(wanted, str): return f"loads {name}, which it doesn't list"
            if not q: return f"loads {name}, which we haven't fetched"
            if not fits(q.version, wanted): return f"loads another version of {name}"
        return [(q.name, g) for g in q.subpath(sub)] or f"loads {asked}, which isn't there"

    ASK = re.compile(r"""(?:require\s*\(\s*|import\s*\(\s*|from\s*|import\s*)(["'])([^"'\n]+)\1""")

    def job(self, name):
        """Everything that may be needed for one package: {id: source and kind}, and where each request leads. The prover follows these itself."""
        p = self.packages[name]; files, leads, todo, big = {}, {}, [(name, f) for f in p.entries()], 0
        start = [f"{a}/{b}" for a, b in todo]
        while todo:
            a, f = todo.pop(); key = f"{a}/{f}"
            if key in files: continue
            q = self.packages[a]; raw = q.files[f]
            try: text = raw.decode("utf-8-sig") if raw is not None else None
            except UnicodeDecodeError: text = None
            if text is None or f.endswith(".node"): return None
            big += len(text); files[key] = {"source": text, "kind": q.kind(f)}
            if big > 700_000 or len(files) > 400: return None
            if f.endswith(".json"): continue
            for m in self.ASK.finditer(text):
                r = self.resolve(q, f, m[2]); leads.setdefault(key, {})[m[2]] = [f"{x}/{y}" for x, y in r] if isinstance(r, list) else r
                if isinstance(r, list): todo += r
        scripts = p.info.get("scripts") or {}
        return {"name": name, "version": p.version, "start": start, "files": files, "leads": leads, "installs": [k for k in ("preinstall", "install", "postinstall") if k in scripts] + ["binding.gyp"] * ("binding.gyp" in p.files)}
