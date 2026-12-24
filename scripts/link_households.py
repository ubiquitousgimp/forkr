#!/usr/bin/env python3
"""Link two Forkr instances so one household can copy recipes from the other. Run on the server that hosts both.

    python3 link_households.py --source /srv/forkr/data --dest /srv/forkr/data-b \\
        --label "house-b" --name "Pat & Lee" --url http://forkr:8000

Writes <source>/share.json (the source accepts the key, read-only recipe export) and <dest>/upstream.json
(the destination presents it). The key is generated here and never printed. Re-running keeps an existing
key for the same label. `--exclude-tag` (repeatable) keeps recipes with that tag out of the share.
`--unlink` removes the label's key from the source and the upstream file from the destination.
"""
import argparse
import json
import os
import secrets
from pathlib import Path


def write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, type=Path, help="data dir of the instance that shares")
    ap.add_argument("--dest", required=True, type=Path, help="data dir of the instance that pulls")
    ap.add_argument("--label", required=True, help="how the pulling household is named in the source's Settings")
    ap.add_argument("--name", default="our household", help="how the source household is named to the pulling one")
    ap.add_argument("--url", default="http://forkr:8000", help="how the destination container reaches the source")
    ap.add_argument("--exclude-tag", action="append", default=None)
    ap.add_argument("--unlink", action="store_true")
    a = ap.parse_args()
    share_path, up_path = a.source / "share.json", a.dest / "upstream.json"
    share = json.loads(share_path.read_text()) if share_path.exists() else {}
    keys = share.get("keys") or {}
    if a.unlink:
        share["keys"] = {k: v for k, v in keys.items() if v != a.label}
        write(share_path, share)
        if up_path.exists():
            up_path.unlink()
        print(f"unlinked {a.label}")
        return
    key = next((k for k, v in keys.items() if v == a.label), None) or secrets.token_urlsafe(32)
    keys[key] = a.label
    share["keys"] = keys
    if a.exclude_tag is not None:
        share["exclude_tags"] = sorted({t.lower() for t in a.exclude_tag})
    share.setdefault("exclude_tags", [])
    write(share_path, share)
    write(up_path, {"name": a.name, "url": a.url.rstrip("/"), "key": key})
    print(f"linked: {a.dest} may copy recipes from {a.source} as '{a.label}' (excluded tags: {share['exclude_tags'] or 'none'})")


if __name__ == "__main__":
    main()
