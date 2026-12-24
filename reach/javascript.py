"""What an npm package can reach, from its source. The source is split into words and signs and never run.

The check goes by names: which modules a file asks for, and which of the names that Node and browsers give to every script it uses. Like
the Python one it is a reading and not a proof. Code can hide what it does, for example by putting a name together from pieces.
"""
import bisect
import json
import posixpath
import re

PURE = set("""module process assert async_hooks buffer console constants crypto diagnostics_channel events path perf_hooks punycode querystring readline stream string_decoder sys
    test timers tty url util zlib trace_events domain""".split())
MODULES = {
    "network": "http https http2 net tls dgram dns quic", "files": "fs sqlite", "programs": "child_process cluster", "host": "os v8",
    "code": "vm repl inspector worker_threads", "native": "wasi ffi",
}
MODULES = {m: kind for kind, names in MODULES.items() for m in names.split()}
OUTSIDE = {
    "network": "axios node-fetch got request superagent undici ws socket.io socket.io-client cross-fetch isomorphic-fetch whatwg-fetch follow-redirects needle phin ky ofetch "
               "https-proxy-agent http-proxy-agent socks-proxy-agent agent-base express koa fastify @grpc/grpc-js puppeteer playwright playwright-core nodemailer pg mysql mysql2 redis ioredis mongodb "
               "node-fetch-native make-fetch-happen minipass-fetch npm-registry-fetch proxy-agent openai @anthropic-ai/sdk eventsource @octokit/rest @octokit/request jsdom",
    "files": "fs-extra graceful-fs glob fast-glob globby rimraf mkdirp chokidar del make-dir write-file-atomic tmp find-up locate-path path-exists load-json-file read-pkg tar unzipper adm-zip "
             "memfs vinyl-fs enhanced-resolve resolve tinyglobby cosmiconfig lilconfig dotenv lmdb",
    "programs": "execa cross-spawn shelljs open spawn-command npm-run-path tinyexec zx nano-spawn foreground-child node-pty",
    "native": "bindings node-gyp-build node-addon-api nan node-pre-gyp @mapbox/node-pre-gyp prebuild-install ffi-napi node-gyp koffi",
    "code": "esm jiti vm2 tsx ts-node import-fresh",
}
OUTSIDE = {m: kind for kind, names in OUTSIDE.items() for m in names.split()}
GLOBALS = {                          # names that scripts have without asking for them
    "XMLHttpRequest": "network", "WebSocket": "network", "EventSource": "network", "RTCPeerConnection": "network", "WebTransport": "network", "importScripts": "network",
    "localStorage": "storage", "sessionStorage": "storage", "indexedDB": "storage", "cookieStore": "storage", "ActiveXObject": "programs",
}
HOLDERS = {"window", "globalThis", "global", "self", "root", "globalObject", "_global", "top"}

IDENT = r"(?:[A-Za-z_$\u0080-\U0010ffff]|\\u(?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]+\}))(?:[\w$\u0080-\U0010ffff]|\\u(?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]+\}))*"
TOKEN = re.compile(r"""
    (?P<space>[\s\ufeff]+|//[^\n\r\u2028\u2029]*|/\*(?:[^*]|\*(?!/))*\*/)
  | (?P<word>\#?""" + IDENT + r""")
  | (?P<number>(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?)n?)
  | (?P<string>"(?:[^"\\\n\r]|\\(?:\r\n|[\s\S]))*"|'(?:[^'\\\n\r]|\\(?:\r\n|[\s\S]))*')
  | (?P<tick>`)
  | (?P<sign>=>|\.\.\.|\?\.(?!\d)|[{}()\[\];,<>+\-*%&|^!~?:=.@/\#])
""", re.X)
REGEX = re.compile(r"/(?![*/])(?:[^\\/\[\n\r]|\\[^\n\r]|\[(?:[^\]\\\n\r]|\\[^\n\r])*\])+/[A-Za-z]*")
TEMPLATE = re.compile(r"(?:[^`\\$]|\\[\s\S]|\$(?!\{))*")
BEFORE_REGEX = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else", "yield", "await", "default", "extends"}
ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]{1,6})\}|(\r\n|[\s\S]))")
PLAIN = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": "", "\r\n": "", "\r": ""}


