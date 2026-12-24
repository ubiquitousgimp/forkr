#!/usr/bin/env python3
"""Put the made-up sample recipes from samples/recipes.json into the library, so a new install has
something to swipe on. Safe to run twice: a recipe whose title is already there is skipped.

    FORKR_DATA=./data python scripts/load_samples.py
    docker compose exec forkr /data/venv/bin/python scripts/load_samples.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import db  # noqa: E402
from app.services import recipes  # noqa: E402


def main() -> int:
    conn = db.connect()
    db.migrate(conn)
    added = 0
    for r in json.loads((ROOT / "samples" / "recipes.json").read_text()):
        if conn.execute("SELECT 1 FROM recipes WHERE title = ?", (r["title"],)).fetchone():
            continue
        r["instructions"] = [{"heading": None, "text": step} for step in r["instructions"]]
        r["tags"] = [(t, "user") for t in r.get("tags", [])]
        recipes.insert_recipe(conn, r)
        added += 1
    print(f"added {added} sample recipes ({conn.execute('SELECT count(*) FROM recipes').fetchone()[0]} in the library)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
