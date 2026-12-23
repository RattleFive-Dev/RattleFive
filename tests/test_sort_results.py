import pathlib
import sys
import re
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compiler import sort_results as s  # noqa: E402

PASS = "Target //job:a up-to-date:\n  bazel-bin/job/a.tests.theorem\nINFO: Build completed successfully\n"
FN = "pub fn f() -> u8 { 1 }\n"


class SortTests(unittest.TestCase):
    def group(self, status, src, toml="", log=PASS, errors=(), features=(), tier="likely"):
        files = {"Cargo.toml": ('[package]\nname = "a"\n' + toml).encode(), "src/lib.rs": src.encode()}
        return s.group({"status": status, "errors": list(errors), "features": list(features)}, log, files, tier)[0]

    def test_passes(self):
        self.assertEqual(self.group("verified", FN), "verified")
        self.assertEqual(self.group("verified", FN, log="Build completed successfully"), "no answer")
        self.assertEqual(self.group("verified", FN, log=PASS + "trusts an axiom"), "no answer")
        named = re.sub(r"job([:/])\w+", r"job\1axiom", PASS)  # a crate called axiom
        self.assertEqual(self.group("verified", FN, log=named), "verified")
        self.assertEqual(self.group("verified", FN, log=named + "trusts an axiom"), "no answer")
        self.assertEqual(self.group("verified", "pub trait T { fn f(); }\n#[cfg(test)]\nmod t { fn g() {} }"), "no functions")
        self.assertEqual(self.group("verified", FN, tier="empty"), "no functions")
        self.assertEqual(self.group("verified", '#![cfg(all(target_os = "windows", target_arch = "aarch64"))]\n' + FN), "no functions")
        self.assertEqual(self.group("verified", "#![cfg(not(windows))]\n" + FN), "verified")
        self.assertEqual(self.group("verified", FN, '[features]\ndefault = ["x"]\nx = ["dep:y"]\n'), "partial")

    def test_bundled_programs(self):
        use = 'env!("CARGO_MANIFEST_DIR")'
        self.assertEqual(self.group("verified", f"pub fn p() -> &'static str {{ {use} }}"), "bundled program")
        for harmless in (f"// {use}\n", f"#![doc = include_str!(concat!({use}, \"/r.md\"))]\n", f"macro_rules! m {{\n () => {{ {use} }};\n}}\n"):
            self.assertEqual(self.group("verified", harmless + FN), "verified")

    def test_refusals(self):
        self.assertEqual(self.group("refused", FN, errors=["error: expected a type"]), "turned down")
        self.assertEqual(self.group("refused", FN, errors=["error: the build gives no variable of this name, as with `--env`"]), "needs more")
        self.assertEqual(self.group("refused", FN, '[features]\ndefault = ["dep:y"]\n', errors=["error: x"]), "needs more")
        self.assertEqual(self.group("error", FN), "no answer")
        self.assertEqual(self.group("not_portable", FN), "needs more")

    def test_tests_that_need_a_feature(self):
        src = '#[cfg(feature = "fake")]\npub mod fakes;\n' + FN + "#[cfg(test)]\nmod t {\n    use crate::fakes;\n}\n"
        log = "error: nothing named `fakes` is in scope\n   --> job/src/lib.rs:6:16\n"
        self.assertEqual(self.group("refused", src, log=log, errors=["error: nothing named `fakes` is in scope"]), "needs more")
        self.assertEqual(self.group("refused", src, log=log.replace(":6:", ":3:"), errors=["error: x"]), "turned down")


if __name__ == "__main__":
    unittest.main()
