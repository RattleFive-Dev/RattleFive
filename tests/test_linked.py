import io
import pathlib
import sys
import tarfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from rattle_stage.linked import Missing, build_linked, for_linux  # noqa: E402
from rattle_stage.workspace import NotPortable  # noqa: E402


def archive(crate, version="1.0.0", extra="", files=()):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, text in {"Cargo.toml": f'[package]\nname = "{crate}"\nversion = "{version}"\nedition = "2021"\n{extra}',
                           "src/lib.rs": "pub fn f() {}\n", **dict(files)}.items():
            entry = tarfile.TarInfo(f"{crate}-{version}/{path}")
            entry.size = len(text.encode())
            tar.addfile(entry, io.BytesIO(text.encode()))
    return out.getvalue()


def group(**crates):
    return {(c.replace("_", "-"), "1.0.0"): archive(c.replace("_", "-"), extra=x) for c, x in crates.items()}


class LinkedTests(unittest.TestCase):
    def test_conditions(self):
        for target, answer in (("cfg(windows)", False), ("cfg(unix)", True), ("cfg(not(windows))", True), ("x86_64-pc-windows-gnu", False),
                               ('cfg(all(unix, not(target_os = "macos")))', True), ('cfg(any(target_os="linux", target_os="android"))', True),
                               ('cfg(target_arch = "wasm32")', False), ("cfg(any())", False)):
            self.assertEqual(for_linux(target), answer, target)

    def test_a_chain(self):
        files, info = build_linked(group(top='[dependencies]\nmid-dle = "1"\n', mid_dle='[dependencies.low]\nversion = "1"\n', low=""), "top")
        self.assertIn('"//job/deps/mid_dle"', files["BUILD.bazel"].decode())
        self.assertNotIn("low", files["BUILD.bazel"].decode())
        self.assertIn('"//job/deps/low"', files["deps/mid_dle/BUILD.bazel"].decode())
        self.assertIn("deps/low/src/lib.rs", files)
        self.assertEqual([x["crate"] for x in info["with"]], ["low", "mid-dle"])

    def test_features(self):
        low = '[features]\ndefault = ["a"]\na = []\nb = []\nc = []\n'
        top = '[features]\ndefault = ["low/c"]\n[dependencies.low]\nversion = "1"\ndefault-features = false\nfeatures = ["b"]\n'
        self.assertEqual(build_linked(group(top=top, low=low), "top")[1]["with"][0]["features"], ["b", "c"])
        files, info = build_linked(group(top=top, mid='[dependencies]\nlow = "1"\n', low=low) | {("root", "1.0.0"): archive(
            "root", extra='[dependencies]\ntop = "1"\nmid = "1"\n')}, "root")
        self.assertEqual({x["crate"]: x["features"] for x in info["with"]}["low"], ["a", "b", "c", "default"])

    def test_optional_crates(self):
        top = '[features]\ndefault = ["x"]\nx = ["dep:more", "low?/b", "gone?/z"]\ny = ["dep:gone"]\n' \
              '[dependencies]\nmore = {version = "1", optional = true}\ngone = {version = "1", optional = true}\nlow = "1"\n'
        files, info = build_linked(group(top=top, more="", low="[features]\nb = []\n"), "top")
        self.assertEqual({x["crate"]: x["features"] for x in info["with"]}, {"more": [], "low": ["b"]})
        self.assertEqual(info["features"], ["default", "x"])
        old = '[features]\ndefault = ["low/b"]\n[dependencies]\nlow = {version = "1", optional = true}\n'
        self.assertEqual(build_linked(group(top=old, low="[features]\nb = []\n"), "top")[1]["features"], ["default", "low"])

    def test_crates_that_only_tests_name(self):
        extra = '[dev-dependencies]\nchecker = "1"\nunused = "1"\n'
        crates = {("top", "1.0.0"): archive("top", extra=extra, files={"src/lib.rs": "#[cfg(test)]\nmod t { use checker::f; } // unused\n"})}
        self.assertEqual(build_linked(crates, "top")[1]["tests_lack"], ["checker"])
        files, info = build_linked(crates | group(checker=""), "top")
        self.assertIn('test_deps = ["//job/deps/checker"]', files["BUILD.bazel"].decode())
        self.assertNotIn('"//job/deps/checker"', files["BUILD.bazel"].decode().split("test_deps")[0])
        self.assertTrue(info["with"][0]["only_tests"])
        with self.assertRaises(Missing) as caught:
            build_linked(group(top='[dependencies]\nlow = "1.2"\n'), "top")
        self.assertEqual((caught.exception.package, caught.exception.requirement), ("low", "1.2"))
        with self.assertRaises(NotPortable):
            build_linked(crates | group(checker='[dependencies]\ntop = "1"\n'), "top")

    def test_refusals(self):
        for crates in (group(top='[dependencies]\nlow = "1"\n'),
                       group(top='[dependencies]\nlow = "1"\n', low='[dependencies]\ntop = "1"\n'),
                       group(top='[dependencies]\nlow = "1"\n', low="[lib]\nproc-macro = true\n"),
                       group(top='[dependencies]\nlow = "1"\n', low='[lib]\nname = "std"\n'),
                       group(top='[dependencies]\nlow = {version = "1", features = ["none"]}\n', low="")):
            with self.assertRaises(NotPortable):
                build_linked(crates, "top")

    def test_no_build_file_of_its_own(self):
        with self.assertRaises(NotPortable):
            build_linked({("top", "1.0.0"): archive("top", files={"src/lib.rs": 'const A: &str = include_str!("../deps/low/BUILD.bazel");',
                                                                  "deps/low/BUILD.bazel": "x"})}, "top")


if __name__ == "__main__":
    unittest.main()
