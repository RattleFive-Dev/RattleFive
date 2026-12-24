"""The chains map: its data and its address. Run: python -m unittest tests.test_chains"""
import gzip, json, pathlib, re, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
import server  # noqa: E402
from scanner import chains  # noqa: E402
from scanner.registry import Registry  # noqa: E402


class DataTests(unittest.TestCase):
    def setUp(self):
        self.d = json.loads(chains.FILE.read_text("utf-8"))

    def test_every_list_lines_up(self):
        for name, c in self.d["chains"].items():
            n = len(c["names"])
            self.assertEqual({len(c[k]) for k in ("names", "t", "r", "c", "w")}, {n}, name)
            self.assertEqual(c["c"], sorted(c["c"], reverse=True))
            self.assertTrue(all(0 <= a < b < n and k >= 3 for a, b, k in c["roads"]), name)
            self.assertEqual(len({(a, b) for a, b, _ in c["roads"]}), len(c["roads"]))

    def test_no_bitcoin_address_is_in_the_file(self):
        self.assertEqual(set(self.d["chains"]["bitcoin"]["names"]) | set(self.d["chains"]["bitcoin"]["t"]), {""})
        self.assertIsNone(re.search(r"\bbc1[a-z0-9]{20,}", chains.FILE.read_text("utf-8")))

    def test_names_carry_no_links(self):
        for c in self.d["chains"].values():
            for t in c["t"]:
                self.assertIsNone(re.search(r"https?:|www\.|[<>]", t), t)

    def test_twins_have_one_address(self):
        for some in self.d["same"]:
            self.assertEqual(len({self.d["chains"][c]["names"][i] for c, i in some}), 1)


class AddressTests(unittest.TestCase):
    def setUp(self):
        reg = Registry(":memory:")
        worker = server.Worker(server.Hub(), reg, 0, public=True)          # never started, so nothing is scanned
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.Hub(), reg, worker))
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close); self.addCleanup(self.http.shutdown)
        self.base = f"http://127.0.0.1:{self.http.server_port}"

    def test_it_is_served(self):
        r = urllib.request.urlopen(self.base + "/api/chains")
        self.assertEqual(r.headers["Content-Encoding"], "gzip")
        self.assertEqual(set(json.loads(gzip.decompress(r.read()))["chains"]), {"ethereum", "base", "robinhood", "solana", "bitcoin"})
        self.assertEqual(urllib.request.urlopen(self.base + "/chains.js").status, 200)
        self.assertIn(b"v-chains", urllib.request.urlopen(self.base + "/").read())

    def test_a_missing_file_is_a_404(self):
        with mock.patch.object(chains.Chains, "gzipped", return_value=None), self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + "/api/chains")
        self.assertEqual(e.exception.code, 404)
        e.exception.close()


if __name__ == "__main__":
    unittest.main()
