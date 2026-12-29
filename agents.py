"""The MCP server at /mcp, for AI agents: they can ask what we know about a package before they install it. No sign-in; nothing is kept.

It speaks the 2026-07-28 revision of the Model Context Protocol, where every request stands alone, and the ones before it that begin with
`initialize`. Answers hold our own words, package names, versions and numbers. They never repeat text that a package's author wrote, such
as a description or a file's name, because an agent could take that for an instruction.
"""
import json
import re
import threading
import time

from reach import sources
from reach.kinds import KINDS

MODERN, LEGACY = ("2026-07-28",), ("2025-11-25", "2025-06-18", "2025-03-26")
ABOUT = {"name": "rattle5", "title": "Rattle 5", "version": "1.0.0"}
META = "io.modelcontextprotocol/"
MOST_PACKAGES = 300
WAIT = 20                      # seconds that a new check is waited for
WAITING = threading.BoundedSemaphore(24)
LANGUAGES = {"rust": "crates.io", "python": "PyPI", "javascript": "npm"}
INSTRUCTIONS = ("Rattle 5 reads public packages and never runs them. Before you add a dependency, call check_package. For a whole lock file, call check_project. "
                "Rust packages may be verified: Rattle's compiler proved that they have no undefined behaviour. Python and JavaScript packages get a reach check, which is a reading and not a proof: "
                "whether the code uses the network, files, other programs and so on, and what is new since the release before. A few of them also have a proof by Quixote or Hail, our own tools, for that very release; the proved field says so. No answer here means that a package is safe.")
RUST = {
    "verified": "Verified: Rattle's compiler proved that this version has no undefined behaviour, whatever the input. It can still panic or give a wrong answer.",
    "passed": "Rattle's compiler passed it, but we don't count it as verified.", "turned_down": "Turned down: it uses something Rattle's compiler doesn't accept yet. That isn't a sign of a bug.",
    "waiting": "The scan didn't flag it. It hasn't been through Rattle yet.", "held": "The scan didn't flag it. It can't go through Rattle yet.",
    "flagged": "Flagged: the scan found something that a person should look at. That isn't proof of malware."}
REACH = {
    "flagged": "Flagged: something in it needs a person to look before you install it.", "reaches": "Its own code reaches outside itself. The list says how.",
    "unclear": "We can't tell: some of it can't be read or followed.", "leans": "Its own code keeps to itself, as far as we can read. It uses other packages, which may not.",
    "closed": "It keeps to itself, as far as we can read: no network, files, other programs or environment variables."}
PROVED = {lang: f"{by}, our own tool, proved on the release named here that {how}, and calling anything in it, can't use the network, files, other programs or environment variables{but}, unless the code calling it hands it something that can. "
                "It leaves out tests and command-line programs. Nobody outside the project has reviewed the method, and it doesn't mean that the package is safe."
          for lang, by, how, but in (("python", "Quixote", "importing it", ""), ("javascript", "Hail", "loading it in Node", " (apart from reading NODE_ENV)"))}

