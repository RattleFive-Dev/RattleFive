import unittest

from rattle_stage.repair import attempt, pack, repair

TOML = b'[package]\nname = "x"\nversion = "1.0.0"\nedition = "2021"\n'


def fixed(src, **more):
    changed, used = repair({"src/lib.rs": src.encode(), **{k.replace("__", "/"): v for k, v in more.items()}})
    return changed.get("src/lib.rs", src), used


class Repair(unittest.TestCase):
    def test_clone_from_goes_with_its_attributes(self):
        src = ("impl Clone for A {\n    fn clone(&self) -> Self { A(self.0) }\n\n    /// Reuses } the buffer.\n    #[inline]\n"
               "    fn clone_from(&mut self, o: &Self) { if true { self.0 = o.0 } }\n}\nfn keep() {}\n")
        new, used = fixed(src)
        self.assertEqual((new, used), ("impl Clone for A {\n    fn clone(&self) -> Self { A(self.0) }\n\n}\nfn keep() {}\n", ["clone_from"]))

    def test_clone_that_calls_clone_from_is_left(self):
        src = "impl Clone for A { fn clone(&self) -> Self { let mut a = A::new(); a.clone_from(self); a } fn clone_from(&mut self, o: &Self) {} }"
        self.assertEqual(fixed(src), (src, []))

    def test_only_an_iterators_own_fold_goes(self):
        src = "impl A { fn fold(self) {} }\nimpl<I: Iterator> Iterator for B<I> {\n    fn next(&mut self) -> Option<u8> { None }\n    fn fold<A, F>(self, a: A, f: F) -> A { a }\n}\n"
        new, used = fixed(src)
        self.assertEqual(used, ["fold"])
        self.assertIn("impl A { fn fold(self) {} }", new)
        self.assertNotIn("fold<A", new)
        same = "impl Iterator for B { fn next(&mut self) -> Option<u8> { self.by_ref().fold(None, |_, x| x) } fn fold(self) {} }"
        self.assertEqual(fixed(same), (same, []))

    def test_macros_are_left(self):
        src = "macro_rules! m { ($($f:block)?) => { impl Iterator for B { fn next(&mut self) {} $(fn fold(self) { $f })? } } }"
        self.assertEqual(fixed(src), (src, []))

    def test_included_bytes_are_written_out(self):
        new, used = fixed('static T: &[u8; 3] = include_bytes!("../t.bin");\nstatic E: &[u8] = include_bytes!("e");\n', **{"t.bin": b"\x00\xff\x07", "src__e": b""})
        self.assertEqual(new, "static T: &[u8; 3] = (&[0u8, 255, 7]);\nstatic E: &[u8] = (&[0u8; 0]);\n")
        self.assertEqual(used, ["include_bytes"] * 2)

    def test_missing_large_and_commented_files_are_left(self):
        for src in ('const A: &[u8] = include_bytes!("no");', 'const A: &[u8] = include_bytes!("big");', '// include_bytes!("ok")\n'):
            self.assertEqual(fixed(src, src__big=b"a" * 20_000, src__ok=b"a"), (src, []))

    def test_manifest_paths_become_relative(self):
        new, _ = fixed('#![doc = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/README.md"))]\n')
        self.assertEqual(new, '#![doc = include_str!("../README.md")]\n')

    def test_an_attempt_is_prechecked_again_and_keeps_its_diff(self):
        src = b"pub struct A(u8);\nimpl Clone for A {\n    fn clone(&self) -> Self { A(self.0) }\n    fn clone_from(&mut self, o: &Self) { self.0 = o.0 }\n}\n"
        r = attempt(pack({"Cargo.toml": TOML, "src/lib.rs": src}, "x-1.0.0"), "x", "1.0.0")
        self.assertEqual((r["before"], r["after"], r["rules"]), ("blocked", "likely", ["clone_from"]))
        self.assertIn("-    fn clone_from(&mut self, o: &Self) { self.0 = o.0 }\n", r["diff"])


if __name__ == "__main__":
    unittest.main()
