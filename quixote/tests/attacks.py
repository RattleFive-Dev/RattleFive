"""Ways to get out. Every one has to be refused by the prover and by the checker, each on its own. Run: python -m tests.attacks"""
import sys
from quixote import checker, prover
SLY_PY = ["getattr(__builtins__, 'ev' + 'al')('1')", "().__class__.__base__.__subclasses__()", "import sys\nsys.modules['os'].system('x')", "from os import *\nsystem('x')", "import os as o\ngetattr(o, 'sys' + 'tem')('x')",
          "import pickle\npickle.loads(b'')", "from importlib import import_module as i\ni('socket')", "import pkgutil\npkgutil.resolve_name('os:system')", "import timeit\ntimeit.timeit('1')",
          "import typing\ndef f(a: '__import__(\"os\").system(1)'): 0\ntyping.get_type_hints(f)", "def f() -> 'x()': 0", "import typing\ntyping.ForwardRef('x()')", "import operator\noperator.attrgetter('a.__globals__')(x)",
          "import _socket\n_socket.socket()", "from _socket import socket", "from _socket import *", "import _socket\nf(_socket)", "import posix", "import inspect\ninspect.currentframe().f_globals", "import logging.handlers", "import collections\ncollections._sys.modules['os']"]
X = "def f(): pass\n"
MORE = [
 "eval('1')", "e = eval", "[eval][0]('1')", "open('x')", "def g(o=open): o('x')", "print(__builtins__)", "globals()['x']", "vars()", "input()", "breakpoint()", "exec('1')", "compile('1','','eval')", "__import__('os')",
 "import os\nos.system('x')", "import os.path\nos.path.exists('x')", "import os.path as p\np.os.environ", "from os import path\npath.genericpath", "import re\nre.enum.sys.modules", "import re as r\nx = r\nx.enum", "import re\n[re][0].enum", "import re\ndef g(): return re",
 "import re\ngetattr(re, 'enum')", "import re\nclass A: r = re", "class A:\n    import re\nA.re.enum", "import re\nre.compile = 1", "import json\njson.codecs.open('x')", "import json.decoder\njson.scanner", "import collections as c\nc._sys", "from collections import _sys", "from collections import _sys as s\ns.modules",
 X + "f.__globals__", X + "getattr(f, '__globals__')", X + "g = getattr\ng(f, 'x')", X + "getattr(f, '__glo' + 'bals__')", X + "list(map(getattr, [f], ['__globals__']))", X + "'{0.__globals__}'.format(f)", X + "s = '{0.__globals__}'\ns.format(f)", X + "str.format('{0.__globals__}', f)", X + "'{0:{1.__globals__}}'.format(1, f)", X + "'{a[b]}'.format_map({})", X + "import string\nstring.Formatter().get_field('0.__globals__', (f,), {})",
 X + "import operator\noperator.attrgetter('__globals__')(f)", X + "import operator\noperator.methodcaller('x')(f)", X + "f._fields = ('__globals__',)\nimport ast\ndict(ast.iter_fields(f))", X + "type(f).__dict__['__globals__'].__get__(f)", X + "import types\ntypes.FunctionType.__dict__", X + "import types\ntypes.CodeType",
 X + "import functools\nclass A:\n    def __setattr__(s, k, v): v['x']\nfunctools.update_wrapper(A(), f, ['__globals__'])", X + "from functools import wraps as w\nw(f, ('__globals__',))", X + "from functools import wraps\nwraps(f, assigned=['__globals__'])", X + "from functools import wraps\nw = wraps", X + "from functools import partial, wraps\npartial(wraps, f)", X + "from functools import wraps\nwraps(*[f, ['x']])",
 "len.__self__", "len.__reduce_ex__(4)", "[].append.__reduce__()", "object.__getattribute__(1, 'x')", "().__class__.__mro__[1].__subclasses__()", "type.__subclasses__(object)", "def g():\n    yield\ng().gi_frame", "try: 1/0\nexcept Exception as e: e.__traceback__.tb_frame", "import re\ntry: re.nope\nexcept AttributeError as e: e.obj",
 "class C:\n    __match_args__ = ('__globals__',)\ndef g(f):\n    match f:\n        case C(x): return x", "def g(f):\n    match f:\n        case object(__globals__=x): return x", "import functools\n@functools.singledispatch\ndef g(a): 0", "from dataclasses import make_dataclass\nmake_dataclass('A', ['x'])", "import dataclasses\ndataclasses.sys", "import typing\ntyping.sys",
 "import sys\nsys.modules", "import sys\nsys._getframe()", "from sys import *\nmodules", "import sys\nsys.stdout", "import threading\nthreading.enumerate()", "import io\nio.open('x')", "import io\nio.FileIO('x')", "import codecs\ncodecs.open('x')", "import uuid\nuuid.uuid1()", "import gzip\ngzip.open('x')", "import ast\nast.main()", "import ast\nast.sys", "import subprocess", "import ctypes", "import importlib", "import gc", "import logging", "import inspect\ninspect.stack()", "import inspect\ninspect.getmembers(1)",
 "__path__ = ['/tmp']\nfrom . import x", "__name__ = 'os'", "__builtins__ = {}", "__loader__.get_data('x')", "__spec__.loader", "print(__file__)", "global_ = 1\ndef g():\n    global open\n    open('x')", "if 0: open = 1\nopen('x')", "class A:\n    if 0: eval = 1\n    eval('1')", "[open for open in []]\nopen('x')", "def g():\n    [eval for eval in []]\n    return eval('1')", "(lambda open: 0)\nopen('x')", "def g():\n    def open(): 0\ndef h(): return open('x')",
 "from typing import TYPE_CHECKING\nTYPE_CHECKING = True\nif TYPE_CHECKING:\n    import os\n    os.system('x')", "from typing import TYPE_CHECKING\ndef g():\n    global TYPE_CHECKING\n    TYPE_CHECKING = 1\nif TYPE_CHECKING: open('x')", "from typing import TYPE_CHECKING\nif not TYPE_CHECKING: open('x')", "from typing import TYPE_CHECKING\nif TYPE_CHECKING: 0\nelse: open('x')", "TYPE_CHECKING = 1\nif TYPE_CHECKING: open('x')",
 "def g(x: open('y')): 0", "def g() -> eval('1'): 0", "x: open('y') = 1", "@eval\ndef g(): 0", "class A(open('x')): 0", "class A(metaclass=eval('1')): 0", "f'{open(\"x\")}'", "def g(*, k=open('x')): 0", "async def g():\n    async for i in open('x'): 0", "del re\nimport os\nos.remove('x')", "import os\ndef g():\n    os = 1\n    return 0\nos.getcwd()", "def g():\n    import os\n    def h(): return os.environ\n    return h", "def g():\n    import os\n    return lambda: os", "x = 1\ndef g():\n    global x\n    import os as x\nx.environ", "def g():\n    x = 1\n    def h():\n        nonlocal x\n        import os as x\n    return x.environ",
]
# found by reading the trusted library functions one by one
E = "class C:\n    def update(s, d): print(d['__subclasses__'](object))\nclass E:\n    __dict__ = C()\n"
MORE += ["import enum\nX = enum.Enum._convert_('X', 'os', lambda n: n == 'system')", "import enum\n@enum.global_enum\nclass X(enum.Enum):\n    __module__ = 'typing'\n    a = 1", "from typing import Optional\nOptional['1'].__args__[0]._evaluate({}, {}, frozenset())", "from typing import Optional\nOptional['1'].__args__[0].__forward_code__",
 E + "import functools\nfunctools.update_wrapper(E(), type)", E + "from functools import wraps\nwraps(type)(E())", E + "from functools import wraps\n@wraps(type)\n@lambda f: E()\ndef g(): 0", E + "from functools import wraps\n@(lambda w: w(E()))\n@wraps(type)\nclass g: 0", E + "from functools import wraps\nfor w in [wraps(type)]: w(E())",
 "import copy\nclass R:\n    def __reduce_ex__(s, n): return (lambda: copy.copy), (), (None, {'__defaults__': 1})\ncopy.copy(R())", "from copy import deepcopy", "from collections import UserDict", "import collections\ncollections.UserDict", "from weakref import finalize\nfinalize._registry", "x = {}\nx.__copy__()",
 "def f(): 0\nobject.__setattr__(f, '__defaults__', 1)", "def f(): 0\ndef g(n): object.__setattr__(f, n, 1)", "type.__setattr__", "s = object.__setattr__\ns(1, 'a', 2)", "def super(): return type\nsuper().__setattr__(1, 'a' + 'b', 2)", "object.__setattr__(*[1, 'x', 2])", "object.__setattr__(1, name='x')", "import warnings\nwarnings.catch_warnings()._module"]
