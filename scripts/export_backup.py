"""Snapshot the Forkr database (and optionally images) into a tarball, pruning old ones.

    python scripts/export_backup.py [--out DIR] [--db-only] [--keep-days N]

Uses sqlite's online backup API, so the copy is consistent while the app is running. Needs only the
standard library, so it can run from the host's own python3 in a nightly cron job, e.g.
`FORKR_DATA=/path/to/data python3 scripts/export_backup.py --db-only --keep-days 30`. Photos are plain
files under data/images; back that folder up with whatever backs up the rest of the machine.
"""
from __future__ import annotations

import argparse
import sqlite3
import os
import sys
import tarfile
import tempfile
import time
from pathlib import Path

os.umask(0o077)     # what this writes holds the household's data and password hashes: owner only
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=config.DATA_DIR / "backups")
    ap.add_argument("--db-only", action="store_true")
    ap.add_argument("--keep-days", type=int, default=0, help="delete backups older than N days (0 = keep all)")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = args.out / (f"forkr-db-{stamp}.tar.gz" if args.db_only else f"forkr-full-{stamp}.tar.gz")
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "forkr.db"
        src = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
        dst = sqlite3.connect(snap)
        src.backup(dst)
        dst.close(); src.close()
        with tarfile.open(target, "w:gz") as tar:
            tar.add(snap, arcname="forkr.db")
            if not args.db_only and config.IMAGES_DIR.exists():
                tar.add(config.IMAGES_DIR, arcname="images")
    print(f"wrote {target} ({target.stat().st_size / 1e6:.1f} MB)")
    if args.keep_days:
        cutoff = time.time() - args.keep_days * 86400
        for old in args.out.glob("forkr-*.tar.gz"):
            if old != target and old.stat().st_mtime < cutoff:
                old.unlink(); print(f"pruned {old.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