class Lost(Exception):
    """The text isn't JavaScript that this can split."""


def plain(text):
    """A string's value, with its escapes read."""
    if "\\" not in text:
        return text

    def one(m):
        code = m[1] or m[2] or m[3]
        if code:
            n = int(code, 16)
            return chr(n) if n < 0x110000 else ""
        return PLAIN.get(m[4], m[4])
    return ESCAPE.sub(one, text)


def split(text):
    """[(kind, value, position)] where kind is word, number, string, template, regex or sign. Raises Lost."""
    out, at, end, inside = [], 0, len(text), []      # `inside` holds "`" for each template whose ${ } is open, and "{" for each brace, "(" and so on
    closed_block, parens = True, []                                      # for each open (, whether it belongs to if, while, for or with
    opened = -1                                      # len(out) just after a ${, where a / starts a regular expression
    last_paren = False                               # whether the ) just closed belonged to one of those
    if text.startswith("#!"):
        at = text.find("\n")
        at = end if at < 0 else at
    match = TOKEN.match

    def template(at):
        start = at
        m = TEMPLATE.match(text, at)
        at = m.end()
        if at >= end:
            raise Lost("a template that never ends")
        piece = plain(m[0])
        if text[at] == "`":
            return piece, at + 1, True, start
        return piece, at + 2, False, start

    while at < end:
        c = text[at]
        if c == "/" and text[at + 1:at + 2] not in ("/", "*"):
            kind, value = (out[-1][0], out[-1][1]) if out else (None, None)
            divides = (kind in ("number", "string", "regex", "template") or kind == "word" and (value not in BEFORE_REGEX or len(out) > 1 and out[-2][1] in (".", "?."))
                       or kind == "sign" and (value == "]" or value == ")" and not last_paren or value == "}" and not closed_block))
            if not divides or len(out) == opened:
                m = REGEX.match(text, at)
                if not m:
                    raise Lost("a / that it can't place")
                out.append(("regex", "", at))
                at = m.end()
                continue
            out.append(("sign", "/", at))
            at += 1
            continue
        m = match(text, at)
        if not m:
            raise Lost(f"a sign it doesn't know: {c!r}")
        kind = m.lastgroup
        if kind == "space":
            at = m.end()
            continue
        if kind == "tick":
            piece, at, done, start = template(m.end())
            out.append(("template", piece if done else None, start))
            if not done:
                inside.append("`")
                opened = len(out)
            continue
        value = m[0]
        if kind == "string":
            value = plain(value[1:-1])
        elif kind == "sign":
            if value == "(":
                parens.append(bool(out) and out[-1][0] == "word" and out[-1][1] in ("if", "while", "for", "with") and not (len(out) > 1 and out[-2][1] == "."))
            elif value == ")":
                last_paren = parens.pop() if parens else False
            elif value == "{":
                before = out[-1] if out else ("sign", ";")
                # a brace after one of these opens a block; after = ( , [ : ? return and so on it opens an object
                inside.append("{" if before[1] in (")", ";", "{", "}", "=>", "else", "do", "try", "finally") or before[0] == "word" and before[1] not in BEFORE_REGEX else "[")
            elif value == "}":
                if inside and inside[-1] == "`":     # back in the text of a template
                    piece, at, done, start = template(m.end())
                    out.append(("template", None, start))
                    if done:
                        inside.pop()
                    else:
                        opened = len(out)
                    continue
                closed_block = (inside.pop() if inside else "{") == "{"
        elif kind == "word" and "\\u" in value:
            value = plain(value)
            if value.isascii():                      # spelled that way to hide it
                kind = "escaped"
        out.append((kind, value, m.start()))
        at = m.end()
    if inside and "`" in inside:
        raise Lost("a template that never ends")
    return out


