"""Take-it-with-you: the app's own source as an archive, this household's data as an archive, and the
assistant-readable instructions that go with them. Enabled per instance with FORKR_MIGRATION=1."""
from __future__ import annotations

import io
import os
import re
import sqlite3
import tarfile
import time
from pathlib import Path

from .. import config
from . import share

ROOT = config.WEB_DIR.parent
HELP_PAGES = ("import-for-claude", "photo-recipe-for-claude", "self-host-for-claude")
# Only what is needed to run the app. Deployment notes, the hosting household's compose file, import
# tooling and anything under data/ stay behind: they describe someone else's network, not the app.
SOURCE_DIRS = ("app", "web", "tests")
SOURCE_FILES = ("requirements.txt", "compose.example.yaml", "deploy/entrypoint.sh",
                "scripts/export_backup.py", "scripts/link_households.py", "scripts/manage_logins.py",
                "scripts/load_samples.py", "samples/recipes.json", "requirements-dev.txt", "LICENSE", "LICENSE-APACHE-2.0.txt",
                "THIRD_PARTY_NOTICES.md")
SKIP = re.compile(r"(__pycache__|\.pyc$|\.DS_Store$|\.pytest_cache)")


def render_help(name: str, host: str | None = None) -> str:
    text = (config.WEB_DIR / "help" / f"{name}.md").read_text()
    up = share.upstream_config()
    if up:
        text = text.replace("{{#UPSTREAM}}", "").replace("{{/UPSTREAM}}", "").replace("{{UPSTREAM_NAME}}", up["name"])
    else:
        text = re.sub(r"\{\{#UPSTREAM\}\}.*?\{\{/UPSTREAM\}\}", "", text, flags=re.S)
    if config.APP_NAME == "Forkr":
        text = re.sub(r"\{\{#RENAMED\}\}.*?\{\{/RENAMED\}\}", "", text, flags=re.S)
    else:
        text = text.replace("{{#RENAMED}}", "").replace("{{/RENAMED}}", "")
    return text.replace("{{HOST}}", host or config.PUBLIC_HOST).replace("{{APP}}", config.APP_NAME)


def source_files() -> list[Path]:
    out = [ROOT / f for f in SOURCE_FILES if (ROOT / f).is_file()]
    for d in SOURCE_DIRS:
        out += [p for p in sorted((ROOT / d).rglob("*")) if p.is_file() and not SKIP.search(str(p))]
    return out


def source_archive() -> bytes:
    """tar.gz of the runnable project, with a README written for whoever (or whichever agent) unpacks it."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for p in source_files():
            tar.add(p, arcname=f"forkr/{p.relative_to(ROOT)}")
        extra = {
            "forkr/README.md": render_help("self-host-for-claude", host="the-forkr-you-downloaded-this-from"),
            "forkr/.gitignore": ".venv/\ndata/\n__pycache__/\n*.pyc\n.pytest_cache/\n.DS_Store\n",
        }
        for name, text in extra.items():
            data = text.encode()
            info = tarfile.TarInfo(name); info.size = len(data); info.mtime = int(time.time()); info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def data_archive() -> Path:
    """Uncompressed tar (photos are already compressed) holding data/forkr.db, a consistent snapshot taken
    with sqlite's backup API, data/images/ and data/brand/ (this installation's icons, if any). Share keys, the venv, logs and old backups are left out.
    The caller deletes the file after sending it."""
    tmp = config.DATA_DIR / "tmp"
    tmp.mkdir(exist_ok=True)
    for old in tmp.glob("export-*"):                      # leftovers from an interrupted download
        if time.time() - old.stat().st_mtime > 3600:
            old.unlink(missing_ok=True)
    stamp = f"{int(time.time())}-{id(tmp) % 100000}"
    snap, out = tmp / f"export-{stamp}.db", tmp / f"export-{stamp}.tar"
    for f in (snap, out):                                 # owner only: the snapshot holds password hashes until they are removed below
        os.close(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    src = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    dst = sqlite3.connect(snap)
    try:
        src.backup(dst)
        # The copy goes to whoever asked for it, so sign-in secrets stay behind: on the new server
        # people get fresh logins (scripts/manage_logins.py) and claim their profiles again.
        if dst.execute("SELECT 1 FROM sqlite_master WHERE name = 'logins'").fetchone():
            dst.execute("DELETE FROM user_emails WHERE email IN (SELECT name || '@local' FROM logins)")
            dst.execute("DELETE FROM logins")
            dst.commit()
            dst.execute("VACUUM")
    finally:
        dst.close(); src.close()
    try:
        with tarfile.open(out, "w") as tar:
            tar.add(snap, arcname="data/forkr.db")
            if config.IMAGES_DIR.is_dir():
                tar.add(config.IMAGES_DIR, arcname="data/images")
            if config.BRAND_DIR.is_dir():
                tar.add(config.BRAND_DIR, arcname="data/brand")
    finally:
        snap.unlink(missing_ok=True)
    return out