NAME = {"type": "string", "minLength": 1, "maxLength": 214}
LANGUAGE = {"type": "string", "enum": list(LANGUAGES), "description": "rust for crates.io, python for PyPI, javascript for npm"}
READS = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
TOOLS = [
    {"name": "check_package", "title": "Check a package",
     "description": "What we know about one package from crates.io, PyPI or npm: the result, what its code can reach, what is new since the release before, and known security reports. "
                    "If we haven't read it yet, it is lined up and read now, which usually takes a few seconds. Call this before you add a dependency.",
     "inputSchema": {"type": "object", "properties": {"language": LANGUAGE, "name": {**NAME, "description": "The package's name in its registry, such as requests or @babel/core"}},
                     "required": ["language", "name"], "additionalProperties": False}, "annotations": READS},
    {"name": "check_project", "title": "Check a project's packages",
     "description": f"Looks up to {MOST_PACKAGES} packages of one language at the versions a project uses, for example from a lock file. It says which are flagged, which reach outside themselves and which we haven't read. "
                    "It lines nothing up: use check_package for one that is missing.",
     "inputSchema": {"type": "object", "properties": {"language": LANGUAGE, "packages": {
         "type": "array", "minItems": 1, "maxItems": MOST_PACKAGES, "items": {"type": "object", "properties": {"name": NAME, "version": {"type": "string", "maxLength": 100}}, "required": ["name"], "additionalProperties": False}}},
         "required": ["language", "packages"], "additionalProperties": False}, "annotations": READS},
    {"name": "find_packages", "title": "Find packages",
     "description": "Searches the packages we've read by a part of their name and by result, most used first. Handy for finding one that keeps to itself, or a verified Rust one.",
     "inputSchema": {"type": "object", "properties": {"language": LANGUAGE, "words": {"type": "string", "maxLength": 100, "description": "A part of the name"},
                     "result": {"type": "string", "enum": ["verified", "turned_down", "waiting", "flagged", "reaches", "unclear", "leans", "closed"],
                                "description": "Rust: verified, turned_down, waiting or flagged. Python and JavaScript: closed, leans, reaches, unclear or flagged"}},
                     "required": ["language"], "additionalProperties": False}, "annotations": READS},
]