BRACKETS = {"(": ")", "[": "]", "{": "}"}


def matching(tokens):
    """{index of an opening bracket: index of the one that closes it}"""
    out, open_ = {}, []
    for i, (kind, value, _) in enumerate(tokens):
        if kind == "sign":
            if value in BRACKETS:
                open_.append(i)
            elif value in ")]}" and open_:
                out[open_.pop()] = i
    return out


def base(name):
    parts = name.split("/")
    return "/".join(parts[:2]) if name.startswith("@") else parts[0]


SCRAMBLED = re.compile(r"\b_0x[0-9a-f]{4,6}\b")
DECODES = {"atob", "fromCharCode", "unescape", "decodeURIComponent"}


def read_text(found, path, text, own="", relative=None):
    """Adds what one file can reach to `found`. Relative paths that it asks for are added to `relative`."""
    try:
        t = split(text)
    except Lost as e:
        found.add("hidden", f"a file this can't read ({e})", path)
        return
    n, close = len(t), matching(t)
    starts = [m.start() for m in re.finditer("\n", text)]

    def line(i):
        return bisect.bisect_left(starts, t[i][2]) + 1

    def hit(kind, what, i):
        found.add(kind, what, path, line(i))

    def val(i):
        return t[i][1] if 0 <= i < n else None

    def kind(i):
        return t[i][0] if 0 <= i < n else None

    def text_at(i):
        return t[i][1] if kind(i) in ("string", "template") else None

    # names that the file declares itself, so its own fetch() isn't the browser's
    mine = set()
    for i in range(n):
        if kind(i) == "word" and val(i) in ("function", "class", "var", "let", "const", "import") and val(i - 1) != ".":
            j = i + 1
            if val(j) == "*":
                j += 1
            if kind(j) == "word":
                mine.add(val(j))
            if val(i) in ("var", "let", "const", "import"):       # const { a, b: c } = …, let x, y
                stop = min(n, i + 400)
                k = j
                if val(k) in ("{", "["):
                    stop = close.get(k, k)
                    while k < stop:
                        if kind(k) == "word" and val(k + 1) in (",", "}", "]", "="):
                            mine.add(val(k))
                        k += 1
            if val(i) == "function":
                while j < n and val(j) != "(":
                    j += 1
                    if j > i + 4:
                        break
                for k in range(j, close.get(j, j)):
                    if kind(k) == "word" and val(k - 1) in ("(", ",", "...", "{") :
                        mine.add(val(k))

    requires, processes = {"require"}, {"process"}
    for i in range(n):
        if val(i) == "process" and kind(i) == "word" and val(i - 1) == "=" and kind(i - 2) == "word" and val(i + 1) not in (".", "?.", "["):
            processes.add(val(i - 2))                     # const p = process
        if val(i) == "createRequire" and val(i + 1) == "(" and i + 1 in close:
            j = i - 1 if val(i - 1) != "." else i - 3
            after = close[i + 1] + 1
            if val(j) == "=" and kind(j - 1) == "word":
                requires.add(val(j - 1))
            elif val(after) == "(" or val(after) == "." and val(after + 1) == "resolve":
                pass                                      # createRequire(here)("name"): looked at below
            elif val(i - 1) != "function":
                found.add("hidden", "makes its own require", path, line(i))
        if text_at(i) in ("process", "node:process"):
            if val(i - 1) == "from" and kind(i - 2) == "word" and val(i - 3) in ("import", "as"):
                processes.add(val(i - 2))
            elif val(i - 1) == "from" and val(i - 2) == "}" and any(val(j) in ("env", "getBuiltinModule", "binding") for j in range(max(0, i - 40), i) if j > max([x for x in range(max(0, i - 40), i) if val(x) == "import"], default=i)):
                hit("env", "process.env", i)
            elif val(i - 1) == "(" and val(i - 2) == "require" and val(i - 3) == "=" and kind(i - 4) == "word":
                processes.add(val(i - 4))
            elif val(i - 1) == "(" and val(i - 2) == "require" and val(i - 3) == "=" and val(i - 4) == "}" and any(val(j) in ("env", "getBuiltinModule", "binding") for j in range(max(0, i - 40), i)):
                hit("env", "process.env", i)
    mine -= processes

    def module(name, i):
        if name.startswith((".", "/")) or name.startswith("#"):
            if relative is not None and name.startswith("."):
                relative.append(posixpath.normpath(posixpath.join(posixpath.dirname(path), name)))
            return
        if re.match(r"(?:https?|data|blob):", name):
            return hit("network" if name.startswith("http") else "code", f"loads {name[:60]}", i)
        bare = name.removeprefix("node:")
        top = bare.split("/")[0]
        if (top in PURE or top in MODULES) and (name.startswith("node:") or base(bare) == top):
            k = MODULES.get(top)
            if name.endswith("/") and not name.startswith("node:"):
                k = None                                  # "punycode/" means the npm package
            if k:
                hit(k, top, i)
            return
        b = base(name)
        if b == own or name.startswith("file:"):
            return
        found.package(b, path, line(i))
        if b in OUTSIDE:
            hit(OUTSIDE[b], f"through {b}", i)

    for i in range(n):
        k, v, _ = t[i]
        prev, nxt = val(i - 1), val(i + 1)
        if k == "string" or k == "template":
            if v in ("constructor", "eval", "Function") and prev == "[" and nxt == "]" and kind(i - 2) in ("word", "string", "sign", "template") and val(i - 2) not in ("=", "(", ",", ":", "[", "return") and val(i + 2) in ("(", "[", "."):
                hit("hidden", f'["{v}"]', i)
            elif prev == "[" and nxt == "]" and (v == "require" and val(i - 2) == "module" or v in ("process", "require") and val(i - 2) in HOLDERS):
                hit("hidden", f'["{v}"]', i)
            elif v is not None and prev == "[" and nxt == "]" and val(i - 2) in HOLDERS | {"process", "module"}:
                named(v, i, hit, val, t) if v in GLOBALS or v == "fetch" else hit("env", 'process["env"]', i) if val(i - 2) == "process" and v == "env" else None
            continue
        if k == "escaped":
            hit("hidden", "a name spelled in escapes", i)
        if k != "word":
            continue
        member = prev in (".", "?.")
        owner = val(i - 2) if member else None
        key = nxt == ":" and prev in ("{", ",") or (nxt == "(" and prev in ("{", "}", ",", ";", "async", "get", "set", "static", "*") and val(close.get(i + 1, n) + 1) == "{")
        if key:
            continue
        if (v in HOLDERS or v in processes or v == "module") and not member and v not in mine:
            at = i + 1 if nxt == "[" else i + 2 if nxt == "?." and val(i + 2) == "[" else None
            if at and not (close.get(at) == at + 2 and (kind(at + 1) == "number" or text_at(at + 1) is not None)):
                hit("hidden", f"picks from {v} while it runs", i)
            if prev == "=" and val(i - 2) == "}" and nxt not in (".", "?.", "["):          # const { env } = process
                j = i - 2
                while j > 0 and close.get(j) != i - 2 and i - j < 200:
                    j -= 1
                for x in range(j + 1, i - 2):
                    if kind(x) == "word" and val(x - 1) in ("{", ","):
                        if val(x) == "env" and v in processes:
                            hit("env", "process.env", x)
                        elif v in processes and val(x) in ("binding", "dlopen", "getBuiltinModule", "mainModule") or v == "module" and val(x) == "require" or v in HOLDERS and val(x) in ("process", "require", "eval", "Function"):
                            hit("hidden", f"{v}.{val(x)}", x)
                        elif v in HOLDERS and (val(x) == "fetch" or val(x) in GLOBALS):
                            named(val(x), x, hit, val, t)
            if prev == "(" and val(i - 3) in (".", "?.") and val(i - 4) in ("Reflect", "Object") and val(i - 2) in ("get", "apply", "construct", "getOwnPropertyDescriptor", "getOwnPropertyDescriptors", "entries", "values"):
                hit("hidden", f"picks from {v} while it runs", i)
        if v == "createRequire" and nxt == "(" and val(close.get(i + 1, n) + 1) == "(":
            name = text_at(close[i + 1] + 2)
            module(name, i) if name is not None else hit("hidden", "asks for a module chosen while it runs", i)
        elif v in requires and not member:
            if nxt == "(" or nxt == "?." and val(i + 2) == "(":
                a = i + 2 if nxt == "(" else i + 3
                name = text_at(a)
                if name is not None and val(a + 1) in (")", ","):
                    module(name, i)
                elif not dead(t, i) and v not in mine or v != "require":
                    hit("hidden", "asks for a module chosen while it runs", i)
            elif nxt in (".", "?."):
                m = val(i + 2)
                if m == "resolve" and text_at(i + 4) is None and val(i + 3) == "(" and "require" not in mine:
                    pass
                elif m in ("extensions", "cache", "main") and val(i + 4) == "require":
                    hit("hidden", f"require.{m}", i)
            elif prev == "," and nxt == ")" and val(i + 2) == "(" and val(i - 2) in ("0", "1"):                     # (0, require)("x")
                name = text_at(i + 3)
                module(name, i) if name is not None else hit("hidden", "asks for a module chosen while it runs", i)
            elif prev != "typeof" and v not in mine and not dead(t, i) and prev not in ("function", "{", ",", "(") and nxt not in ("in", "&&", "?", "=", ",", ")", "}", "===", "!"):
                hit("hidden", "hands require on as a value", i)
        elif v == "require" and member and owner == "module" and nxt == "(":
            name = text_at(i + 2)
            module(name, i) if name is not None else hit("hidden", "asks for a module chosen while it runs", i)
        elif v == "import" and not member:
            if nxt == "(":
                name = text_at(i + 2)
                if name is not None and val(i + 3) in (")", ","):
                    module(name, i)
                elif not (kind(i + 2) == "template" and t[i + 2][1] is None and text[t[i + 2][2]:t[i + 2][2] + 1] == "."):
                    hit("hidden", "asks for a module chosen while it runs", i)
            elif kind(i + 1) == "string":
                module(nxt, i)
        elif v == "from" and kind(i + 1) == "string" and not member and (prev in ("}", "*") or kind(i - 1) == "word"):
            module(nxt, i)
        elif v == "eval" and nxt == "(" and (not member and "eval" not in mine or owner in HOLDERS):
            hit("code", "eval", i)
            decoded(found, t, i + 1, close, path, line)
        elif v == "Function" and nxt == "(" and prev not in ("instanceof", "typeof") and (not member or owner in HOLDERS) and "Function" not in mine:
            if not (text_at(i + 2) is not None and re.fullmatch(r"\s*return\s+this;?\s*", text_at(i + 2)) and val(i + 3) == ")"):
                hit("code", "Function", i)
                decoded(found, t, i + 1, close, path, line)
        elif v in ("Function", "eval") and v not in mine and (not member or owner in HOLDERS) and nxt in (";", ",", ")", "}") and (
                val(i - 1 if not member else i - 3) == "=" or prev == "(" and val(i - 3) == "." and val(i - 4) == "Reflect" or v == "eval" and nxt == ")" and prev == "," and val(i + 2) == "("):
            hit("code", f"{v}, under another name", i)
        elif v == "constructor" and member and (nxt == "(" and (kind(i + 2) in ("string", "template") or val(i - 3) in (")", "]")) and owner in ("constructor", ")", "]")):
            hit("hidden", "makes code through .constructor", i)
        elif v in processes and (not member or owner in HOLDERS) and v not in mine and nxt in (".", "?."):
            m = val(i + 2)
            if m == "env":
                name = val(i + 4) if val(i + 3) in (".", "?.") else text_at(i + 4) if val(i + 3) == "[" else None
                if name != "NODE_ENV":
                    hit("env", f"process.env.{name}" if name and re.fullmatch(r"\w{1,50}", name) else "process.env", i)
            elif m in ("binding", "dlopen", "_linkedBinding"):
                hit("native", f"process.{m}", i)
            elif m == "getBuiltinModule":
                name = text_at(i + 4)
                module(name if name.startswith("node:") else "node:" + name, i) if name else hit("hidden", "asks for a module chosen while it runs", i)
            elif m in ("mainModule",):
                hit("hidden", f"process.{m}", i)
            elif m == "kill" and text_at(i + 5) is None and val(i + 5) != "0":
                hit("programs", "process.kill", i)
        elif v in ("setTimeout", "setInterval") and nxt == "(" and kind(i + 2) in ("string", "template") and v not in mine:
            hit("code", f"{v} with text to run", i)
        elif v in ("Image", "Worker", "SharedWorker") and prev == "new" and v not in mine:
            hit("network" if v == "Image" else "code", f"new {v}", i)
        elif v == "createElement" and owner in ("document", "doc", "ownerDocument") and nxt == "(" and str(text_at(i + 2)).lower() in ("script", "iframe", "img"):
            hit("network", f"adds <{text_at(i + 2).lower()}> to the page", i)
        elif v == "cookie" and member and owner in ("document", "doc"):
            hit("storage", "document.cookie", i)
        elif v == "sendBeacon" and member:
            hit("network", "navigator.sendBeacon", i)
        elif v == "fetch" or v in GLOBALS:
            if (not member or owner in HOLDERS) and v not in mine:
                if prev in ("typeof", "function", "class") or member and val(i - 3) == "typeof":
                    continue
                if v == "fetch" and not (nxt in ("(", ")", ",", ";", ".", "}", "?.") or val(i - 1) in ("=", "||", "??", "|")):
                    continue
                named(v, i, hit, val, t)
        elif v in ("WebAssembly",) and not member and "WebAssembly" not in mine and nxt == "." and val(i + 2) in ("instantiate", "instantiateStreaming", "Module", "compile", "Instance"):
            hit("native", "WebAssembly", i)
    if len(set(SCRAMBLED.findall(text[:400_000]))) >= 20:
        found.add("hidden", "scrambled on purpose, with names like _0x3fa1", path, 1)


