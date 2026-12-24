"""What a Python package can reach, from its source. The source is parsed and never imported or run.

The check goes by names: which modules a file imports, and what it uses from them. It leans towards saying too much. A module that isn't
on the list of harmless ones counts as reaching something, and code that picks a module or an attribute while it runs is reported as
something we can't follow. It is still a reading and not a proof: Python lets code hide what it does, and a determined author can.
"""
import ast
import re
import sys
import warnings

PURE = set("""__future__ _thread abc aifc argparse array ast atexit audioop base64 binascii bisect calendar cgi cgitb chunk cmath cmd codecs collections
    colorsys contextlib contextvars copy copyreg crypt csv curses dataclasses datetime decimal difflib dis doctest email encodings enum errno
    faulthandler fractions functools gc genericpath getopt gettext graphlib hashlib heapq hmac html imghdr inspect io itertools ipaddress json keyword lib2to3 locale
    logging math mimetypes modulefinder ntpath nturl2path numbers opcode operator optparse parser pickletools plistlib posixpath pprint pstats
    pyclbr queue quopri random re readline reprlib resource rlcompleter sched secrets select selectors signal sndhdr sre_compile sre_constants sre_parse
    statistics string stringprep struct sunau symbol symtable tabnanny termios textwrap this threading time timeit token tokenize tomllib trace traceback tracemalloc tty
    turtle types typing unicodedata unittest uu uuid warnings wave weakref wsgiref xdrlib xml zlib zoneinfo compression annotationlib concurrent asyncio
    thread dummy_thread _dummy_thread dummy_threading _dummy_threading StringIO cStringIO Queue copy_reg HTMLParser htmlentitydefs UserDict sets md5 sha exceptions future_builtins""".split())
WHOLE = {                            # importing one of these counts by itself
    "network": "socket ssl _ssl ftplib imaplib nntplib poplib smtplib smtpd telnetlib socketserver xmlrpc asyncore asynchat",
    "programs": "subprocess _posixsubprocess _winapi pty multiprocessing webbrowser popen2 commands venv ensurepip idlelib antigravity",
    "files": "tempfile shutil glob fileinput linecache sqlite3 dbm shelve zipfile tarfile zipapp mmap netrc filecmp configparser mailbox compileall py_compile fcntl pipes ConfigParser "
             "mailcap nis posix nt ossaudiodev",
    "code": "runpy code codeop zipimport marshal bdb pdb profile cProfile",
    "host": "platform getpass pwd grp spwd sysconfig site winreg _winreg msvcrt syslog winsound tkinter turtledemo",
    "native": "ctypes _ctypes",
    "hidden": "_imp _frozen_importlib _frozen_importlib_external _interpreters _xxsubinterpreters _testcapi",
}
WHOLE = {m: kind for kind, names in WHOLE.items() for m in names.split()}
# what these modules' attributes mean; anything else on a PURE module is harmless
ATTRS = {
    "asyncio": {"open_connection": "network", "start_server": "network", "open_unix_connection": "network", "start_unix_server": "network",
                "create_subprocess_exec": "programs", "create_subprocess_shell": "programs", "subprocess": "programs"},
    "bz2": {"open": "files", "BZ2File": "files"}, "lzma": {"open": "files", "LZMAFile": "files"}, "gzip": {"open": "files", "GzipFile": "files"},
    "codecs": {"open": "files"}, "tokenize": {"open": "files"}, "argparse": {"FileType": "files"},
    "io": {"open": "files", "FileIO": "files", "open_code": "files"},
    "logging": {"FileHandler": "files", "handlers": "network", "config": "network"},
    "concurrent": {"futures.ProcessPoolExecutor": "programs"}, "types": {"FunctionType": "code", "CodeType": "code"},
    "timeit": {k: "code" for k in ("timeit", "repeat", "Timer", "main")}, "doctest": {k: "code" for k in ("testmod", "testfile", "run_docstring_examples", "DocTestRunner", "DocTestSuite", "DocFileSuite")},
    "uuid": {"uuid1": "host", "getnode": "host"}, "wsgiref": {"simple_server": "network"},
    "pathlib": {"Path": "files", "PosixPath": "files", "WindowsPath": "files"},
    "pickle": {k: "code" for k in ("load", "loads", "Unpickler", "_Unpickler")},
    "http": {"client": "network", "server": "network", "cookiejar": "network"},
    "urllib": {"request": "network", "robotparser": "network", "urlopen": "network", "urlretrieve": "network", "URLopener": "network"},
}
ATTRS["cPickle"] = ATTRS["_pickle"] = ATTRS["pickle"]
STAR = {"os": ("files", "programs", "env"), "io": ("files",), "pathlib": ("files",), "pickle": ("code",), "urllib.request": ("network",), "http.client": ("network",), "_socket": ("network",)}
OS_HARMLESS = set("""path name sep altsep extsep pathsep linesep curdir pardir devnull defpath fspath fsencode fsdecode PathLike urandom getpid getppid cpu_count strerror error
    get_terminal_size terminal_size isatty times getrandom process_cpu_count sched_getaffinity WNOHANG SEEK_SET SEEK_CUR SEEK_END register_at_fork
    WIFEXITED WEXITSTATUS WIFSIGNALED WTERMSIG""".split())
