"""Shared test environment. Set before any test module imports the app (config reads env at import)."""
import os

os.environ.setdefault("FORKR_HOUSEHOLD", '[{"name": "Alex", "emoji": "🍳", "color": "#3b82f6"}, {"name": "Sam", "emoji": "🥑", "color": "#ec4899"}]')
os.environ.setdefault("FORKR_OPEN_PROFILES", "0")
os.environ.setdefault("FORKR_ACCESS_TEAM", "example")
os.environ.setdefault("FORKR_PUBLIC_HOST", "forkr.example.test")
os.environ.setdefault("FORKR_INTERNAL_HOSTS", "forkr")
os.environ.setdefault("TZ", "America/New_York")
os.environ.setdefault("FORKR_NO_SIGNIN_OK", "yes")      # some test modules start the app with sign-in off
