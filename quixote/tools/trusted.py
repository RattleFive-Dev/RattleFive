"""For reviewing library.py by hand: every line in the trusted modules' own source that touches something powerful, with the function it's in."""
import ast, importlib, inspect, re, sys
from quixote.library import LIBRARY
WORD = re.compile(r"\bsys\.modules|\bgetattr\(|\bsetattr\(|__import__|import_module|\bexec\(|\beval\(|_getframe|\bopen\(|__dict__|__globals__|\bvars\(|globals\(\)|\benviron|os\.\w+\(|subprocess|\bcompile\(|importlib")
for m in sorted(LIBRARY):
    try: src = inspect.getsource(importlib.import_module(m))
    except (TypeError, OSError): print("==", m, "(built in)"); continue
    spans = [(n.lineno, n.end_lineno, n.name) for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
    out = {}
    for i, l in enumerate(src.splitlines(), 1):
        if WORD.search(l.split("#")[0]) and not l.strip().startswith(('"', "'", "#", ">>>")):
            out.setdefault(".".join(n for a, b, n in sorted(spans, key=lambda s: (s[0], -s[1])) if a <= i <= b), []).append(l.strip()[:90])
    print("==", m); [print("  ", k, "|", " ; ".join(v)[:230]) for k, v in out.items()]