OS_PATH_HARMLESS = set("join split splitext basename dirname normpath normcase isabs commonprefix commonpath splitdrive splitroot sep altsep extsep pathsep curdir pardir supports_unicode_filenames".split())
OS_PROGRAMS = re.compile(r"(?:system|popen\d?|exec[lv]\w*|spawn\w+|posix_spawnp?|fork(?:pty)?|startfile|kill(?:pg)?|abort|wait\w*|setuid|setgid)$")
OS_ENV = {"environ", "environb", "getenv", "getenvb", "putenv", "unsetenv", "get_exec_path", "EnvironmentVarGuard"}
OS_HOST = {"uname", "getlogin", "getuid", "geteuid", "getgid", "getegid", "getgroups", "getloadavg", "sysconf", "confstr", "ctermid"}
GADGETS = {"__subclasses__", "__globals__", "__builtins__", "func_globals", "f_globals", "f_builtins", "f_back", "__loader__", "load_module", "exec_module"}
OWN_DATA = {"importlib.metadata", "importlib.resources", "pkg_resources", "importlib_metadata", "importlib_resources"}      # its own version number and data files
OUTSIDE = {                          # well-known packages, and what using one means
    "network": "requests httpx urllib3 aiohttp httplib2 websocket websockets boto3 botocore aiobotocore s3transfer paramiko pycurl tornado twisted grpc redis pymongo psycopg psycopg2 asyncpg "
               "pymysql MySQLdb aiomysql kafka pika zmq socks dns ldap3 niquests curl_cffi hiredis elasticsearch opensearchpy smart_open gcsfs s3fs aioredis h2 trio anyio uvicorn gunicorn "
               "google.auth.transport google.cloud googleapiclient azure.core azure.storage openai anthropic slack_sdk sentry_sdk docker kubernetes selenium playwright scrapy urllib2 httplib",
    "programs": "sh pexpect plumbum invoke fabric ptyprocess psutil git",
    "files": "watchdog filelock portalocker aiofiles platformdirs appdirs dotenv py7zr",
    "native": "cffi pythonnet clr win32api win32con win32file win32com pywintypes",
    "code": "dill cloudpickle joblib",
}
OUTSIDE = {m: kind for kind, names in OUTSIDE.items() for m in names.split()}
STDLIB = set(sys.stdlib_module_names) | PURE | set(WHOLE) | set(ATTRS) - {"cPickle"} | {"os", "sys", "imp", "distutils", "importlib", "pkgutil", "builtins", "__builtin__", "__main__", "test"}
DECODERS = re.compile(r"(?:b(?:16|32|64|85)decode|a85decode|urlsafe_b64decode|standard_b64decode|fromhex|unhexlify|a2b_\w+|decompress|rot_?13)$")


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return (node.id, parts[::-1]) if isinstance(node, ast.Name) else (None, [])


