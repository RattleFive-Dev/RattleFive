"""Follows every allowed name from everything in library.py, on this computer's own Python, and looks for anything that could get out."""
import builtins, functools, io, sys, types
from quixote.library import BUILTINS, LIBRARY, dotted
HOT = [getattr(builtins, k) for k in ("open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "vars", "locals", "input", "breakpoint")] + [io.FileIO, types.CodeType]
OWNERS = ("os", "posix", "nt", "subprocess", "socket", "_socket", "shutil", "importlib", "_frozen_importlib", "_frozen_importlib_external", "_imp", "ctypes", "runpy", "pickle", "_pickle", "linecache", "tempfile", "glob", "webbrowser", "urllib.request", "http.client", "ssl")
seen, todo, found = {}, [], []
for m, names in LIBRARY.items():
    mod = __import__(m, fromlist=["x"])
    for n in names:
        if hasattr(mod, n): todo.append((f"{m}.{n}", getattr(mod, n), 0))
todo += [(k, getattr(builtins, k), 0) for k in BUILTINS if hasattr(builtins, k)]
import time
T = time.time()
while todo and time.time() - T < 45:
    path, x, depth = todo.pop()
    if id(x) in seen: continue
    seen[id(x)] = x
    if isinstance(x, types.ModuleType): found.append((path, "module " + x.__name__)); continue
    if any(x is h for h in HOT) and path not in ("getattr", "setattr", "delattr"): found.append((path, "hot")); continue
    if isinstance(x, dict) and "__builtins__" in x: found.append((path, "globals")); continue
    if callable(x) and getattr(x, "__module__", None) in OWNERS: found.append((path, "from " + x.__module__))
    if depth >= 4 or type(x) in (int, float, str, bytes, bool, complex, type(None)): continue
    for n in dir(x):
        if dotted(n) and n not in ("__doc__", "__name__", "__qualname__", "__module__", "__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__", "__hash__", "__repr__", "__str__"):
            try: v = getattr(x, n)
            except Exception: continue
            todo.append((f"{path}.{n}", v, depth + 1))
    if type(x) in (list, tuple, set, frozenset): todo += [(path + "[]", v, depth + 1) for v in list(x)[:200]]
    if type(x) in (dict, types.MappingProxyType): todo += [(path + "{}", v, depth + 1) for v in list(x.values())[:400]]
print(len(seen), "values reached;", len(todo), "left"); print(*sorted({(p, w) for p, w in found}), sep="\n")
