"""Runtime configuration: everything comes from environment variables with sane local defaults."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

DATA_DIR = Path(os.environ.get("FORKR_DATA", "./data")).resolve()
DB_PATH = DATA_DIR / "forkr.db"
IMAGES_DIR = DATA_DIR / "images"
TZ_NAME = os.environ.get("TZ") or "UTC"
# Household profiles to seed on first start: FORKR_HOUSEHOLD='[{"name": "...", "emoji": "🍳", "color": "#3b82f6",
# "emails": ["login@example.com"]}]'. Emails are Cloudflare Access identities that auto-select a profile; a
# profile with no email is claimed on first visit. With nothing seeded, the first FORKR_OPEN_PROFILES logins
# create their own profile at "Welcome to Forkr" (who may log in at all is decided by the Access policy).
_DEFAULT_HOUSEHOLD: list[dict] = []


def _household() -> list[dict]:
    raw = os.environ.get("FORKR_HOUSEHOLD")
    if raw is None or not raw.strip():
        return _DEFAULT_HOUSEHOLD
    try:
        people = json.loads(raw)
        return [{"name": str(u["name"]), "emoji": u.get("emoji") or "🍳", "color": u.get("color") or "#3b82f6",
                 "emails": [str(e) for e in u.get("emails") or []]} for u in people]
    except (ValueError, KeyError, TypeError):
        raise SystemExit("FORKR_HOUSEHOLD must be a JSON list of {name, emoji?, color?, emails?}")


HOUSEHOLD = _household()
# How many profiles logins may create themselves: 0 = none, a number = that many in total, "any" = no limit
# (the login policy in front of the app is then the only gate). The first MATCHERS profiles decide matches;
# later ones join as family (they browse, cook, plan and shop; their likes show but are not required).
_open = os.environ.get("FORKR_OPEN_PROFILES", "2").strip().lower()
OPEN_PROFILES = 10**6 if _open in ("any", "unlimited", "all") else int(_open)
MATCHERS = 2
INSTANCE_NAME = os.environ.get("FORKR_NAME", "Forkr")  # how this household is named to a linked one
# What the app calls itself on this installation (page title, home-screen name, texts). Letters, digits,
# spaces and . + - only: the name is stamped into HTML, JS and JSON as-is.
APP_NAME = re.sub(r"[^\w .+-]", "", os.environ.get("FORKR_APP_NAME", "")).strip()[:24] or "Forkr"
# Optional icons for this installation: any of web/icons/*.png placed here (same file names) replaces the
# stock one. Lives with the data, so it is backed up and moves with the household.
BRAND_DIR = DATA_DIR / "brand"
PASS_EXPIRY_DAYS = int(os.environ.get("FORKR_PASS_EXPIRY_DAYS", "90"))
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
# Optional FlareSolverr endpoint, off unless set. Used as a fallback
# when a site blocks plain HTTP clients (Serious Eats, anything behind Akamai/Cloudflare challenges).
FLARESOLVERR_URL = os.environ.get("FORKR_FLARESOLVERR", "").rstrip("/") or None

# Who gets in. There is no open default: until one of these is set up, nobody can use the app.
# "password": the app's own sign-in page; logins are made on the server with scripts/manage_logins.py.
# "access":   a valid Cloudflare Access JWT on every request (a public hostname behind Cloudflare Access).
# "off":      no sign-in at all, for development on your own machine. Answers on localhost only.
AUTH_MODE = os.environ.get("FORKR_AUTH", "password").strip().lower()
if AUTH_MODE not in ("password", "access", "off"):
    raise SystemExit('FORKR_AUTH must be "password", "access" or "off"')
if AUTH_MODE == "off" and os.environ.get("FORKR_NO_SIGNIN_OK", "") != "yes":
    # The localhost check in auth.py cannot see a proxy that does not announce itself, so switching sign-in
    # off takes a second, deliberate setting wherever the app is started from (not only in the container).
    raise SystemExit("FORKR_AUTH=off switches sign-in off: anyone who can reach this port can read and change everything.\n"
                     "It is for development on your own machine. If that is what this is, also set FORKR_NO_SIGNIN_OK=yes.")
SESSION_DAYS = int(os.environ.get("FORKR_SESSION_DAYS", "30"))   # how long a password sign-in lasts
ACCESS_TEAM = os.environ.get("FORKR_ACCESS_TEAM", "")    # <team>.cloudflareaccess.com
ACCESS_AUD = os.environ.get("FORKR_ACCESS_AUD", "")
PUBLIC_HOST = os.environ.get("FORKR_PUBLIC_HOST", "localhost")
BIND_HOST = os.environ.get("FORKR_BIND_HOST", "")  # extra Host a health probe uses (e.g. a docker bridge address)
# Extra host names this app answers to: what other containers in the same compose project call it (the share API).
INTERNAL_HOSTS = [h.strip() for h in os.environ.get("FORKR_INTERNAL_HOSTS", "").split(",") if h.strip()]
# Offer "Run Forkr on your own server" in Settings: download the app's source and this household's data.
MIGRATION = os.environ.get("FORKR_MIGRATION", "0") == "1"
