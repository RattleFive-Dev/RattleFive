"""The checker. It shares no code with the prover except library.py, and works on what Python would really run: the compiled bytecode.

It is written for the bytecode of Python 3.11. Compiling doesn't run anything. A package counts as proved only when the prover and this both say so.
"""
import ast
import dis

from .library import BUILTINS, LIBRARY, REFUSED, dotted, plain_format

assert dis.opname[dis.opmap["LOAD_METHOD"]] and __import__("sys").version_info[:2] == (3, 11), "the checker reads the bytecode of Python 3.11"
GLOBALS, LOCALS, CELLS = ("LOAD_GLOBAL", "LOAD_NAME"), ("LOAD_FAST",), ("LOAD_DEREF", "LOAD_CLASSDEREF")


class _Runs(ast.NodeTransformer):
    """Takes out `if TYPE_CHECKING:`, which never runs."""

    def __init__(self, names):
        self.names = names

    def visit_If(self, n):
        self.generic_visit(n)
        if isinstance(n.test, ast.Name) and n.test.id in self.names:
            return n.orelse or ast.copy_location(ast.Pass(), n)
        return n


class Compiled:
    def __init__(self, name, source, is_package):
        self.name, self.package = name, name if is_package else name.rpartition(".")[0]
        tree = ast.parse(source)
        names = {a.asname or a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "typing" and n.level == 0 for a in n.names if a.name == "TYPE_CHECKING"}
        names -= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)}
        tree = _Runs(names).visit(tree)
        self.bad = self._calls(tree)
        self.codes, todo = [], [(compile(ast.fix_missing_locations(tree), name, "exec", dont_inherit=True), None)]
        while todo:
            code, parent = todo.pop()
            ins = [i for i in dis.get_instructions(code) if i.opname not in ("RESUME", "CACHE", "PRECALL", "EXTENDED_ARG", "NOP", "PUSH_NULL")]
            self.codes.append((code, ins, parent))
            todo += [(c, code) for c in code.co_consts if hasattr(c, "co_code")]
        self.bad += self._by_name(tree)
        self.imports, self.mods, self.stars, self.stored = set(), {}, set(), set()      # mods: (code or None for the module's names, name) -> targets
        for code, ins, parent in self.codes:
            self._bindings(code, ins, parent)

    @staticmethod
    def _by_name(tree):
        """wraps and __setattr__ give attributes by name. Counts every mention, then takes away those with a harmless shape; none may be left."""
        left = {"wraps": 0, "__setattr__": 0, "__delattr__": 0}
        shadowed = any(isinstance(n, ast.Name) and n.id == "super" and not isinstance(n.ctx, ast.Load) or isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == "super" or isinstance(n, ast.arg) and n.arg == "super"
                       or isinstance(n, ast.alias) and (n.asname or n.name) == "super" for n in ast.walk(tree))
        for n in ast.walk(tree):
            match n:
                case ast.Name(id=k) | ast.Attribute(attr=k) if k in left:
                    left[k] += 1
                case ast.alias(name=k, asname=str(j)) if (k == "wraps") != (j == "wraps"):
                    left["wraps"] += 1
            match n:
                case ast.FunctionDef(decorator_list=[*_, ast.Call(func=ast.Name(id="wraps") | ast.Attribute(attr="wraps"), args=[one], keywords=[])]) if type(one) is not ast.Starred:
                    left["wraps"] -= 1
                case ast.AsyncFunctionDef(decorator_list=[*_, ast.Call(func=ast.Name(id="wraps") | ast.Attribute(attr="wraps"), args=[one], keywords=[])]) if type(one) is not ast.Starred:
                    left["wraps"] -= 1
                case ast.Call(func=ast.Attribute(attr="__setattr__" | "__delattr__" as k, value=ast.Call(func=ast.Name(id="super"), args=[], keywords=[]))) if not shadowed:
                    left[k] -= 1
                case (ast.Call(func=ast.Attribute(attr="__setattr__" as k), args=[ast.Constant(value=str(name)), _] | [_, ast.Constant(value=str(name)), _], keywords=[])
                      | ast.Call(func=ast.Attribute(attr="__delattr__" as k), args=[ast.Constant(value=str(name))] | [_, ast.Constant(value=str(name))], keywords=[])) if dotted(name) and not any(type(a) is ast.Starred for a in n.args):
                    left[k] -= 1
        return [(f"{k} with chosen names", 0) for k, v in left.items() if v]

    @staticmethod
    def _calls(tree):
        """getattr and friends only with a fixed name, and str.format only on a fixed text."""
        out, fine = [], set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "setattr", "delattr") and 2 <= len(n.args) <= 3:
                if not isinstance(n.args[0], ast.Starred) and isinstance(n.args[1], ast.Constant) and type(n.args[1].value) is str and dotted(n.args[1].value):
                    fine.add(n.func)
            if isinstance(n, ast.Attribute) and n.attr in ("format", "format_map") and isinstance(n.value, ast.Constant) and type(n.value.value) is str and plain_format(n.value.value):
                fine.add(n)
        for n in ast.walk(tree):
            if n not in fine and (isinstance(n, ast.Name) and n.id in ("getattr", "setattr", "delattr") and isinstance(n.ctx, ast.Load) or isinstance(n, ast.Attribute) and n.attr in ("format", "format_map")):
                out.append(("dynamic " + (n.id if isinstance(n, ast.Name) else n.attr), n.lineno))
        return out

    def _bindings(self, code, ins, parent):
        is_class = [i.argval for i in ins[:2]] == ["__name__", "__module__"]
        for k, i in enumerate(ins):
            if i.opname in ("STORE_NAME", "STORE_GLOBAL") and not is_class or i.opname == "STORE_GLOBAL":
                self.stored.add(i.argval)
                if i.argval.startswith("__") and (i.argval in REFUSED or i.argval == "__name__"):
                    self.bad.append((f"replaces {i.argval}", 0))
            if i.opname != "IMPORT_NAME":
                continue
            names, level, full = ins[k - 1].argval, ins[k - 2].argval, i.argval
            if level:
                base = self.package.split(".") if self.package else []
                base = base[:len(base) - level + 1]
                full = ".".join(base + ([full] if full else []))
                if not base:
                    self.bad.append(("imports from outside its package", 0))
            if full == "__future__":
                continue
            self.imports.add(full)
            if is_class:
                self.bad.append(("imports inside a class", 0))
            if not names:                                   # import a.b  or  import a.b as c
                at, target = k + 1, full.split(".")[0]
                while not ins[at].opname.startswith("STORE_"):
                    if ins[at].opname == "IMPORT_FROM":
                        target = full
                    at += 1
                self._bind(code, ins[at], target)
            elif names == ("*",):
                self.stars.add(full)
            else:
                for j, name in enumerate(names):
                    at = k + 1 + 2 * j
                    assert ins[at].opname == "IMPORT_FROM" and ins[at].argval == name
                    self._bind(code, ins[at + 1], (full, name))

    def _bind(self, code, store, target):
        where = code if store.opname == "STORE_FAST" else "cells" if store.opname == "STORE_DEREF" else None
        self.mods.setdefault((where, store.argval), set()).add(target)