def named(v, i, hit, val, t):
    hit(GLOBALS.get(v, "network"), v, i)


def dead(t, i):
    """`typeof require === "function" && require` at the top of a browserify bundle: the bundle's own loader."""
    return any(t[j][1] == "typeof" for j in range(max(0, i - 6), i))


def decoded(found, t, start, close, path, line):
    """eval( … atob(…) … ): code that was scrambled first."""
    stop = close.get(start, start)
    for j in range(start, min(stop, start + 60)):
        if t[j][0] == "word" and (t[j][1] in DECODES or t[j][1] == "from" and any(x[1] in ("base64", "hex") for x in t[j:j + 12])):
            if t[j][1] == "decodeURIComponent" or t[j + 1][1] != "(" and t[j][1] != "fromCharCode":
                continue
            found.flag("Runs code that it first decodes from scrambled text", path, line(j))
            return


# ---- a whole package ----
CODE = (".js", ".cjs", ".mjs", ".jsx", ".ts", ".cts", ".mts", ".tsx")
TYPES = (".d.ts", ".d.cts", ".d.mts")
NATIVE = re.compile(r"\.(?:node|wasm|so|dll|dylib|exe)$", re.I)
ASIDE = {"test", "tests", "__tests__", "spec", "specs", "example", "examples", "doc", "docs", "benchmark", "benchmarks", "bench", "perf", "demo", "demos", "fixtures", ".github", "coverage", "website"}
ASIDE_FILE = re.compile(r"(?:^|[./-])(?:test|tests|spec|bench|benchmark|stories|config|conf)\.[cm]?[jt]sx?$|^(?:gruntfile|gulpfile|karma\.conf|\.eslintrc|webpack\.config|rollup\.config)", re.I)
AT_INSTALL = ("preinstall", "install", "postinstall")