# these answer from the dated record (history/) and the public record of the holders' rounds, and are there only when that part of the site is on
DATED = [
    {"name": "package_history", "title": "A package's versions and checks",
     "description": "When each version of a package came out, and what our checks said about exactly that version, with a number for each receipt. Give a month to see which version was the newest then.",
     "inputSchema": {"type": "object", "properties": {"language": LANGUAGE, "name": NAME, "month": {"type": "string", "maxLength": 7, "description": "Like 2025-12. Leave it out for now"}}, "required": ["language", "name"], "additionalProperties": False}, "annotations": READS},
    {"name": "read_receipt", "title": "Read a receipt",
     "description": "One recorded answer: which package and version, what checked it, when, the file's hash, and where the public copy is.",
     "inputSchema": {"type": "object", "properties": {"receipt": {"type": "string", "minLength": 16, "maxLength": 16}}, "required": ["receipt"], "additionalProperties": False}, "annotations": READS},
    {"name": "project_coverage", "title": "How much of a project is checked",
     "description": f"Counts how many of up to {MOST_PACKAGES} packages have a passing check at exactly the version given. Unknown ones stay in the total.",
     "inputSchema": {"type": "object", "properties": {"language": LANGUAGE, "packages": {"type": "array", "minItems": 1, "maxItems": MOST_PACKAGES, "items": {"type": "object", "properties": {"name": NAME, "version": {"type": "string", "maxLength": 100}}, "required": ["name", "version"], "additionalProperties": False}}},
                     "required": ["language", "packages"], "additionalProperties": False}, "annotations": READS},
    {"name": "vote_rounds", "title": "What holders picked",
     "description": "The public record of the votes on which Rust packages are checked first: the latest rounds that were counted, their picks at the version voted on, and what became of each. Votes never change a result.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}, "annotations": READS},
    {"name": "map_totals", "title": "Totals of the map at a moment",
     "description": "For one month: how many repositories we've read, and how many accounts had pull requests merged in them in the year before. Totals only, no names.",
     "inputSchema": {"type": "object", "properties": {"month": {"type": "string", "maxLength": 7, "description": "Like 2025-12. Leave it out for now"}}, "additionalProperties": False}, "annotations": READS},
]


class Problem(Exception):
    """An error in the protocol: a JSON-RPC code, an HTTP status and words."""

    def __init__(self, code, text, status=200, data=None):
        super().__init__(text)
        self.code, self.status, self.data = code, status, data


class Refused(Exception):
    """A tool can't do what was asked, in words that the agent can act on."""


def tidy(text):
    """A name or a version as we'd show it: only signs that names are made of."""
    return re.sub(r"[^A-Za-z0-9@/._+~!-]", "", str(text))[:214]


class Agents:
    def __init__(self, book, store, worker, site="https://rattlefive.com", past=None, rounds=None):
        self.book, self.store, self.worker, self.site, self.past, self.rounds = book, store, worker, site, past, rounds
        self.tools = TOOLS + (DATED if past else [])

    # ---- the tools ----
    def rust(self, name):
        ids = self.book.known("crate", name)
        if not ids:
            return None
        r = self.book.records[ids[0]]
        return {"language": "rust", "name": tidy(r["name"]), "version": tidy(r["version"]), "result": r["result"], "means": RUST[r["result"]], "downloads": r["downloads"],
                "other_versions_verified": [tidy(o["version"]) for o in self.book.other_releases(r["name"]) if o["result"] == "verified" and o["version"] != r["version"]][:20],
                "page": f"{self.site}/#/crate/{tidy(r['name'])}"}

    def reach(self, lang, name):
        r = self.store.one(lang, name)
        if not r:
            return None
        return {"language": lang, "name": tidy(r["name"]), "version": tidy(r["version"]), "result": r["result"], "means": REACH[r["result"]] + (f" {r['note']}" if r["note"] else ""),
                "reaches": [{"kind": k, "means": KINDS[k], "times": r["reach"][k]["count"]} for k in KINDS if k in r["reach"]],
                "flags": [f["title"] for f in r["flags"]],
                "proved": r["proved"] and {**r["proved"], "means": PROVED[lang]},
                "new_since": {"version": tidy(r["before"]), "kinds": [KINDS[k] for k in r["gained"]]} if r["before"] else None,
                "security_reports": r["advisories"], "uses": [{"name": tidy(n["name"]), "result": n["result"]} for n in r["needs"][:40]], "downloads_last_month": r["downloads"],
                "read_on": time.strftime("%Y-%m-%d", time.gmtime(r["at"])), "page": f"{self.site}/#/{lang}/{tidy(r['name'])}"}

    def known(self, lang, name):
        return self.rust(name) if lang == "rust" else self.reach(lang, name)

    def check_package(self, visitor, language, name):
        from scanner import asked
        name = name.strip()
        if not (asked.CRATE.fullmatch(name) if language == "rust" else sources.valid(language, name)):
            raise Refused(f"That can't be a name on {LANGUAGES[language]}.")
        found = self.known(language, name)
        if found:
            return found
        code, said = self.worker.asked.submit(visitor, "crate" if language == "rust" else language, name)
        if code == 429:
            raise Refused(said["error"])
        if WAITING.acquire(blocking=False):                  # so that a crowd of agents can't use up the server's threads
            try:
                until = time.time() + WAIT
                while time.time() < until and said and said["state"] in ("waiting", "scanning"):
                    time.sleep(0.4)
                    said = self.worker.asked.show(said["key"])
            finally:
                WAITING.release()
        if said and said["state"] == "failed":
            raise Refused(said["note"])
        found = self.known(language, name)
        return found or {"language": language, "name": tidy(name), "result": "not_read_yet", "means": "It's in line to be read. Call check_package again in a minute."}

    def check_project(self, _visitor, language, packages):
        asked = [[p["name"], p.get("version", "")] for p in packages]
        rows = self.book.versions(asked) if language == "rust" else self.store.versions(language, asked)
        out, counts = [], {}
        for (name, version), r in zip(asked, rows):
            result = r["result"] if r else "not_read_yet"
            counts[result] = counts.get(result, 0) + 1
            line = {"name": tidy(name), "version": tidy(version) or None, "result": result}
            if r and version and r["version"] != version:
                line["about_version"] = tidy(r["version"])
            if r and r.get("reach"):
                line["reaches"] = r["reach"]
            if r and r.get("gained"):
                line["new_in_that_version"] = r["gained"]
            out.append(line)
        first = ["flagged", "unclear", "reaches", "not_read_yet"]
        out.sort(key=lambda r: first.index(r["result"]) if r["result"] in first else len(first))
        words = RUST if language == "rust" else REACH
        return {"language": language, "counts": counts, "packages": out, "means": {k: words.get(k, "We haven't read this one.") for k in counts},
                "note": "Where about_version is given, the answer is about that version and not the one you use."}

    def find_packages(self, _visitor, language, words="", result=""):
        if result and result not in (RUST if language == "rust" else REACH):
            raise Refused(f"{result} isn't a result for {language}.")
        found = self.book.find(words, result) if language == "rust" else self.store.find(language, words, result)
        return {"language": language, "total": found["total"],
                "packages": [{"name": tidy(r["name"]), "version": tidy(r["version"]), "result": r["result"], "downloads": r["downloads"], **({"reaches": r["reach"]} if r.get("reach") else {})} for r in found["rows"][:30]]}

    # ---- the dated record ----
    def dated(self, act, *args, **more):
        from history.db import Unknown
        try:
            return act(*args, **more)
        except Unknown as e:
            raise Refused(str(e)) from None

    def package_history(self, _visitor, language, name, month=""):
        d = self.dated(self.past.package, language, name, month)
        rows = [{"version": tidy(r["version"]), "published": time.strftime("%Y-%m-%d", time.gmtime(r["at"])) if r.get("at") else None, "checks": [{"receipt": c["id"], "by": c["kind"], "answer": c["answer"], "on": time.strftime("%Y-%m-%d", time.gmtime(c["at"]))} for c in r["checks"]]} for r in [*d["undated"], *d["releases"]]]
        rows.sort(key=lambda r: not r["checks"])
        return {"language": language, "name": tidy(name), "newest_then": d["version_then"] and tidy(d["version_then"]), "month": d["month"], "versions": rows[:60], "versions_in_all": len(rows) + d["more"], "means": "A check is only about the version it names. Versions without one are unknown, which isn't a finding against them."}

    def read_receipt(self, _visitor, receipt):
        d = self.dated(self.past.proof, receipt)
        return {**{k: d[k] for k in ("id", "language", "kind", "answer", "sha256")}, "name": tidy(d["name"]), "version": tidy(d["version"]), "on": time.strftime("%Y-%m-%d", time.gmtime(d["at"])),
                "public_copy": "https://github.com/RattleFive-Dev/RattleFive/blob/main/" + d["file"], "page": f"{self.site}/#/receipt/{d['id']}"}

    def project_coverage(self, _visitor, language, packages):
        import coverage
        m = coverage.measure(language, sorted({(p["name"], p["version"]) for p in packages}), 0, self.dated(self.past.index))
        return {**{k: v for k, v in m.items() if k not in ("left_out", "unchecked")}, "unchecked": [tidy(x.replace(" ", "@")) for x in m["unchecked"]], "means": "Checked is about exact versions. It doesn't mean that the project is safe."}

    def vote_rounds(self, _visitor):
        now = self.rounds.now()
        return {"open_round": now["round"], "ends": now["closes_at"] and time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(now["closes_at"])), "counted": [
            {"round": r["round"], "votes": r["votes"], "note": r["reason"], "picks": [{"name": tidy(p["name"]), "version": tidy(p["version"]), "votes": p["votes"], "outcome": p["state"]} for p in r["picks"]]} for r in self.rounds.past(1, 10)["rounds"]]}

    def map_totals(self, _visitor, month=""):
        f = self.dated(self.past.frame, month=month)
        return self.past.about(f)

    def call(self, visitor, params):
        name, args = params.get("name"), params.get("arguments", {})
        tool = next((t for t in self.tools if t["name"] == name), None)
        if not tool:
            raise Problem(-32602, "Unknown tool")
        why = wrong(tool["inputSchema"], args)
        try:
            if why:
                raise Refused(why)
            out = getattr(self, name)(visitor, **args)
        except Refused as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}], "structuredContent": out, "isError": False}

    # ---- the protocol ----
    def handle(self, body, headers, visitor):
        """(HTTP status, answer or None) for one POST. `headers.get` finds a header whatever its case."""
        ident = body.get("id") if isinstance(body, dict) else None
        try:
            if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str) or not isinstance(body.get("params", {}), dict):
                raise Problem(-32600, "Send one JSON-RPC 2.0 request", 400)
            if "id" not in body:
                return 202, None                             # a notification, such as notifications/initialized
            if isinstance(ident, bool) or not isinstance(ident, (str, int)):
                ident = None
                raise Problem(-32600, "A request needs an id that is text or a whole number", 400)
            method, params = body["method"], body.get("params", {})
            meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
            version, header = meta.get(META + "protocolVersion"), headers.get("MCP-Protocol-Version")
            if version is None and (header is None or header in LEGACY):
                return 200, {"jsonrpc": "2.0", "id": ident, "result": self.legacy(method, params, visitor)}
            self.modern(method, params, meta, version, header, headers)
            return 200, {"jsonrpc": "2.0", "id": ident, "result": self.result(method, params, visitor)}
        except Problem as e:
            error = {"code": e.code, "message": str(e), **({"data": e.data} if e.data else {})}
            return e.status, {"jsonrpc": "2.0", **({"id": ident} if ident is not None else {}), "error": error}

    @staticmethod
    def modern(method, params, meta, version, header, headers):
        if header is None or header != version:
            raise Problem(-32020, "The MCP-Protocol-Version header and the version in _meta have to be there and match", 400)
        if version not in MODERN:
            raise Problem(-32022, "Unsupported protocol version", 400, {"supported": [*MODERN, *LEGACY], "requested": str(version)[:40]})
        if not isinstance(meta.get(META + "clientCapabilities"), dict):
            raise Problem(-32602, f"_meta needs {META}clientCapabilities", 400)
        if headers.get("Mcp-Method") != method:
            raise Problem(-32020, "The Mcp-Method header has to match the method", 400)
        if method == "tools/call" and headers.get("Mcp-Name") != params.get("name"):
            raise Problem(-32020, "The Mcp-Name header has to match the tool's name", 400)

    def result(self, method, params, visitor):
        stamp = {"resultType": "complete", "_meta": {META + "serverInfo": ABOUT}}
        if method == "server/discover":
            return {**stamp, "supportedVersions": [*MODERN, *LEGACY], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS, "ttlMs": 3_600_000, "cacheScope": "public"}
        if method == "tools/list":
            return {**stamp, "tools": self.tools, "ttlMs": 3_600_000, "cacheScope": "public"}
        if method == "tools/call":
            return {**stamp, **self.call(visitor, params)}
        raise Problem(-32601, "Method not found", 404)

    def legacy(self, method, params, visitor):
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}}, "serverInfo": ABOUT, "instructions": INSTRUCTIONS}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.tools}
        if method == "tools/call":
            return self.call(visitor, params)
        raise Problem(-32601, "Method not found")


def wrong(schema, value, where="arguments"):
    """What's wrong with the arguments, by the part of JSON Schema that the tools above use, or None."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            return f"{where} has to be an object."
        for k in schema.get("required", []):
            if k not in value:
                return f"{where} needs {k}."
        for k, v in value.items():
            if k not in schema["properties"]:
                return f"{where} has something this tool doesn't take. It takes: {', '.join(schema['properties'])}."
            why = wrong(schema["properties"][k], v, k)
            if why:
                return why
    elif kind == "array":
        if not isinstance(value, list) or not schema.get("minItems", 0) <= len(value) <= schema["maxItems"]:
            return f"{where} has to be a list of 1 to {schema['maxItems']}."
        for v in value:
            why = wrong(schema["items"], v, f"each of {where}")
            if why:
                return why
    elif not isinstance(value, str) or not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1000) or "enum" in schema and value not in schema["enum"]:
        return f"{where} has to be " + (f"one of: {', '.join(schema['enum'])}." if "enum" in schema else f"text of up to {schema.get('maxLength', 1000)} characters.")
    return None