class Check:
    def __init__(self, modules):
        self.known, self.named = {}, {}
        self.modules, self.bad = modules, {n: list(m.bad) for n, m in modules.items()}

    def stands_for(self, m, name, seen=frozenset()):
        """Modules that the global `name` of module m may be."""
        if (m.name, name) in self.known:
            return self.known[m.name, name]
        if (m.name, name) in seen:
            return set()
        first = not seen
        seen = seen | {(m.name, name)}
        out = {f"{m.name}.{name}"} & self.modules.keys()
        for t in m.mods.get((None, name), ()):
            out |= self.resolve(t, seen)
        for s in m.stars:
            if s in self.modules:
                out |= self.stands_for(self.modules[s], name, seen)
        if first:
            self.known[m.name, name] = frozenset(out)
        return out

    def resolve(self, t, seen=frozenset()):
        if isinstance(t, str):
            return {t}
        full, name = t
        if f"{full}.{name}" in LIBRARY:
            return {f"{full}.{name}"}
        return self.stands_for(self.modules[full], name, seen) if full in self.modules else set()

    def names(self, m, seen=frozenset()):
        if m.name in self.named:
            return self.named[m.name]
        out = set(m.stored)
        for s in m.stars - seen:
            out |= LIBRARY.get(s) or (self.names(self.modules[s], seen | {m.name, s}) if s in self.modules else set())
        if not seen:
            self.named[m.name] = out
        return out

    def run(self):
        for m in self.modules.values():
            bad, own = self.bad[m.name], self.names(m)
            for full in m.imports:
                parts = full.split(".")
                for at in range(1, len(parts) + 1):
                    p = ".".join(parts[:at])
                    if p not in self.modules and p not in LIBRARY and not any(x.startswith(p + ".") for x in LIBRARY):
                        bad.append((f"imports {p}", 0))
                if full not in self.modules and full not in LIBRARY:
                    bad.append((f"imports {full}", 0))
            for (_, _), targets in m.mods.items():
                for t in targets:
                    if isinstance(t, tuple) and t[0] in LIBRARY and f"{t[0]}.{t[1]}" not in LIBRARY and t[1] not in LIBRARY[t[0]]:
                        bad.append((f"uses {t[0]}.{t[1]}", 0))
                    if isinstance(t, tuple) and t[0] in self.modules and (t[1] in REFUSED and t[1][:2] == "__" or not dotted(t[1]) and t[1] not in self.names(self.modules[t[0]])):
                        bad.append((f"uses {t[0]}.{t[1]}", 0))
            for code, ins, _ in m.codes:
                line, looked = code.co_firstlineno, set()      # looked: attributes of a module, already checked against that module
                for k, i in enumerate(ins):
                    line = i.starts_line or line
                    op, arg = i.opname, i.argval
                    if op in GLOBALS + LOCALS + CELLS:
                        targets = set()
                        if op in LOCALS:
                            keys = [(code, arg)]
                        elif op in CELLS:
                            keys = [("cells", arg)]
                        else:
                            keys = [(None, arg)]
                            targets = self.stands_for(m, arg)
                            if arg in REFUSED or arg not in own and arg not in BUILTINS and not (op == "LOAD_NAME" and arg in code.co_names and any(x.opname == "STORE_NAME" and x.argval == arg for x in ins)) and arg not in ("__module__", "__qualname__"):
                                bad.append((f"uses {arg}", line))
                        for key in keys:
                            for t in m.mods.get(key, ()):
                                targets |= self.resolve(t)
                        at = k
                        while targets:
                            at += 1
                            if at >= len(ins) or ins[at].opname not in ("LOAD_ATTR", "LOAD_METHOD"):
                                bad.append(("uses a module as a value", line))
                                break
                            looked.add(at)
                            targets = self.step(targets, ins[at].argval, bad, line)
                    elif op in ("LOAD_ATTR", "LOAD_METHOD", "STORE_ATTR", "DELETE_ATTR"):
                        if k not in looked and arg not in ("format", "format_map") and not dotted(arg):
                            bad.append((f"uses .{arg}", line))
                    elif op == "MATCH_CLASS":
                        if i.arg or not all(map(dotted, ins[k - 1].argval)):
                            bad.append(("matches a class by position", line))
                    elif op == "PRINT_EXPR":
                        bad.append((op, line))
        return self.bad

    def step(self, targets, name, bad, line):
        out = set()
        for t in targets:
            sub = f"{t}.{name}"
            if sub in LIBRARY:
                out.add(sub)
            elif t in LIBRARY:
                if name not in LIBRARY[t]:
                    bad.append((f"uses {sub}", line))
            elif t in self.modules:
                found = self.stands_for(self.modules[t], name)
                out |= found
                if not found and (name not in self.names(self.modules[t]) and "__getattr__" not in self.modules[t].stored and name not in ("__name__", "__doc__") or name in REFUSED or not dotted(name) and name not in self.names(self.modules[t]) and name not in ("__name__", "__doc__")):
                    bad.append((f"uses {sub}", line))
            elif not any(x.startswith(t + ".") for x in LIBRARY):
                bad.append((f"uses {sub}", line))
        return out


def check(world, names):
    """The same question as the prover's, for a fixed list of modules. {module: reasons}"""
    made, bad = {}, {}
    for n in names:
        try:
            made[n] = Compiled(n, *world[n])
        except (SyntaxError, ValueError, RecursionError, TypeError) as e:
            bad[n] = [(f"can't be compiled: {type(e).__name__}", 0)]
    return Check(made).run() | bad