def wanted(path):
    return path.endswith(CODE) and not path.endswith(TYPES) or path.count("/") <= 1 and path.endswith("package.json") or "." not in path.rsplit("/", 1)[-1] or path.endswith((".sh", "binding.gyp"))


def package(found, files, _wheel, danger):
    """Reads an npm package's files. `danger(found, path, text)` looks for known-bad patterns in the code that runs at install."""
    root = next((p.split("/")[0] for p in files), "package")
    inside = {p.split("/", 1)[1] if "/" in p else p: b for p, b in files.items()}
    try:
        manifest = json.loads((inside.get("package.json") or b"{}").decode("utf-8-sig", "replace"))
        manifest = manifest if isinstance(manifest, dict) else {}
    except (ValueError, RecursionError):
        manifest = {}
    own = manifest.get("name") if isinstance(manifest.get("name"), str) else ""
    bins = manifest.get("bin")
    bins = [bins] if isinstance(bins, str) else list(bins.values()) if isinstance(bins, dict) else []
    bins = {posixpath.normpath(b) for b in bins if isinstance(b, str)}
    code = {p: b for p, b in inside.items() if p.endswith(CODE) and not p.endswith(TYPES) or p in bins and not p.endswith((".sh", ".json"))}
    if any(p.endswith((".js", ".cjs", ".mjs")) for p in code):
        code = {p: b for p, b in code.items() if not re.search(r"\.[cm]?tsx?$", p)}     # the same code before it was turned into JavaScript; Node won't run it from here
    aside = {p for p in code if (p.split("/")[0] in ASIDE or ASIDE_FILE.search(p.rsplit("/", 1)[-1])) and p not in bins}
    texts, lines, read, todo = {}, 0, set(), [p for p in code if p not in aside]

    # install scripts first: these run on the computer of everyone who installs the package
    scripts = manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}
    runs = {k: scripts[k] for k in AT_INSTALL if isinstance(scripts.get(k), str) and scripts[k].strip()}
    if "binding.gyp" in inside and "install" not in runs and "preinstall" not in runs:
        runs["install"] = "node-gyp rebuild"
    for k, command in runs.items():
        found.add("install", f"{k}: {command[:60]}", "package.json")
        danger(found, "package.json", command)
        for word in re.findall(r"[\w@./-]+", command):
            p = posixpath.normpath(word)
            for q in (p, p + ".js", p + "/index.js", p + ".cjs", p + ".mjs"):
                if inside.get(q):
                    scratch, text = type(found)(), inside[q].decode("utf-8", "replace")
                    if q.endswith(".sh"):
                        danger(found, q, text)
                        break
                    read_text(scratch, q, text, own)
                    for kind in ("network", "programs", "code", "hidden"):
                        for place in scratch.reach.get(kind, {}).get("places", []):
                            found.add("install", f"its install script uses {place['what']}", q, place["line"])
                    if any("scrambled" in p["what"] for p in scratch.reach.get("hidden", {}).get("places", [])):
                        found.flag("Its install script is scrambled on purpose", q, 1)
                    danger(found, q, text)
                    todo.append(q)
                    aside.discard(q)
                    code[q] = inside[q]
                    break
    while todo:
        p = todo.pop()
        if p in read:
            continue
        read.add(p)
        if code[p] is None:
            found.add("hidden", "a file too long to read", p)
            continue
        text, asks = code[p].decode("utf-8", "replace"), []
        if "." not in p.rsplit("/", 1)[-1] and not re.match(r"#!.*\b(?:node|bun|deno)\b", text):
            continue
        lines += text.count("\n")
        read_text(found, p, text, own, asks)
        for q in asks:                                   # a test file that the package's own code uses counts after all
            for full in (q, q + ".js", q + ".cjs", q + ".mjs", q + ".ts", q + "/index.js"):
                if full in aside and full not in read:
                    todo.append(full)
    for p in inside:
        if NATIVE.search(p):
            found.add("native", p.rsplit("/", 1)[-1], p)
    return {"files": len(read), "lines": lines}
