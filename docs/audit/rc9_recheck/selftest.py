"""Standalone proof (no Avatar V2 code): SQLite 3.46.1, DELETE journal, synchronous=EXTRA.

Shows that a commit can raise "disk I/O error" after the transaction became durable.
Run with LD_PRELOAD=dirsync_eio.so.
"""
import ctypes
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

shim = ctypes.CDLL(None)
d = Path(tempfile.mkdtemp(prefix="dirsync-selftest-"))
db_path = d / "admissions.sqlite3"
out = {"sqlite_version": sqlite3.sqlite_version}
with sqlite3.connect(db_path) as db:
    db.execute("PRAGMA synchronous=EXTRA")
    out["journal_mode"] = db.execute("PRAGMA journal_mode").fetchone()[0]
    db.execute("CREATE TABLE IF NOT EXISTS dispatch_sealed_batches (token TEXT PRIMARY KEY, member_count INTEGER)")
db = sqlite3.connect(db_path)
db.execute("PRAGMA synchronous=EXTRA")
db.execute("INSERT INTO dispatch_sealed_batches VALUES ('t1', 2)")
shim.astra_arm()
try:
    db.commit()
    out["commit"] = "returned normally"
except sqlite3.Error as exc:
    out["commit"] = f"raised {type(exc).__name__}: {exc} (sqlite_errorname={getattr(exc, 'sqlite_errorname', None)})"
db.close()
out["shim_fired"] = shim.astra_fired()
out["journal_left_behind"] = (d / "admissions.sqlite3-journal").exists()
with sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True) as ro:
    out["row_after_reopen"] = ro.execute("SELECT token, member_count FROM dispatch_sealed_batches").fetchall()
print(json.dumps(out, indent=2))
sys.exit(0 if out["row_after_reopen"] and "raised" in out["commit"] else 1)
