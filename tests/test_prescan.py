import io
import tarfile
import unittest

from rattle_stage.prescan import apply_conditions, holds, inspect, prescan, reachable, strip


def crate(files, manifest='[package]\nname = "x"\nversion = "1.0.0"\nedition = "2021"\n'):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for path, text in {"Cargo.toml": manifest, **files}.items():
            data = text.encode()
            ti = tarfile.TarInfo(f"x-1.0.0/{path}")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def tier(src):
    return inspect(reachable({"src/lib.rs": strip(src)}, "src/lib.rs", {"on"}, False))["tier"]


class PrescanTests(unittest.TestCase):
    def test_plain_safe_code_is_likely(self):
        r = prescan(crate({"src/lib.rs": "pub fn add(a: u32, b: u32) -> u32 { a + b }\n"}), "x", "1.0.0")
        self.assertEqual((r["tier"], r["reasons"]), ("likely", []))

    def test_documented_refusals_block(self):
        for src in ("static mut X: u8 = 0;", "union U { a: u8 }", "#[repr(C, packed)] struct S;", "use core::arch::x86_64::*;",
                    "#[repr(C)]\n#[derive(Clone)]\npub enum E { A }", "impl Show for dyn Other {}", 'pub extern "C" fn f() {}',
                    "#![feature(test)]", "fn f(p: *const [u8]) {}", "use std::process::{Command, Stdio};",
                    "impl Iterator for I { fn next(&mut self) {} fn fold(self) {} }"):
            self.assertEqual(tier(src), "blocked", src)

    def test_near_misses_do_not_block(self):
        for src in ("static X: u8 = 0; fn f() {}", "fn union(a: u8) {}", "fn f(a: &'static mut u8) {}", "#[repr(C)] struct S; fn f() {}", "// static mut X\n", 'const S: &str = "static mut";',
                    "/* union U {} /* nested */ static mut */ fn f() {}", "fn f(p: *const [u8; 4]) {}", 'const S: &str = r#"asm!("x")"#;',
                    '#![cfg_attr(docsrs, feature(doc_cfg))]\nfn f() {}', "struct F; impl F { fn fold(self) {} }",
                    'const S: &str = include_str!("a.txt");'):
            self.assertNotIn(tier(src), ("blocked", "needs_proof"), src)

    def test_unsafe_needs_a_proof(self):
        self.assertEqual(tier("fn f(p: *const u8) -> u8 { unsafe { *p } }"), "needs_proof")
        self.assertEqual(tier("#![forbid(unsafe_code)]\nfn f() {}"), "likely")
        self.assertEqual(tier("impl Iterator for I { fn next(&mut self) {} fn nth(&mut self) {} }"), "needs_proof")

    def test_tests_are_left_out(self):
        src = "fn f() {}\n#[cfg(test)]\nmod tests { fn g() { unsafe { h() } } }\nfn k() {}"
        self.assertEqual(tier(src), "likely")
        self.assertIn("fn k", apply_conditions(src, set(), False))

    def test_strip_handles_quotes_and_lifetimes(self):
        self.assertIn("unsafe", strip("fn f<'a>(x: &'a str) { let c = '\"'; unsafe {} }"))
        self.assertNotIn("unsafe", strip(r"""let s = "a\" unsafe"; let b = b'\''; // unsafe"""))
        self.assertIn("unsafe", strip(r"let c = '\\'; let d = b'\''; unsafe {}"))

    def test_only_the_library_counts(self):
        r = prescan(crate({"src/lib.rs": "pub fn f() {}", "src/bin/a.rs": "static mut X: u8 = 0;", "src/main.rs": "fn main() { unsafe {} }"}), "x", "1.0.0")
        self.assertEqual(r["tier"], "likely")

    def test_conditions_follow_rattles_table(self):
        for text, want in (('unix', True), ('windows', False), ('target_arch = "x86_64"', True), ('target_arch = "arm"', False),
                           ('feature = "on"', True), ('feature = "off"', False), ('not(feature = "off")', True), ('test', False),
                           ('all(unix, any(windows, target_os = "linux"),)', True), ('docsrs', False), ('$c', None),
                           ('target_feature = "sse2"', False), ('all()', True), ('any()', False)):
            self.assertIs(holds(text, {"on"}, False), want, text)

    def test_code_that_is_switched_off_is_ignored(self):
        for src in ('#[cfg(feature = "off")]\nunion U { a: u8 }\nfn f() {}', '#[cfg(windows)] #[allow(x)] mod w { static mut X: u8 = 0; } fn f() {}',
                    '#[cfg(target_arch = "arm")]\nuse core::arch::arm::*;\nfn f() {}',                     'fn f() { #[cfg(windows)] { asm!("") } g() }', 'struct S { #[cfg(windows)] a: *const [u8], b: u8 } fn f() {}'):
            self.assertEqual(tier(src), "likely", src)
        for src in ('#[cfg(feature = "on")]\nunion U { a: u8 }', '#[cfg(windows)] const A: [u8; 2] = [0; 2]; static mut X: u8 = 0;',
                    'struct S { #[cfg(windows)] a: u8, b: *const [u8] }', '#[cfg(windows)] fn f(a: u8, b: u8) -> [u8; 2] { g() } static mut X: u8 = 0;',
                    '#[cfg_attr(unix, repr(packed))] struct S;'):
            self.assertEqual(tier(src), "blocked", src)

    def test_modules_are_followed_from_the_root(self):
        files = {"src/lib.rs": 'mod a; #[cfg(windows)] mod w; #[path = "odd/z.rs"] mod z;', "src/a.rs": "mod b;", "src/a/b.rs": "", "src/w.rs": "",
                 "src/odd/z.rs": "", "src/unused.rs": ""}
        self.assertEqual(set(reachable(files, "src/lib.rs", set(), False)), {"src/lib.rs", "src/a.rs", "src/a/b.rs", "src/odd/z.rs"})

    def test_unit_tests_get_a_tier_of_their_own(self):
        r = prescan(crate({"src/lib.rs": "pub fn f() {}\n#[cfg(test)]\nmod tests { use rand::Rng; }"},
                          '[package]\nname = "x"\nversion = "1.0.0"\nedition = "2021"\n[dev-dependencies]\nrand = "0.9"\n'), "x", "1.0.0")
        self.assertEqual((r["tier"], r["library"], r["reasons"][0]), ("blocked", "likely", "needs the rand crate in src/lib.rs"))

    def test_a_library_with_no_functions_is_empty(self):
        self.assertEqual(tier("#[cfg(feature = \"off\")]\npub fn f() {}\npub struct S;"), "empty")

    def test_the_standard_library_is_never_missing(self):
        toml = '[package]\nname = "x"\nversion = "1.0.0"\nedition = "2021"\n[dependencies.core]\noptional = true\nversion = "1"\n'
        self.assertEqual(prescan(crate({"src/lib.rs": "use core::fmt;\npub fn f() {}"}, toml), "x", "1.0.0")["library"], "likely")

    def test_unportable_crate_is_blocked_with_the_reason(self):
        r = prescan(crate({"src/lib.rs": 'const B: &[u8] = include_bytes!("a");'}), "x", "1.0.0")
        self.assertEqual(r["tier"], "blocked")
        self.assertIn("include_bytes", r["reasons"][0])


if __name__ == "__main__":
    unittest.main()
