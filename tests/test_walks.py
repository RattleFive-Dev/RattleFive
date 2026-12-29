"""What a shared walk and a stored watch list may hold, tried in Node. Both come from outside: a link from a stranger, or this browser's storage."""
import json
import pathlib
import shutil
import subprocess
import unittest

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Walks(unittest.TestCase):
    def js(self, code):
        got = subprocess.run(["node", "-e", f"const {{ Walks: W }} = require({json.dumps(str(WEB / 'walks.js'))}), {{ Watching: T }} = require({json.dumps(str(WEB / 'watch.js'))}); console.log(JSON.stringify((() => {{ {code} }})()))"], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        return json.loads(got.stdout)

    def test_there_and_back(self):
        a, b = self.js('const w = { t: "Größe 🐍", n: "n", v: "fly", m: "2025-12", s: [["r", "adler2", "one"], ["j", "@types/node", ""], ["p", "zope.interface", ""]] }; return [w, W.unpack(W.pack(w))];')
        self.assertEqual(a, b)

    def test_what_a_link_may_hold(self):
        got = self.js("""return [
          W.clean({ t: "<img src=x onerror=alert(1)>", s: [["r", "ok", "a\\u0000b\\u202Ec\\nd"]] }),
          W.clean({ s: [["r", "../x", ""], ["r", "javascript:alert(1)", ""], ["x", "ok", ""], ["constructor", "ok", ""], ["j", "a/b/c", ""], "r", null, ["r", 5, ""]] }),
          W.clean({ v: "evil", m: "2025-13", color: "red", s: [["p", "six", 5]] }), W.clean(null), W.clean([]), W.clean({ s: "x" }),
          W.clean({ t: "x".repeat(999), s: Array(99).fill(["r", "a", "y".repeat(999)]) }).s.length, W.unpack("1." + "A".repeat(9000)), W.unpack("2.e30"), W.unpack("1.!!"), W.unpack("1._w"), W.unpack(null), W.saved("{"), W.saved("[1]")];""")
        self.assertEqual(got[0]["s"], [["r", "ok", "a b c d"]])
        self.assertEqual(got[0]["t"], "<img src=x onerror=alert(1)>")                 # it's only ever written as text
        self.assertIsNone(got[1])
        self.assertEqual(got[2], {"t": "A walk", "n": "", "v": "walk", "m": "", "s": [["p", "six", ""]]})
        self.assertEqual(got[3:], [None, None, None, 30, None, None, None, None, None, [], []])

    def test_nothing_writes_html(self):
        for f in ("walks.js", "watch.js"):
            text = (WEB / f).read_text("utf-8")
            for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
                self.assertNotIn(word, text)
        self.assertEqual((WEB / "watch.js").read_text("utf-8").count("fetch("), 2)       # the settings and the same file for everybody

    def test_the_watch_list(self):
        got = self.js("""const x = (name, version, answer) => ({ name, version, answer, since: 1 });
          const items = { "rust:a": x("a", "1.0.0", "verified"), "rust:b": x("b", "1.0.0", "waiting"), "rust:c": x("c", "1.0.0", "verified"), "python:a-b": x("A_b", "1", "proved"), "rust:constructor": x("constructor", "1", "held") };
          const kept = T.parse(JSON.stringify({ v: 1, items: { ...items, "ruby:a": x("a", "1", "x"), "rust:z": x("y", "1", "x"), "rust:q": { name: "q" } } }));
          return [Object.keys(kept), T.compare(kept, { rust: { a: ["1.1.0", "waiting"], b: ["1.0.0", "verified"], c: ["1.0.0", "verified"] }, python: { "a-b": ["1", "proved"] } }).map((r) => [r.key, r.news]), T.parse("x"), T.parse('{"v":2}')];""")
        self.assertEqual(got[0], ["rust:a", "rust:b", "rust:c", "python:a-b", "rust:constructor"])
        self.assertEqual(sorted(map(tuple, got[1])), [("python:a-b", ""), ("rust:a", "version"), ("rust:b", "answer"), ("rust:c", ""), ("rust:constructor", "gone")])
        self.assertEqual(got[2:], [{}, {}])


if __name__ == "__main__":
    unittest.main()