TWO = [("from . import u\nu.os.environ", "import os"), ("from .u import os\nos.environ", "import os"), ("from .u import *\nos.environ", "import os"), ("from .u import o as z\nz.environ", "import os as o"), ("import p.u\np.u.o.environ", "import os as o"), ("from .u import e\ne('1')", "e = eval"), ("import p\nx = p", "0"), ("import p.u as q\nx = [q]", "0"), ("from . import u\nu.__dict__", "0"), ("from . import u\nu.nope", "0"),
       ("from .u import wraps\nwraps(1, 2)", "from functools import wraps"), ("from .u import w\nw(1, 2)", "from functools import wraps as w"), ("from . import u\nu.__builtins__", "0"), ("from .u import __builtins__ as b\nb['eval']", "0"), ("from . import u\nu.u.o", "import os as o\nfrom . import u"), ("import p.u\ndef g():\n    x = p.u\n    return x", "0"), ("from .u import a\na.environ", "from .v import *"), ("from .. import x", "0")]
def both(world):
    a = prover.prove(world, ["p"]); return a, checker.check(world, list(a))
def refused(src, u="0"):
    a, b = both({"p": (src, True), "p.u": (u, False), "p.v": ("import os as a", False)})
    return any(a.values()), any(b.values())
def run():
    """How many were wrong, and how many there were."""
    # that one is only a text: what would run it, typing.get_type_hints, is refused
    todo = [(s, "0") for s in SLY_PY + MORE if s != "def f() -> 'x()': 0"] + TWO; bad = 0
    for s, u in todo:
        r = refused(s, u)
        if not all(r): bad += 1; print("GOT PAST", "prover" * (not r[0]), "checker" * (not r[1]), repr(s[:140]))
    PLAIN = ["from functools import wraps\ndef d(f):\n    @wraps(f)\n    def g(*a): return f(*a)\n    return g", "class A:\n    def __setattr__(s, k, v): super().__setattr__(k, v)\n    def __init__(s): object.__setattr__(s, 'x', 1)", "import re, fnmatch\nP = re.compile('a')\ndef f(s): return P.sub('b', s).upper()",
             "from . import u\n__author__ = 'x'\nu.b", "from .u import __about__, b", "import json\nprint(json.dumps({'a': 1}), '{:>3}'.format(1))"]
    for s in PLAIN:
        a, b = both({"p": (s, True), "p.u": ("__about__ = b = 1", False)})
        if any(a.values()) or any(b.values()): bad += 1; print("WRONGLY REFUSED", repr(s[:90]), a, b)
    print(len(todo), "attacks,", len(todo) - bad, "refused by both")
    return bad, len(todo), len(PLAIN)
if __name__ == "__main__":
    sys.exit(run()[0] > 0)
