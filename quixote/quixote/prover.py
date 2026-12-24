"""The prover. It reads a module's source and either shows, name by name, that nothing in it can reach outside, or says what stands in the way.

The claim it proves about a set of modules M:
    Importing any module in M, and calling anything in it with any arguments, can't use the network, files, other programs or environment
    variables, unless an argument hands M something that can.

The argument has three parts, and each rule below keeps one of them true.
  1. Python code can only use what it can name. Names are resolved here: each is the module's own, an import, or one of Python's built-ins.
  2. What an import or a built-in gives is in library.py, or is another module in M. Modules themselves are never values, only `module.name`.
  3. What comes after a dot can't lead from an ordinary value back to a module, a frame or a function's globals.
"""
import ast

from .library import BUILTINS, LIBRARY, NOT_ASSIGNED, REFUSED, dotted, plain_format


class Scope:
    comprehension = False

    def __init__(self, kind, parent):
        self.kind, self.parent, self.bound, self.modules, self.outer = kind, parent, set(), {}, {}     # modules: name -> modules it may stand for


class Module:
    """One module's names, and what it needs. `world` maps a module's name to its source, and says which are packages."""

    def __init__(self, name, source, is_package, world):
        self.name, self.is_package, self.world = name, is_package, world
        self.stops, self.needs, self.stars, self.library_names = [], set(), set(), set()
        self.top = Scope("module", None)
        self.scopes, self.cache = {}, {}
        self.tree = ast.parse(source)
        self.lazy = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names) for n in self.tree.body)
        self.typing_only = self._typing_names()
        self._bind(self.tree, self.top)

    def stop(self, why, node):
        self.stops.append((why, getattr(node, "lineno", 0)))

    # -- code that only a type checker sees never runs
    def _typing_names(self):
        names = {a.asname or a.name for n in self.tree.body if isinstance(n, ast.ImportFrom) and n.module == "typing" and not n.level for a in n.names if a.name == "TYPE_CHECKING"}
        stores = [n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
        return {n for n in names if n not in stores}

    def skipped(self, node):
        t = node.test if isinstance(node, ast.If) else None
        return isinstance(t, ast.Name) and t.id in self.typing_only

    # -- first pass: what each scope binds
    def _bind(self, node, scope):
        todo = [(c, scope) for c in reversed(list(ast.iter_child_nodes(node)))]
        while todo:
            n, s = todo.pop()
            if self.skipped(n):
                todo += [(c, s) for c in n.orelse]
                continue
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                inner = self.scopes[n] = Scope("class" if isinstance(n, ast.ClassDef) else "function", s)
                if not isinstance(n, ast.Lambda):
                    self._name(n.name, s)
                    todo += [(d, s) for d in n.decorator_list]
                if isinstance(n, ast.ClassDef):
                    todo += [(x, s) for x in (*n.bases, *(k.value for k in n.keywords))] + [(x, inner) for x in reversed(n.body)]
                else:
                    a = n.args
                    every = [*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, (a.vararg, a.kwarg))]
                    inner.bound |= {x.arg for x in every}
                    todo += [(x, s) for x in (*a.defaults, *filter(None, a.kw_defaults), *(x.annotation for x in every if x.annotation), *([n.returns] if getattr(n, "returns", None) else []))]
                    todo += [(x, inner) for x in (reversed(n.body) if isinstance(n.body, list) else [n.body])]
                continue
            if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                inner = self.scopes[n] = Scope("function", s)
                inner.comprehension = True
                first, *rest = n.generators
                todo += [(first.iter, s), (first.target, inner)] + [(x, inner) for x in first.ifs] + [(x, inner) for g in rest for x in (g.target, g.iter, *g.ifs)]
                todo += [(x, inner) for x in ((n.key, n.value) if isinstance(n, ast.DictComp) else (n.elt,))]
                continue
            if isinstance(n, ast.NamedExpr):                      # binds in the nearest function or module, not in a comprehension
                at = s
                while at.kind == "function" and at.comprehension:
                    at = at.parent
                self._name(n.target.id, at)
                todo.append((n.value, s))
                continue
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                self._name(n.id, s)
            elif isinstance(n, ast.ExceptHandler) and n.name or isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
                self._name(n.name, s)
            elif isinstance(n, ast.MatchMapping) and n.rest:
                self._name(n.rest, s)
            elif isinstance(n, ast.Global):
                s.outer.update(dict.fromkeys(n.names, "global"))
                self.top.bound |= set(n.names)
            elif isinstance(n, ast.Nonlocal):
                s.outer.update(dict.fromkeys(n.names, "nonlocal"))
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                self._import(n, s)
            todo += [(c, s) for c in reversed(list(ast.iter_child_nodes(n)))]

    def _name(self, name, scope):
        scope.bound.add(name)
        if scope is self.top and name in NOT_ASSIGNED and name.startswith("__"):
            self.stop(f"replaces {name}", None)

    def _module(self, name, scope, target):
        """`name` stands for the module `target` from here on."""
        if scope.kind == "class":
            self.stop("imports inside a class", None)
        # `global x; import x` binds the module's own name; to stay on the safe side a name bound in a function also counts there
        scope.bound.add(name)
        scope.modules.setdefault(name, set()).add(target)
        if scope.outer.get(name):
            at = self.top if scope.outer[name] == "global" else scope.parent
            while at:
                at.modules.setdefault(name, set()).add(target)
                at = at.parent if scope.outer[name] == "nonlocal" else None

    def _full(self, n):
        """The full name of the module in `from x import y`."""
        if not n.level:
            return n.module
        parts = self.name.split(".")
        parts = parts[:len(parts) - (n.level - (1 if self.is_package else 0))]
        return ".".join(parts + ([n.module] if n.module else [])) if parts else None

    def _import(self, n, s):
        if isinstance(n, ast.Import):
            for a in n.names:
                self.want(a.name, n)
                self._module(a.asname or a.name.split(".")[0], s, a.name if a.asname else a.name.split(".")[0])
            return
        full = self._full(n)
        if not full:
            return self.stop("imports from outside its package", n)
        if full == "__future__":
            return
        self.want(full, n)
        for a in n.names:
            if a.name == "*":
                self.stars.add(full)
                continue
            as_module = f"{full}.{a.name}"
            if as_module in LIBRARY or as_module in self.world:
                self.want(as_module, n)
                self._module(a.asname or a.name, s, as_module)
            else:
                self._name(a.asname or a.name, s)
                if full in LIBRARY:
                    self.library_names.add(a.asname or a.name)
                s.modules.setdefault(a.asname or a.name, set()).add((full, a.name, n.lineno))      # may still turn out to be a module; settled in `finish`

    def _special(self):
        """@wraps(f) only right on a `def`, and __setattr__ only on super() or with a name that can be read here."""
        fine = set()
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.decorator_list:
                d = n.decorator_list[-1]
                if isinstance(d, ast.Call) and len(d.args) == 1 and not d.keywords and not isinstance(d.args[0], ast.Starred):
                    fine.add(id(d.func))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("__setattr__", "__delattr__"):
                of, given = n.func.value, n.args
                name = given[{"__setattr__": {2: 0, 3: 1}, "__delattr__": {1: 0, 2: 1}}[n.func.attr].get(len(given), 0)] if given else None
                plain = not n.keywords and not any(isinstance(a, ast.Starred) for a in given)
                if isinstance(of, ast.Call) and isinstance(of.func, ast.Name) and of.func.id == "super" and not of.args and not of.keywords and "super" not in self.top.bound:
                    fine.add(id(n.func))
                elif plain and isinstance(name, ast.Constant) and isinstance(name.value, str) and dotted(name.value):
                    fine.add(id(n.func))
        for n in ast.walk(self.tree):
            name = n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None
            if name in ("wraps", "__setattr__", "__delattr__") and id(n) not in fine:
                self.stop(f"uses {name} with chosen names", n)
            if isinstance(n, ast.ImportFrom):
                for a in n.names:
                    if a.name == "wraps" and a.asname not in (None, a.name) or a.asname == "wraps" and a.name != "wraps":
                        self.stop("renames wraps", n)

    def want(self, full, node):
        if full in LIBRARY:
            return
        if full in self.world:
            parts = full.split(".")
            self.needs |= {".".join(parts[:i]) for i in range(1, len(parts) + 1)}
        else:
            self.stop(f"imports {full}", node)

    # -- second pass, once every module it needs has had its first
    def finish(self, all_modules):
        self.all = all_modules
        for s in {self.top, *self.scopes.values()}:
            for name, targets in list(s.modules.items()):
                for t in [t for t in targets if isinstance(t, tuple)]:
                    targets.discard(t)
                    targets |= self._from(*t)
                if not targets:
                    del s.modules[name]
        self.star_names = {}
        for full in self.stars:
            if full in LIBRARY:
                self.star_names.update(dict.fromkeys(LIBRARY[full], set()))
            elif full in all_modules:
                other = all_modules[full]
                for k in other.all_names():
                    self.star_names.setdefault(k, set()).update(other.modules_of(k))
        self._special()
        self._read(self.tree.body, self.top)

    def all_names(self, seen=()):
        if None in self.cache:
            return self.cache[None]
        out = set(self.top.bound)
        for full in self.stars:
            if full in LIBRARY:
                out |= LIBRARY[full]
            elif full in self.all_ and full not in seen:
                out |= self.all_[full].all_names((*seen, self.name))
        if not seen:                                              # asked for its own sake, so nothing was left out for being on the way
            self.cache[None] = out
        return out

    def modules_of(self, name, seen=()):
        """The modules that this module's own `name` may stand for."""
        if name in self.cache:
            return self.cache[name]
        if self.name in seen:
            return set()
        out = set()
        for t in self.top.modules.get(name, ()):
            if isinstance(t, tuple):
                full, what, _ = t
                if full in self.all_:
                    out |= self.all_[full].modules_of(what, (*seen, self.name))
            else:
                out.add(t)
        for full in self.stars:
            if full in self.all_:
                out |= self.all_[full].modules_of(name, (*seen, self.name))
        if f"{self.name}.{name}" in self.world:
            out.add(f"{self.name}.{name}")
        if not seen:
            self.cache[name] = out
        return out

    def _from(self, full, what, line):
        if full in LIBRARY:
            if what not in LIBRARY[full]:
                self.stops.append((f"uses {full}.{what}", line))
            return set()
        if full not in self.all:
            return set()
        if what in REFUSED and what.startswith("__") or not dotted(what) and what not in self.all[full].all_names():
            self.stops.append((f"uses {full}.{what}", line))
        return self.all[full].modules_of(what)

    def _lookup(self, name, scope):
        """(whether the name is this module's own, the modules it may stand for)"""
        s, first = scope, True
        while s is not None:
            if s.outer.get(name) == "global":
                s = self.top
            elif s.outer.get(name) == "nonlocal":
                s = s.parent
                continue
            if name in s.bound and (first or s.kind != "class"):
                mods = set(s.modules.get(name, ()))
                if s.kind != "function" and name in REFUSED:      # it may not be bound yet, and then it's Python's own
                    return False, mods
                if s.kind == "class":                             # likewise it may be the module's
                    mods |= self._lookup(name, self.top)[1]
                return True, mods
            s, first = s.parent, False
        if name in self.star_names:
            return name not in REFUSED, self.star_names[name]
        return False, set()

    def _chain(self, node, scope):
        """For a.b.c where a is a module: (what's left of the modules, the last name used). None when `node` isn't about a module."""
        if isinstance(node, ast.Name):
            mods = self._lookup(node.id, scope)[1]
            return mods or None
        if isinstance(node, ast.Attribute):
            mods = self._chain(node.value, scope)
            if not mods or mods == "value":                       # `re.compile` is an ordinary value, and so is what follows it
                return None
            out = set()
            for m in mods:
                sub = f"{m}.{node.attr}"
                if sub in LIBRARY:
                    out.add(sub)
                elif m in LIBRARY:
                    if node.attr not in LIBRARY[m]:
                        self.stop(f"uses {sub}", node)
                elif m in self.all:
                    found = self.all[m].modules_of(node.attr)
                    out |= found
                    if not found and (node.attr in REFUSED or node.attr not in ("__name__", "__doc__") and not dotted(node.attr)) and (node.attr in REFUSED or node.attr not in self.all[m].all_names()):
                        self.stop(f"uses {sub}", node)
                    if not found and node.attr not in self.all[m].all_names() and "__getattr__" not in self.all[m].top.bound:
                        self.stop(f"uses {sub}, which isn't there", node)
                elif m not in self.world:
                    if not any(k.startswith(m + ".") for k in LIBRARY):
                        self.stop(f"uses {sub}", node)
            return out or "value"
        return None

    def _read(self, nodes, scope):
        todo = [(n, scope) for n in nodes]
        while todo:
            n, s = todo.pop()
            if n is None:
                continue
            if self.skipped(n):
                todo += [(c, s) for c in n.orelse]
                continue
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                a, inner = n.args, self.scopes[n]
                todo += [(x, s) for x in (*getattr(n, "decorator_list", ()), *a.defaults, *a.kw_defaults)]
                if not self.lazy and not isinstance(n, ast.Lambda):
                    todo += [(x.annotation, s) for x in (*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, (a.vararg, a.kwarg)))] + [(n.returns, s)]
                todo += [(x, inner) for x in (n.body if isinstance(n.body, list) else [n.body])]
                continue
            if isinstance(n, ast.ClassDef):
                todo += [(x, s) for x in (*n.decorator_list, *n.bases, *(k.value for k in n.keywords))] + [(x, self.scopes[n]) for x in n.body]
                continue
            if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                inner = self.scopes[n]
                todo += [(g.iter, inner if i else s) for i, g in enumerate(n.generators)] + [(x, inner) for g in n.generators for x in (g.target, *g.ifs)]
                todo += [(x, inner) for x in ((n.key, n.value) if isinstance(n, ast.DictComp) else (n.elt,))]
                continue
            if isinstance(n, ast.AnnAssign):
                todo += [(n.target, s), (n.value, s)] + ([] if self.lazy or s.kind == "function" else [(n.annotation, s)])
                continue
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "setattr", "delattr") and not self._lookup(n.func.id, s)[0]:
                name = n.args[1] if len(n.args) > 1 and not any(isinstance(x, ast.Starred) for x in n.args) else None
                if not (isinstance(name, ast.Constant) and isinstance(name.value, str) and dotted(name.value)):
                    self.stop(f"{n.func.id} with a name chosen while it runs" if not isinstance(name, ast.Constant) else f"{n.func.id} of {name.value}", n)
                todo += [(x, s) for x in (*n.args, *(k.value for k in n.keywords))]
                continue
            if isinstance(n, ast.Name):
                if isinstance(n.ctx, ast.Load):
                    self._load(n, s)
                continue
            if isinstance(n, ast.Attribute):
                mods = self._chain(n, s)
                if mods:
                    if mods != "value":
                        self.stop("uses a module as a value", n)
                    if not isinstance(n.ctx, ast.Load):
                        self.stop("changes a module", n)
                    continue
                if not isinstance(n.ctx, ast.Load) and self._from_library(n.value, s):
                    self.stop("changes something in Python's library", n)
                if n.attr in ("format", "format_map") and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str) and plain_format(n.value.value):
                    continue
                if not dotted(n.attr):
                    self.stop("format with a text chosen while it runs" if n.attr in ("format", "format_map") else f"uses .{n.attr}", n)
                todo.append((n.value, s))
                continue
            if isinstance(n, ast.MatchClass) and (n.patterns or not all(map(dotted, n.kwd_attrs))):
                self.stop("matches a class by position", n)
            todo += [(c, s) for c in ast.iter_child_nodes(n)]

    def _from_library(self, node, scope):
        """Whether the node plainly names something in library.py, or one of the built-ins."""
        if isinstance(node, ast.Name):
            return node.id in self.library_names or not self._lookup(node.id, scope)[0] and node.id in BUILTINS
        return isinstance(node, ast.Attribute) and self._chain_quiet(node, scope) == "value" and isinstance(node.value, ast.Name) and bool(self._lookup(node.value.id, scope)[1] & LIBRARY.keys())

    def _chain_quiet(self, node, scope):
        kept = list(self.stops)
        out = self._chain(node, scope)
        self.stops = kept
        return out

    def _load(self, n, s):
        own, mods = self._lookup(n.id, s)
        if mods:
            return self.stop("uses a module as a value", n)
        if own:
            return
        if n.id in ("getattr", "setattr", "delattr"):
            return self.stop(f"passes {n.id} around", n)
        if n.id not in BUILTINS:
            self.stop(f"uses {n.id}" if n.id in REFUSED else f"uses the unknown name {n.id}", n)


NEEDS = {}                        # after prove(): the modules that each one brings in


def prove(world, start, most=10**9):
    """`world` is {module: (source, is_package)}. Returns {module: reasons} for everything that `start` can bring in; no reasons at all means it's proved."""
    found, bad, todo = {}, {}, list(start)
    while todo:
        name = todo.pop()
        if name in found or name in bad:
            continue
        if len(found) >= most:
            return {name: [(f"needs more than {most} modules", 0)]}
        source, is_package = world[name]
        try:
            if source is None:
                raise ValueError("compiled code")
            found[name] = Module(name, source, is_package, world)
        except (SyntaxError, ValueError, RecursionError) as e:
            bad[name] = [("compiled code" if str(e) == "compiled code" else "can't be parsed", 0)]
            continue
        todo += found[name].needs
    NEEDS.clear()
    NEEDS.update({n: m.needs for n, m in found.items()})
    for m in found.values():
        m.all_ = m.all = found
    for m in found.values():
        m.finish(found)
    return {n: sorted(set(m.stops), key=lambda x: x[1]) for n, m in found.items()} | bad
