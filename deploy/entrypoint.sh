#!/bin/sh
# Forkr container entrypoint for the stock python:3.12-slim image (no image build needed).
# Keeps a venv on the persistent /data volume and reinstalls only when requirements.txt changes.
set -eu
umask 077   # the data folder holds the household's recipes, photos and password hashes: owner only
if [ "${FORKR_AUTH:-password}" = "off" ] && [ "${FORKR_NO_SIGNIN_OK:-}" != "yes" ]; then
  echo "[entrypoint] FORKR_AUTH=off means NO sign-in: anyone who can reach this port gets in." >&2
  echo "[entrypoint] It is for development on your own machine. If that is what this is, also set FORKR_NO_SIGNIN_OK=yes." >&2
  exit 1
fi
SRC=${FORKR_SRC:-/src}
DATA=${FORKR_DATA:-/data}
VENV="$DATA/venv"
STAMP="$VENV/.requirements.sha256"
WANT=$(sha256sum "$SRC/requirements.txt" | cut -d' ' -f1)
export NLTK_DATA="$DATA/nltk_data"
mkdir -p "$DATA" "$NLTK_DATA"

if [ ! -x "$VENV/bin/python" ] || [ "$(cat "$STAMP" 2>/dev/null || true)" != "$WANT" ]; then
  echo "[entrypoint] (re)building venv at $VENV"
  # Build beside the old venv and swap at the end, so a failed install (pypi down, bad pin) leaves the
  # previous working venv in place and the app still starts.
  rm -rf "$VENV.new"
  python -m venv "$VENV.new"
  "$VENV.new/bin/pip" install --quiet --no-cache-dir --upgrade pip uv
  if "$VENV.new/bin/uv" pip install --quiet --python "$VENV.new/bin/python" -r "$SRC/requirements.txt"; then
    rm -rf "$VENV.old"; [ -d "$VENV" ] && mv "$VENV" "$VENV.old"; mv "$VENV.new" "$VENV"; rm -rf "$VENV.old"
    echo "$WANT" > "$STAMP"
  else
    echo "[entrypoint] venv build FAILED; keeping the previous venv" >&2
    rm -rf "$VENV.new"
  fi
fi

cd "$SRC"
echo "[entrypoint] applying migrations"
"$VENV/bin/python" -c "from app import db; c = db.connect(); print('applied:', db.migrate(c) or 'none'); db.seed_users(c)"

exec "$VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 5
