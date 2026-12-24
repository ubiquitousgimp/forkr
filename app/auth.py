"""Request identity: every request passes through AccessGate below before it reaches the app.

FORKR_AUTH=password (the default): a session cookie from the app's own sign-in page (see logins.py).
FORKR_AUTH=access: a valid Cloudflare Access JWT (Cf-Access-Jwt-Assertion) signed by the team's keys and
issued for this app's audience. Either way the verified login selects the profile.

Development (FORKR_AUTH=off): the X-Forkr-User header from the profile chooser is trusted, and the app
only answers requests addressed to localhost.
"""
from __future__ import annotations

import logging
import re
import threading
import time

import httpx
import jwt
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from . import config

log = logging.getLogger(__name__)
_JWKS: dict = {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False}
_JWKS_TTL = 6 * 3600
_JWKS_BACKOFF = 60          # after a failed download, don't try again for this long...
_JWKS_BACKOFF_EMPTY = 3     # ...unless there are no keys at all (just started): nothing works until one succeeds
_LEEWAY = 60
_lock = threading.Lock()
_downloaded = threading.Condition(_lock)


_FORCED = 0.0     # when an unknown key id last forced a refresh
_LOG_MAX = 1_000_000


def _jwks(force: bool = False) -> list[dict]:
    """The team's signing keys. The last good set is kept on any failure, and a failed download is not tried
    again for a minute. The download happens outside the lock and one at a time: other requests go on with
    the keys we have instead of waiting for it. With no keys at all (the app has just started) there is
    nothing to go on with, so a request waits for the download under way, and a failed one is tried again
    after a few seconds: a server that starts before its network is up must not stay shut for a minute."""
    with _lock:
        if _JWKS["keys"] is None and _JWKS.get("fetching"):
            _downloaded.wait_for(lambda: not _JWKS.get("fetching"), timeout=12)
        backoff = _JWKS_BACKOFF_EMPTY if _JWKS["keys"] is None else _JWKS_BACKOFF
        stale = force or _JWKS["keys"] is None or time.time() - _JWKS["fetched"] > _JWKS_TTL
        fetch = stale and not _JWKS.get("fetching") and time.time() - _JWKS.get("failed", 0.0) > backoff
        if fetch:
            _JWKS["fetching"] = True
    if fetch:
        try:
            keys = httpx.get(f"https://{config.ACCESS_TEAM}.cloudflareaccess.com/cdn-cgi/access/certs", timeout=10).json()["keys"]
            with _lock:
                _JWKS.update(keys=keys, fetched=time.time(), failed=0.0)
        except Exception as exc:
            with _lock:
                _JWKS["failed"] = time.time()
            log.warning("Access JWKS refresh failed: %s", exc)
        finally:
            with _lock:
                _JWKS["fetching"] = False
                _downloaded.notify_all()
    keys = _JWKS["keys"]
    if keys is None:
        raise HTTPException(503, "identity provider unavailable")
    return keys


def verify_access_jwt(token: str) -> dict:
    """Returns the claims, or raises 401. A key id we do not know triggers one refresh of the key set, at
    most once a minute and never at the cost of the keys we have: junk tokens must not be able to lock
    real logins out or make every request wait on a download."""
    global _FORCED
    for attempt in (0, 1):
        try:
            header = jwt.get_unverified_header(token)
            key = next((k for k in _jwks(force=attempt == 1) if k.get("kid") == header.get("kid")), None)
            if key is None:
                raise jwt.InvalidKeyError("unknown kid")
            return jwt.decode(token, jwt.PyJWK(key).key, algorithms=["RS256"], audience=config.ACCESS_AUD, leeway=_LEEWAY)
        except jwt.InvalidKeyError:
            if attempt == 0 and time.time() - _FORCED > 60:
                _FORCED = time.time()
                continue  # one rate-limited refresh for a rotated key; the keys we have stay usable meanwhile
            raise HTTPException(401, "unrecognised signing key")
        except jwt.ExpiredSignatureError:
            raise HTTPException(401, "session expired")
        except jwt.PyJWTError as exc:
            raise HTTPException(401, f"invalid identity token: {exc.__class__.__name__}")
    raise HTTPException(401, "invalid identity token")


