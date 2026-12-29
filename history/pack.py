"""Make the copy that's handed out: checked, without the space that deleted rows leave behind (or the rows themselves), and with its hash.

    python -m history.pack history.db OUT
"""
import gzip
import hashlib
import json
import pathlib
import shutil
import sqlite3
import sys


def pack(file, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(file, isolation_level=None)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone() or not db.execute("SELECT 1 FROM release LIMIT 1").fetchone():
            raise SystemExit("the record is damaged or empty, so nothing is handed out")
        db.execute("VACUUM")
        until = json.loads(db.execute("SELECT value FROM meta WHERE key='until'").fetchone()[0])
    finally:
        db.close()
    packed = out / "history.db.gz"
    with open(file, "rb") as f, open(packed, "wb") as raw, gzip.GzipFile("", "wb", 6, raw, 0) as g:
        shutil.copyfileobj(f, g, 1 << 20)
    with open(packed, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    about = {"sha256": sha, "bytes": packed.stat().st_size, "until": until}
    (out / "history.json").write_text(json.dumps(about) + "\n", "utf-8")
    return about


if __name__ == "__main__":
    print(pack(*sys.argv[1:3]))
