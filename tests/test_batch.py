import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compiler import batch  # noqa: E402


class BatchTests(unittest.TestCase):
    def test_paths(self):
        self.assertIsNone(batch.unsafe_path(["BUILD.bazel", "src/lib.rs", "src/build.rs", "src/a/module.rs", "README.md"]))
        for bad in ("src/BUILD", "src/BUILD.bazel", "src/x.bzl", "src/../../x.rs", "/etc/x", "src//x.rs", "src\\..\\x.rs", "src/MODULE.bazel"):
            self.assertEqual(batch.unsafe_path(["src/lib.rs", bad]), bad)

    def run_batch(self, setup_code, known=True):
        """Two crates through main, with Bazel's answers made up: the first passes, the second is refused."""
        answers = {"//tests/programs/cat": (setup_code, "INFO: Build completed successfully\n", 1.0),
                   "//job:good": (0, "INFO: Build completed successfully, 2 total actions\n", 1.0),
                   "//job:bad": (1, "error: no impl\n\nfound 1 error\n", 1.0)}
        package = lambda row: (row, ({"BUILD.bazel": b"", "src/lib.rs": b""}, {"target": row["crate"]}), None)
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "compiler").write_bytes(b"x")
            (d / "list").write_text("".join(json.dumps({"crate": c, "version": "1", "sha256": ""}) + "\n" for c in ("good", "bad")))
            (d / "src").mkdir()
            with mock.patch.object(batch, "fetch", package), mock.patch.object(batch, "checkout", lambda c, w: d / "src"), \
                 mock.patch.object(batch, "bazel", lambda s, t, l: answers[t]), mock.patch("builtins.print"), \
                 mock.patch.object(batch, "KNOWN", batch.sha(b"x") if known else batch.KNOWN):
                batch.main(d / "compiler", d / "list", "0", "1", d / "out")
            return [json.loads(line)["status"] for line in open(d / "out/results.jsonl")]

    def test_results(self):
        self.assertEqual(self.run_batch(0), ["verified", "refused"])

    def test_stops_on_a_bad_setup_or_compiler(self):
        with self.assertRaises(SystemExit):
            self.run_batch(1)
        with self.assertRaises(SystemExit):
            self.run_batch(0, known=False)


if __name__ == "__main__":
    unittest.main()
