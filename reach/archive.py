"""Reads a published package's archive (tar.gz, wheel or zip) into memory. Nothing is written to disk and nothing is run."""
import io
import tarfile
import zipfile

MAX_FILES = 12_000
MAX_FILE = 3_000_000                 # a longer code file isn't read, and the answer says so
MAX_TOTAL = 90 * 1024 * 1024         # uncompressed code read from one package
MAX_UNPACKED = 600 * 1024 * 1024     # stop walking an archive that unpacks to more than this


class Unreadable(Exception):
    """Why a package can't be read, in words for the visitor."""


def tidy(path):
    """The path with forward slashes and no leading ./ or empty parts."""
    return "/".join(p for p in path.replace("\\", "/").split("/") if p not in ("", "."))


def read(data, wanted):
    """{path: bytes, or None for a file that wasn't read}. `wanted(path)` says whether a file's contents are needed."""
    try:
        return _zip(data, wanted) if data[:4] == b"PK\x03\x04" else _tar(data, wanted)
    except Unreadable:
        raise
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, ValueError, KeyError, NotImplementedError, RuntimeError) as e:
        raise Unreadable("Its archive couldn't be opened.") from e
    except Exception as e:
        if type(e).__name__ in ("error", "LZMAError"):         # zlib and lzma have their own
            raise Unreadable("Its archive couldn't be opened.") from e
        raise


class _Budget:
    def __init__(self):
        self.files, self.total, self.unpacked = {}, 0, 0

    def add(self, path, size, wanted, open_it):
        self.unpacked += size
        if len(self.files) >= MAX_FILES or self.unpacked > MAX_UNPACKED:
            raise Unreadable("It's too large to read here.")
        path = tidy(path)
        if not wanted(path) or size > MAX_FILE:
            self.files[path] = None
            return
        blob = open_it().read(MAX_FILE + 1)         # the stated size can be a lie
        self.total += len(blob)
        if self.total > MAX_TOTAL:
            raise Unreadable("It's too large to read here.")
        self.files[path] = blob if len(blob) <= MAX_FILE else None


def _tar(data, wanted):
    b = _Budget()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|*") as t:
        for m in t:
            if m.isfile():
                b.add(m.name, m.size, wanted, lambda m=m: t.extractfile(m))
    return b.files


def _zip(data, wanted):
    b = _Budget()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for m in z.infolist():
            if not m.is_dir():
                b.add(m.filename, m.file_size, wanted, lambda m=m: z.open(m))
    return b.files
