"""The answer to /api/chains: five blockchains as territories, from a file that chains/build.py made. It changes only when that file does."""
import gzip
import pathlib

FILE = pathlib.Path(__file__).parent.parent / "data" / "chains.json"


class Chains:
    def __init__(self, file=FILE):
        self.file, self.made, self.body = pathlib.Path(file), None, b""

    def gzipped(self):
        """Compressed, or nothing if the file isn't there."""
        try:
            stamp = self.file.stat().st_mtime_ns
            if stamp != self.made:
                self.body, self.made = gzip.compress(self.file.read_bytes(), 9), stamp
        except OSError:
            return None
        return self.body