def text_of(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def checking_types(test):
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


class Reader(ast.NodeVisitor):
    def __init__(self, found, path, own, installing=False):
        self.found, self.path, self.own, self.installing = found, path, own, installing
        self.names = {}                                  # name in this file: the module, or module.attribute, that it stands for
        self.mine = set()                                # names that this file defines itself, such as its own open()

    def hit(self, kind, what, node):
        self.found.add(kind, what, self.path, getattr(node, "lineno", None))

    # ---- modules ----
    def module(self, name, node):
        """A module is imported. Counts what the import alone says."""
        top = name.split(".")[0]
        if top in self.own:
            return
        if top not in STDLIB or name in OWN_DATA:
            if name in OWN_DATA or top in OWN_DATA:
                return
            kind = next((OUTSIDE[p] for p in (".".join(name.split(".")[:n]) for n in (3, 2, 1)) if p in OUTSIDE), None)
            if kind:
                self.hit(kind, f"through {name}", node)
            self.found.package(top, self.path, getattr(node, "lineno", None))
        elif top in WHOLE:
            self.hit(WHOLE[top], name, node)
        elif top in ("imp",):
            self.hit("hidden", "imp", node)
        elif top == "distutils":
            if not self.installing:
                self.hit("programs", "distutils", node)
        elif "." in name and top in ATTRS:
            self.attr(top, name.split(".")[1:], node)

    def visit_Import(self, node):
        for a in node.names:
            self.module(a.name, node)
            self.names[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]

    def visit_ImportFrom(self, node):
        if node.level:
            return
        mod = node.module or ""
        self.module(mod, node)
        if mod.split(".")[0] in self.own:
            return
        for a in node.names:
            if a.name == "*":
                for kind in STAR.get(mod, ()):
                    self.hit(kind, f"everything in {mod}", node)
                continue
            self.names[a.asname or a.name] = f"{mod}.{a.name}"
            self.use(f"{mod}.{a.name}", node)

    def visit_If(self, node):
        if checking_types(node.test):                    # only type checkers read this part
            for n in node.orelse:
                self.visit(n)
        else:
            self.generic_visit(node)

    # ---- what is used from a module ----
    def use(self, full, node):
        """`full` is a dotted name that starts with a module, such as os.environ.get."""
        parts = full.split(".")
        top, rest = parts[0], parts[1:]
        if top in self.own or not rest:
            return
        if top in STDLIB and top not in ("os", "sys", "importlib", "builtins", "__builtin__"):
            inner = rest[0].lstrip("_")                  # collections._sys is sys
            if inner in ("os", "sys", "subprocess", "socket", "builtins", "importlib", "shutil", "io") and rest[0] not in ATTRS.get(top, {}) and top not in WHOLE:
                return self.use(".".join([inner] + rest[1:]), node) if rest[1:] else self.hit("hidden", f"{inner}, by way of {top}", node)
        self.attr(top, rest, node)

    def attr(self, top, rest, node):
        first = rest[0]
        if top == "os":
            if first == "path":
                if len(rest) > 1 and rest[1] not in OS_PATH_HARMLESS:
                    if rest[1] in ("os", "sys"):
                        return self.use(".".join(rest[1:]), node)
                    self.hit("files", f"os.path.{rest[1]}", node)
            elif first in ("sys", "_sys"):
                self.use(".".join(["sys"] + rest[1:]), node)
            elif first in OS_ENV:
                self.hit("env", f"os.{first}", node)
            elif first in OS_HOST:
                self.hit("host", f"os.{first}", node)
            elif OS_PROGRAMS.match(first):
                self.hit("programs", f"os.{first}", node)
            elif first in GADGETS or first == "__dict__":
                self.hit("hidden", f"os.{first}", node)
            elif first not in OS_HARMLESS and not re.fullmatch(r"E[A-Z]+|__\w+__", first):
                self.hit("files", f"os.{first}", node)
        elif top == "sys":
            if first in ("meta_path", "path_hooks", "path_importer_cache"):
                self.hit("hidden", f"sys.{first}", node)
        elif top in ("builtins", "__builtin__"):
            self.builtin(first, node, "builtins.")
        elif top == "_socket":
            if first != "CAPI":                          # typing_extensions asks for the type of this and opens nothing
                self.hit("network", f"_socket.{first}", node)
        elif top == "importlib":
            if first in ("util", "machinery", "abc", "_bootstrap", "_bootstrap_external") and len(rest) > 1 and rest[1] not in ("find_spec", "ModuleSpec", "Loader", "MetaPathFinder"):
                self.hit("hidden", "importlib." + ".".join(rest[:2]), node)
        elif top == "pkgutil":
            if first in ("get_loader", "find_loader", "ImpImporter", "resolve_name"):
                self.hit("hidden", f"pkgutil.{first}", node)
        elif top in ATTRS:
            kind = ATTRS[top].get(".".join(rest[:2])) or ATTRS[top].get(first)
            if kind:
                self.hit(kind, f"{top}.{first}", node)

    def builtin(self, name, node, prefix=""):
        if name == "open":
            self.hit("files", prefix + "open", node)
        elif name in ("eval", "exec", "execfile"):
            self.hit("code", prefix + name, node)
        elif name in ("__dict__", "__import__") and prefix:
            self.hit("hidden", prefix + name, node)

    def stands_for(self, node):
        """The dotted module name an expression refers to, or None."""
        name, rest = dotted(node)
        if name not in self.names:
            return None
        parts = self.names[name].split(".") + rest
        if len(parts) > 2 and parts[0] in STDLIB and parts[1] in ("_os", "_sys", "_io", "_socket", "_subprocess", "_importlib", "_builtins"):
            parts = [parts[1][1:]] + parts[2:]           # collections._sys.modules is sys.modules
        return ".".join(parts)

    def visit_Attribute(self, node):
        if node.attr in GADGETS:
            self.hit("hidden", node.attr, node)
        full = self.stands_for(node)
        if full:
            return self.use(full, node)
        self.generic_visit(node)

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            return
        if node.id == "__builtins__":
            self.hit("hidden", "__builtins__", node)
        elif node.id in ("open", "eval", "exec", "execfile") and node.id not in self.mine and node.id not in self.names:
            self.builtin(node.id, node)
        elif self.names.get(node.id) in ("os", "builtins", "__builtin__", "importlib", "_socket"):
            self.hit("hidden", f"hands {self.names[node.id]} on as a value", node)

    def visit_Subscript(self, node):
        full = self.stands_for(node.value)
        key = text_of(node.slice)
        if full == "sys.modules":
            top = (key or "").split(".")[0]
            if key is None:
                if not (isinstance(node.slice, ast.Name) and node.slice.id == "__name__") and not isinstance(node.ctx, (ast.Store, ast.Del)):
                    self.hit("hidden", "sys.modules, with a name chosen while it runs", node)
            elif isinstance(node.ctx, ast.Load) and top not in self.own:
                self.module(key, node)
                if top in ("os", "builtins", "importlib"):
                    self.hit("hidden", f"sys.modules[{key!r}]", node)
        elif key in GADGETS:
            self.hit("hidden", key, node)
        self.generic_visit(node)

    def visit_Call(self, node):
        f, args = node.func, node.args
        full = self.stands_for(f)
        name = f.id if isinstance(f, ast.Name) else None
        if full in ("importlib.import_module", "importlib.__import__") or name == "__import__" and name not in self.mine:
            what, inside = text_of(args[0]) if args else None, len(args) > 1 or any(k.arg == "package" for k in node.keywords)
            if what is not None:
                if not what.startswith("."):
                    self.module(what, node)
                    if what.split(".")[0] in ("os", "builtins", "importlib"):
                        self.hit("hidden", f"imports {what} by its name", node)
            elif not (args and self.own_name(args[0])) and not (inside and args and isinstance(args[0], ast.JoinedStr) and self.starts(args[0]).startswith(".")):
                self.hit("hidden", "imports a module chosen while it runs", node)
        elif name in ("getattr", "hasattr", "setattr", "delattr") and name not in self.mine and args:
            target = self.stands_for(args[0])
            if target and len(args) > 1:
                key = text_of(args[1])
                if key is not None:
                    self.use(f"{target}.{key}", node)
                elif name == "getattr" and (target.split(".")[0] in WHOLE or target in ("os", "sys", "builtins", "importlib", "shutil")):
                    self.hit("hidden", f"picks from {target} while it runs", node)
                for a in args[1:]:
                    self.visit(a)
                return
            if len(args) > 1 and text_of(args[1]) in GADGETS:
                self.hit("hidden", text_of(args[1]), node)
        elif full and full.startswith("sys.modules.") and full.rsplit(".", 1)[1] in ("get", "values", "items", "copy"):
            key = text_of(args[0]) if args else None
            if key is not None and key.split(".")[0] not in self.own:
                self.module(key, node)
            elif not (args and self.own_name(args[0])):
                self.hit("hidden", "sys.modules, with a name chosen while it runs", node)
        elif full in ("operator.attrgetter", "operator.methodcaller"):
            for a in args:
                if any(p in GADGETS for p in (text_of(a) or "").split(".")):
                    self.hit("hidden", text_of(a)[:60], node)
        elif full in ("typing.ForwardRef", "typing.get_type_hints", "typing_extensions.get_type_hints"):
            for a in args:
                self.label(ast.Constant(text_of(a)) if text_of(a) else None, node)
        elif name == "compile" and name not in self.mine and len(args) > 1:
            self.hit("code", "compile", node)
        if name in ("exec", "eval") and name not in self.mine and args and self.decodes(args[0]):
            self.found.flag("Runs code that it first decodes from scrambled text", self.path, node.lineno)
        self.generic_visit(node)

    def label(self, node, at):
        """A type label written as text can be run later, by typing.get_type_hints. One that calls something isn't a type."""
        for n in ast.walk(node) if node is not None else ():
            said = text_of(n)
            if said and "(" in said:
                try:
                    if any(isinstance(x, ast.Call) for x in ast.walk(ast.parse(said, mode="eval"))):
                        self.hit("hidden", "a type label that calls something", at)
                except (SyntaxError, ValueError, RecursionError, MemoryError):
                    pass

    def visit_arg(self, node):
        self.label(node.annotation, node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self.label(node.returns, node)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_AnnAssign(self, node):
        self.label(node.annotation, node)
        self.generic_visit(node)

    def starts(self, node):
        first = node.values[0] if isinstance(node, ast.JoinedStr) and node.values else node
        return text_of(first) or ""

    def own_name(self, node):
        """Whether a module name put together while it runs has to be one of the package's own."""
        if isinstance(node, ast.Name):
            return node.id in ("__name__", "__package__")
        if isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            if isinstance(first, ast.FormattedValue):
                return self.own_name(first.value)
            return self.starts(node).split(".")[0] in self.own and "." in self.starts(node)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            left = text_of(node.left)
            return self.own_name(node.left) if left is None else "." in left and left.split(".")[0] in self.own
        return False

    @staticmethod
    def decodes(node):
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
                if DECODERS.match(name) and not isinstance(f, ast.Lambda):
                    return True
        return False


def read_file(found, path, blob, own, installing=False):
    """Adds what one file can reach to `found`. A file that can't be parsed counts as something we can't follow."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(blob)
    except (SyntaxError, ValueError):
        found.add("hidden", "a file this Python can't parse", path)
        return
    except (RecursionError, MemoryError):
        found.add("hidden", "a file nested too deeply to read", path)
        return
    r = Reader(found, path, own, installing)
    for n in ast.walk(tree):                             # names first, since a function can use an import that comes later in the file
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n in getattr(tree, "body", []):
            r.mine.add(n.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                r.names[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and not n.level and (n.module or "").split(".")[0] not in own:
            for a in n.names:
                if a.name != "*":
                    r.names[a.asname or a.name] = f"{n.module}.{a.name}"
    try:
        r.visit(tree)
    except RecursionError:
        found.add("hidden", "a file nested too deeply to read", path)


# ---- a whole package ----
NATIVE = re.compile(r"\.(?:so(?:\.\d+)*|pyd|dll|dylib|a|lib|exe)$", re.I)
SOURCE_NATIVE = re.compile(r"\.(?:c|cc|cpp|cxx|pyx|rs|f90|f)$", re.I)
ASIDE = {"test", "tests", "testing", "doc", "docs", "example", "examples", "benchmark", "benchmarks", "bench", "tools", "scripts", "ci", ".github", "samples", "demo", "demos"}
BUILD_FILES = {"setup.py", "conftest.py", "noxfile.py", "tasks.py", "fabfile.py", "versioneer.py", "ez_setup.py", "bootstrap.py"}


def wanted(path):
    return path.endswith((".py", ".pyw", ".pth", "/entry_points.txt")) or path.count("/") <= 1 and path.endswith(("setup.cfg", "pyproject.toml"))


def pth(found, path, blob):
    """A .pth file in site-packages: every line that starts with import is run each time Python starts."""
    for i, text in enumerate(blob.decode("utf-8", "replace").splitlines(), 1):
        if re.match(r"import[ \t]", text):
            found.add("install", "a .pth file that runs every time Python starts", path, i)
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                tree = None
            if tree and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("exec", "eval") and n.args and Reader.decodes(n.args[0]) for n in ast.walk(tree)):
                found.flag("Runs code that it first decodes from scrambled text, every time Python starts", path, i)


def own_tests(code):
    """The package's tests, as long as none of its other code asks for them."""
    def names(path):
        *folders, file = path.split("/")
        stem = file.rsplit(".", 1)[0]
        return [f for f in folders if f in ("test", "tests")] + ([stem] if re.fullmatch(r"test_\w+|\w+_tests?|conftest", stem) else [])
    aside = {p: names(p) for p in code if names(p)}
    kept = [b for p, b in code.items() if p not in aside and b is not None]
    if not aside or not kept:
        return set()
    asked = {w.decode() for b in kept if b"test" in b for line in b.splitlines() if b"import" in line and b"test" in line for w in re.findall(rb"\w+", line)}
    return {p for p, ws in aside.items() if not asked & set(ws)}


def package(found, files, wheel, danger):
    """Reads a wheel's files, or a source archive's when there's no wheel. `danger(found, path, text)` looks for known-bad patterns in install code."""
    code = {}
    if wheel:
        code = {p: b for p, b in files.items() if p.endswith((".py", ".pyw"))}
        roots = [p.split(".data/purelib/")[-1].split(".data/platlib/")[-1] for p in files]
    else:
        roots, base = [], next(iter(files), "").split("/")[0]
        inside = {p[len(base) + 1:]: p for p in files if p.startswith(base + "/")}
        src = "src/" if any(p.startswith("src/") and p.endswith(".py") for p in inside) else ""
        for short, p in inside.items():
            if short == "setup.py":
                found.add("install", "setup.py", p)
                if files[p] is not None:
                    scratch = type(found)()
                    read_file(scratch, p, files[p], set(), installing=True)
                    for kind in ("network", "programs", "code"):
                        for place in scratch.reach.get(kind, {}).get("places", []):
                            found.add("install", f"setup.py uses {place['what']}", p, place["line"])
                    found.flags += scratch.flags
                    danger(found, p, files[p].decode("utf-8", "replace"))
            if short.endswith(".py") and short.startswith(src) and short.split("/")[0] not in ASIDE and not ("/" not in short[len(src):] and short[len(src):] in BUILD_FILES):
                code[p] = files[p]
                roots.append(short[len(src):])
        for p in files:
            if SOURCE_NATIVE.search(p) and p.split("/")[1:2] and p.split("/")[1] not in ASIDE:
                found.add("native", "is built from " + p.rsplit(".", 1)[1].upper() + " source", p)
    own = set()
    for p in roots:
        parts = p.split("/")
        if len(parts) > 1 and not parts[0].endswith((".dist-info", ".data")):
            own.add(parts[0])
        elif len(parts) == 1 and p.endswith((".py", ".so", ".pyd")):
            own.add(p.split(".")[0])
    own -= {"os", "sys", "socket", "subprocess", "builtins", "importlib"}        # a file called socket.py doesn't make the real one harmless
    for p in own_tests(code):
        del code[p]
    lines = 0
    for p, blob in code.items():
        if blob is None:
            found.add("hidden", "a file too long to read", p)
            continue
        lines += blob.count(b"\n")
        read_file(found, p, blob, own)
    for p, blob in files.items():
        if NATIVE.search(p):
            found.add("native", p.rsplit("/", 1)[-1], p)
        elif p.endswith(".pth") and "/" not in p.split(".data/purelib/")[-1].split(".data/platlib/")[-1] and blob:
            pth(found, p, blob)
    return {"files": len(code), "lines": lines}