def _log_reject(request: Request, token: str, reason: str) -> None:
    """Rejected identities go to data/logs/auth.log (claims only, never the token) so a browser that
    keeps getting 401s can be diagnosed without browser devtools."""
    try:
        try:
            c = jwt.decode(token, options={"verify_signature": False})
            who = {k: str(c.get(k))[:80] for k in ("aud", "email", "common_name", "iss", "exp", "type", "sub") if c.get(k) is not None}
        except Exception as exc:
            who = {"undecodable": exc.__class__.__name__}
        d = config.DATA_DIR / "logs"; d.mkdir(exist_ok=True)
        if (d / "auth.log").exists() and (d / "auth.log").stat().st_size > _LOG_MAX:   # one old file is kept
            (d / "auth.log").replace(d / "auth.log.1")
        with open(d / "auth.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} 401 {reason} path={request.scope['path'][:120]!r} "
                    f"src={'header' if request.headers.get('cf-access-jwt-assertion') else 'cookie'} "
                    f"ua={request.headers.get('user-agent', '')[:80]!r} claims={who}\n")
    except Exception:
        pass


_LOCAL_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?", re.I)
_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "via", "cf-connecting-ip")


def _addressed_to_this_machine(request: Request) -> bool:
    """FORKR_AUTH=off: was this request typed into a browser on the machine the app runs on? Judged by the
    Host header as sent (exactly one, a localhost name) and by the absence of any proxy's fingerprints.
    This catches the app being published by accident. It is not a lock: whoever can reach the port can
    write these headers themselves, so `off` stays a mode for your own machine."""
    hosts = request.headers.getlist("host")
    if len(hosts) != 1 or any(h in request.headers for h in _PROXY_HEADERS):
        return False
    host = hosts[0].strip()
    return bool(_LOCAL_HOST.fullmatch(host)) or host.rsplit(":", 1)[0].lower() in [h.lower() for h in config.INTERNAL_HOSTS]


class AccessGate(BaseHTTPMiddleware):
    """Reject anything without a valid identity (except /healthz and the sign-in page). Stores it on request.state."""

    async def dispatch(self, request: Request, call_next):
        path = request.scope["path"]      # what the router goes by; request.url is rebuilt from the caller's Host header
        if path.startswith("/api/share/"):
            # The linked household's server, not a person: a share key instead of a login, read-only routes.
            from fastapi.responses import JSONResponse
            from .services import share
            label = share.check_key(request.headers.get("x-forkr-share-key"))
            if label is None:
                return JSONResponse({"detail": "sharing is not enabled for this caller"}, status_code=401)
            request.state.access_email = None
            request.state.share_client = label
            return await call_next(request)
        if path == "/healthz":
            request.state.access_email = None
            return await call_next(request)
        if config.AUTH_MODE == "off":
            # No sign-in at all, so this mode is for the machine the app runs on. A browser coming through
            # a public name or a proxy is turned away, so switching sign-in off can not quietly publish the app.
            if not _addressed_to_this_machine(request):
                from fastapi.responses import JSONResponse
                return JSONResponse({"detail": "sign-in is switched off (FORKR_AUTH=off), so this app only answers on localhost"}, status_code=403)
            request.state.access_email = None
            return await call_next(request)
        if config.AUTH_MODE == "password":
            from fastapi.responses import JSONResponse, RedirectResponse
            from . import db, logins
            if path in ("/login", "/api/login", "/api/logout"):
                request.state.access_email = None
                return await call_next(request)
            name = logins.session_name(db.conn(), request.cookies.get(logins.COOKIE))
            if name is None:
                # Only the app's one page is sent to the sign-in page. Every other address gets a plain 401:
                # redirected there, the sign-in page would come back as that script's, photo's or style
                # sheet's "content", and a service worker would save it under that address. (Going by the
                # address, not by Sec-Fetch-Dest: a service worker passing a page load on does not send it.)
                if path != "/" or request.method not in ("GET", "HEAD"):
                    return JSONResponse({"detail": "no identity: sign in at /login"}, status_code=401, headers={"Cache-Control": "no-store"})
                return RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
            request.state.access_email = logins.identity(name)
            return await call_next(request)
        if not config.ACCESS_AUD or not config.ACCESS_TEAM:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": f"this {config.APP_NAME} is not set up for logins yet"}, status_code=503)
        token = request.headers.get("cf-access-jwt-assertion") or request.cookies.get("CF_Authorization")
        if not token:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "no identity: open this app via https://" + config.PUBLIC_HOST}, status_code=401)
        try:
            claims = await run_in_threadpool(verify_access_jwt, token)   # may download the team's keys: never on the event loop
        except HTTPException as exc:
            from fastapi.responses import JSONResponse
            _log_reject(request, token, exc.detail)
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        # Browser logins carry `email`; Access service tokens carry `common_name` (the client id), which is
        # bound to a profile in user_emails just like an address.
        request.state.access_email = (claims.get("email") or claims.get("common_name") or "").lower() or None
        return await call_next(request)
