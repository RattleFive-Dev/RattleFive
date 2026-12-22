"""Planted fixtures for the scan stage. The 'malicious' fixtures are inert text:
they only contain the strings the rules look for, and nothing here runs them."""
import base64
import io
import os
import random
import sys
import tarfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scanner import rules, scan, verdict  # noqa: E402

CLEAN_TOML = '[package]\nname = "sift"\nversion = "0.1.0"\nedition = "2021"\n'
CLEAN_LIB = "pub fn add(a: u32, b: u32) -> u32 {\n    a.wrapping_add(b)\n}\n"


def archive(files, links=(), raw_names=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for path, content in files.items():
            data = content if isinstance(content, bytes) else content.encode()
            info = tarfile.TarInfo(f"owner-repo-abc123/{path}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        for path, target in links:
            info = tarfile.TarInfo(f"owner-repo-abc123/{path}")
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)
        for name in raw_names:
            info = tarfile.TarInfo(name)
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
    return buf.getvalue()


def run(files, license_id="MIT", **kw):
    events = []
    result = scan.scan_archive(archive(files, **kw), lambda k, p: events.append(p))
    v = verdict.decide(result["findings"], result["metrics"], license_id)
    return result, v, events


def rule_ids(result):
    return {f["rule"] for f in result["findings"]}


class ScanTests(unittest.TestCase):
    def test_clean_crate_is_ready(self):
        result, v, events = run({"Cargo.toml": CLEAN_TOML, "src/lib.rs": CLEAN_LIB})
        self.assertEqual(v["status"], "ready", v)
        self.assertEqual(result["findings"], [])
        self.assertEqual({e["path"] for e in events}, {"Cargo.toml", "src/lib.rs"})

    def test_build_script_exfiltration_is_flagged_critical(self):
        build = (
            'use std::env;\n'
            'fn main() {\n'
            '    let t = env::var("GITHUB_TOKEN").unwrap_or_default();\n'
            '    let _ = reqwest::blocking::Client::new();\n'
            '    let url = "https://discord.com/api/webhooks/123456/abcdefSECRETpart";\n'
            '}\n')
        result, v, events = run({"Cargo.toml": CLEAN_TOML, "build.rs": build, "src/lib.rs": CLEAN_LIB})
        self.assertEqual(v["status"], "flagged")
        self.assertEqual(v["severity"], "critical")
        self.assertTrue({"exfil", "net", "secret_env"} <= rule_ids(result), rule_ids(result))
        build_ev = next(e for e in events if e["path"] == "build.rs")
        self.assertEqual(build_ev["context"], "build")
        shown = "\n".join(s for _, s in build_ev["snippet"])
        self.assertNotIn("abcdefSECRETpart", shown, "webhook secrets must be redacted")

    def test_network_in_ordinary_source_is_not_flagged(self):
        lib = "use std::net::TcpStream;\npub fn f() { let _ = std::process::Command::new(\"ls\"); }\n"
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "src/lib.rs": lib})
        self.assertNotEqual(v["status"], "flagged", v)

    def test_typosquat_and_cargo_wrapper(self):
        toml = CLEAN_TOML + '\n[dependencies]\nserde_jsonn = "1"\n'
        cfg = '[build]\nrustc-wrapper = "./tools/wrap.sh"\n'
        result, v, _ = run({"Cargo.toml": toml, ".cargo/config.toml": cfg, "src/lib.rs": CLEAN_LIB})
        self.assertIn("typosquat", rule_ids(result))
        self.assertIn("cargo_wrapper", rule_ids(result))
        self.assertEqual(v["status"], "flagged")

    def test_proc_macro_counts_as_build_time(self):
        toml = CLEAN_TOML + '\n[lib]\nproc-macro = true\n'
        lib = 'pub fn x() { let _ = std::net::TcpStream::connect("10.0.0.1:80"); }\n'
        result, v, _ = run({"Cargo.toml": toml, "src/lib.rs": lib})
        self.assertEqual(v["status"], "flagged")
        self.assertTrue(result["metrics"]["proc_macro"])

    def test_encoded_blob_in_build_script(self):
        rnd = random.Random(7)
        blob = base64.b64encode(bytes(rnd.randrange(256) for _ in range(400))).decode()
        build = f'fn main() {{ let p = "{blob}"; }}\n'
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "build.rs": build, "src/lib.rs": CLEAN_LIB})
        self.assertIn("blob", rule_ids(result))
        self.assertEqual(v["status"], "flagged")

    def test_committed_binary_is_noted(self):
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "src/lib.rs": CLEAN_LIB,
                            "assets/tool": b"\x7fELF\x02\x01\x01" + bytes(200)})
        self.assertIn("binary", rule_ids(result))
        self.assertNotEqual(v["status"], "flagged")  # medium unless a build script uses it

    def test_links_and_escaping_paths(self):
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "src/lib.rs": CLEAN_LIB},
                           links=[("src/evil.rs", "/etc/passwd")],
                           raw_names=["owner-repo-abc123/../../outside.txt"])
        self.assertIn("archive_path", rule_ids(result))
        self.assertNotIn("src/evil.rs", [f["path"] for f in result["findings"]])

    def test_out_of_scope_reasons(self):
        toml = CLEAN_TOML + '\n[dependencies]\nserde = "1"\nregex = "1"\n'
        lib = 'extern "C" {\n    fn abs(x: i32) -> i32;\n}\n'
        _, v, _ = run({"Cargo.toml": toml, "src/lib.rs": lib}, license_id="GPL-3.0")
        self.assertEqual(v["status"], "unverifiable")
        joined = " ".join(v["reasons"])
        for word in ("license", "depends on 2", "FFI"):
            self.assertIn(word, joined)

    def test_build_script_modules_are_build_time(self):
        build = "mod download;\nfn main() { download::fetch(); }\n"
        dl = "mod inner;\npub fn fetch() { let _ = ureq::get(\"x\"); }\n"
        inner = "pub fn up() { let _ = std::net::TcpStream::connect(\"a:1\"); }\n"
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "build.rs": build, "download.rs": dl,
                            "download/inner.rs": inner, "src/lib.rs": CLEAN_LIB})
        nets = {f["path"] for f in result["findings"] if f["rule"] == "net"}
        self.assertEqual(nets, {"download.rs", "download/inner.rs"})
        self.assertEqual(v["status"], "flagged")

    def test_optional_and_target_deps(self):
        toml = CLEAN_TOML + ('\n[dependencies.serde]\nversion = "1"\noptional = true\n'
                             '\n[target."cfg(windows)".dependencies]\nwinapi = "0.3"\n')
        result, v, _ = run({"Cargo.toml": toml, "src/lib.rs": CLEAN_LIB})
        self.assertEqual(result["metrics"]["optional_deps"], 1)
        self.assertEqual(result["metrics"]["deps"], 1)  # winapi is required on Windows
        self.assertEqual(v["status"], "unverifiable")

    def test_crate_license_and_vcs_info(self):
        toml = CLEAN_TOML + 'license = "MIT OR Apache-2.0"\n'
        toml = toml.replace('edition = "2021"\nlicense', 'edition = "2021"\nlicense')
        vcs = '{"git": {"sha1": "0123456789abcdef0123456789abcdef01234567"}, "path_in_vcs": "sha1"}'
        result, v, _ = run({"Cargo.toml": toml, ".cargo_vcs_info.json": vcs, "src/lib.rs": CLEAN_LIB},
                           license_id="MIT OR Apache-2.0")
        self.assertEqual(result["metrics"]["license"], "MIT OR Apache-2.0")
        self.assertEqual(result["vcs"], {"sha": "0123456789abcdef0123456789abcdef01234567", "path": "sha1"})
        self.assertEqual(v["status"], "ready")

    def test_license_expressions(self):
        ok = verdict.license_ok
        self.assertTrue(ok("MIT OR Apache-2.0"))
        self.assertTrue(ok("MIT/Apache-2.0"))
        self.assertTrue(ok("Apache-2.0 WITH LLVM-exception OR MIT"))
        self.assertTrue(ok("(MIT OR Apache-2.0) AND Unicode-DFS-2016"))
        self.assertFalse(ok("(MIT OR Apache-2.0) AND GPL-2.0"))
        self.assertTrue(ok("GPL-2.0 OR (MIT AND Zlib)"))
        self.assertFalse(ok("MIT OR"))
        self.assertFalse(ok("GPL-3.0-only"))
        self.assertFalse(ok("MIT AND GPL-3.0"))
        self.assertFalse(ok(None))

    def test_only_library_source_counts_toward_size(self):
        big_test = "#[test]\nfn t() {}\n" * 4000
        result, v, _ = run({"Cargo.toml": CLEAN_TOML, "src/lib.rs": CLEAN_LIB, "tests/big.rs": big_test,
                            "benches/b.rs": big_test})
        self.assertEqual(result["metrics"]["src_lines"], 3)
        self.assertEqual(v["status"], "ready", v)

    def test_near_miss(self):
        self.assertTrue(rules.near_miss("toklo", "tokio"))
        self.assertTrue(rules.near_miss("serde-json", "serde_json"))
        self.assertFalse(rules.near_miss("tokio", "tokio"))
        self.assertIsNone(rules.typosquat_of("tokio-util"))


if __name__ == "__main__":
    unittest.main()
