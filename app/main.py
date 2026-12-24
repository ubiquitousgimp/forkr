"""Forkr: FastAPI application entry point."""
from __future__ import annotations

import asyncio
import os
import logging
import mimetypes
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth, config, db, logins
from .routers import events as events_router, export, grocery, imports, plan, recipes, share, swipes, upstream, users

# python:3.12-slim ships no /etc/mime.types, so register what the PWA serves.
for ext, mime in ((".webp", "image/webp"), (".webmanifest", "application/manifest+json"), (".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".png", "image/png")):
    mimetypes.add_type(mime, ext)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("forkr")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.conn()
    applied = db.migrate(conn)
    if applied:
        log.info("applied migrations: %s", ", ".join(applied))
        from .services.recipes import reindex_all
        log.info("rebuilt search index for %d recipes", reindex_all(conn))
    db.seed_users(conn)
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    yield


# The interactive API pages load their code from a public CDN into this origin, so they exist only in
# development on your own machine (FORKR_AUTH=off).
os.umask(0o077)   # everything this process writes (database, photos, keys, downloads) is the household's: owner only
_DEV = config.AUTH_MODE == "off"
app = FastAPI(title="Forkr", lifespan=lifespan, docs_url="/api/docs" if _DEV else None, redoc_url=None,
              openapi_url="/api/openapi.json" if _DEV else None)
# Order matters: outermost first. Host check → identity gate → gzip → app.
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(auth.AccessGate)
if config.AUTH_MODE != "off":
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h for h in (config.PUBLIC_HOST, "127.0.0.1", "localhost", config.BIND_HOST, *config.INTERNAL_HOSTS) if h])


# Everything the pages load comes from this app, except recipe photos being previewed from their source
# site (img-src https:) and the analytics beacon Cloudflare adds to pages on its way out. No inline
# scripts, so a recipe field that ever reached the page as markup, or a javascript: link, cannot run.
# Behind Cloudflare the edge may add its own analytics beacon to pages; it is allowed only in that mode.
_CF = config.AUTH_MODE == "access"
_CSP = "; ".join((
    "default-src 'self'", "script-src 'self'" + (" https://static.cloudflareinsights.com" if _CF else ""), "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:", "connect-src 'self'" + (" https://cloudflareinsights.com" if _CF else ""), "object-src 'none'",
    "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
))


def _from_another_site(request) -> bool:
    """A request that changes something must come from this app's own pages. The Cloudflare login cookie
    can be sent on requests other sites make (Cloudflare's is SameSite=None), so the browser's own word on
    where a request started is what stops another site from acting as the person signed in here, or from
    signing someone in as somebody else. Scripts send neither header and still need a valid login."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False
    if origin == "null":
        # A browser hides the origin of a form it posts when told to send no referrer (a privacy setting or
        # extension can do that). It still says, in a header no page can set, whether the form was this
        # app's own; a sandboxed frame or a file on disk also says "null" but reports itself as cross-site.
        return request.headers.get("sec-fetch-site") != "same-origin"
    scheme, _, host = origin.partition("://")
    if host != request.headers.get("host"):
        return True
    # https always; plain http only where the app itself is being used over plain http (development, or a
    # password-mode install on a home network), never as a downgrade of an https site.
    return scheme != "https" and not (config.AUTH_MODE == "off" or (config.AUTH_MODE == "password" and scheme == request.url.scheme))


def _odd_address(request) -> bool:
    """Every real address of this app is plain: no "..", ".", doubled or encoded slashes, no backslashes.
    Refusing the rest outright means the login check, the router and the file server can never disagree
    about which thing an address names (the way a proxy and a server did for a sibling app)."""
    path = request.scope["path"]
    raw = (request.scope.get("raw_path") or b"").split(b"?")[0].lower()
    return ("\\" in path or "//" in path or any(part in (".", "..") for part in path.split("/"))
            or any(enc in raw for enc in (b"%2f", b"%5c", b"%2e", b"%00")))


@app.middleware("http")
async def security_headers(request, call_next):
    if _odd_address(request):
        resp = JSONResponse({"detail": "bad address"}, status_code=400)
    elif _from_another_site(request):
        resp = JSONResponse({"detail": "this request came from another site"}, status_code=403)
    else:
        resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    # Nothing about the page goes to other sites. Not "no-referrer": under it a browser posts the sign-in
    # and sign-out forms with "Origin: null", which the check above would have to take on trust.
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if not resp.headers.get("content-type", "").startswith("application/pdf"):  # browsers' PDF viewers and CSP do not mix
        resp.headers.setdefault("Content-Security-Policy", _CSP)
    if not _DEV:  # browsers ignore this over plain http, so it is safe to send always
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return resp
app.include_router(users.router)
app.include_router(recipes.router)
app.include_router(swipes.router)
app.include_router(events_router.router)
app.include_router(plan.router)
app.include_router(grocery.router)
app.include_router(imports.router)
app.include_router(share.router)
app.include_router(upstream.router)
app.include_router(export.router)


_upstream_health: dict = {"at": 0.0, "value": None}


@app.api_route("/healthz", methods=["GET", "HEAD"])   # HEAD: the page's "am I still signed in" probe (web/js/api.js)
def healthz():
    import time
    from .services import share
    n = db.conn().execute("SELECT count(*) FROM recipes").fetchone()[0]
    out = {"ok": True, "recipes": n}
    if share.upstream_config():  # linked to another household: say whether its share API answers (cached a minute)
        if time.time() - _upstream_health["at"] > 60:
            try:
                info = share._get("/api/share/info").json()
                _upstream_health.update(at=time.time(), value=f"ok ({info['recipes']} recipes shared)")
            except Exception:
                _upstream_health.update(at=time.time(), value="unreachable")   # no detail: this route needs no sign-in
        out["upstream"] = _upstream_health["value"]
    return out


# --- built-in sign-in (FORKR_AUTH=password; see logins.py). The gate lets these three through unsigned. ---

def _password_mode() -> None:
    if config.AUTH_MODE != "password":
        raise HTTPException(404)


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    _password_mode()
    conn = db.conn()
    if logins.session_name(conn, request.cookies.get(logins.COOKIE)):
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(logins.page(none_yet=logins.count(conn) == 0), headers={"Cache-Control": "no-store"})


@app.post("/api/login", include_in_schema=False)
async def login(request: Request):
    _password_mode()
    from urllib.parse import parse_qs
    # Anyone can call this, so nothing about it may be expensive before the limits below have had their say.
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > 4096:
        raise HTTPException(413, "too long")
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > 4096:
            raise HTTPException(413, "too long")
    form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
    name, password = form.get("name", [""])[0][:64], form.get("password", [""])[0]
    clean = logins.clean_name(name) or ""
    quiet = {"Cache-Control": "no-store"}
    key = logins.bucket(clean, request.cookies.get(logins.DEVICE))
    for _ in range(8):              # a full house usually clears within a moment: wait up to two seconds for a turn
        state, wait = logins.begin(key)
        if state != "busy":
            break
        await asyncio.sleep(0.25)
    if state == "wait":
        return HTMLResponse(logins.page(f"Too many wrong tries. Wait {max(1, round(wait / 60))} min and try again.", clean),
                            status_code=429, headers={**quiet, "Retry-After": str(wait)})
    if state == "busy":
        return HTMLResponse(logins.page("Busy right now. Try again in a moment.", clean), status_code=503, headers={**quiet, "Retry-After": str(wait)})
    def attempt():
        try:
            conn = db.conn()
        except BaseException:
            logins.cancel(key)      # the try never reached a password check: give its slot back
            raise
        return logins.sign_in(conn, name, password, key)
    found = await run_in_threadpool(attempt)   # hashing is slow on purpose
    if found is None:
        return HTMLResponse(logins.page("Wrong name or password.", clean), status_code=401, headers=quiet)
    who, epoch = found
    resp = RedirectResponse("/", status_code=303, headers=quiet)
    # https as the proxy reports it, or as the browser itself says in Origin (a proxy that forgot X-Forwarded-Proto)
    secure = request.url.scheme == "https" or request.headers.get("origin", "").lower().startswith("https://")
    resp.set_cookie(logins.COOKIE, logins.new_session(who, epoch), max_age=config.SESSION_DAYS * 86400, path="/",
                    httponly=True, samesite="lax", secure=secure)
    if logins.bucket(who, request.cookies.get(logins.DEVICE)) == who:        # first sign-in from this browser
        resp.set_cookie(logins.DEVICE, logins.new_device(who), max_age=365 * 86400, path="/", httponly=True, samesite="lax", secure=secure)
    return resp


@app.post("/api/logout", include_in_schema=False)
def logout():
    _password_mode()
    # What this browser saved for offline use is dropped by the page's own Sign out button before it posts
    # here, and by the service worker at the first refused request. (Not with a Clear-Site-Data header: in
    # Chrome that unregisters the worker mid-request, the page reloads itself and the sign-out is lost.)
    resp = RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
    resp.delete_cookie(logins.COOKIE, path="/")
    return resp


class ImageFiles(StaticFiles):
    """Only the two WebP renditions are served; originals (which may carry a phone's location data) stay on
    disk for re-processing. Long cache: URLs carry ?v=."""

    async def get_response(self, path: str, scope):
        if path.rsplit("/", 1)[-1] not in ("card.webp", "thumb.webp"):
            raise HTTPException(404)
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return resp


app.mount("/images", ImageFiles(directory=str(config.IMAGES_DIR), check_dir=False), name="images")


def _build_id() -> str:
    """Short hash of every shell file, so any change yields new asset URLs (?v=...) and no cache,
    edge or browser or service worker, can hand out a stale mix."""
    import hashlib
    h = hashlib.sha1()
    for p in sorted(config.WEB_DIR.rglob("*")):
        if p.is_file() and p.suffix in (".html", ".js", ".css", ".webmanifest"):
            h.update(p.relative_to(config.WEB_DIR).as_posix().encode()); h.update(p.read_bytes())
    # The installation's own name and icons are part of the shell too (see config.APP_NAME, BRAND_DIR).
    h.update(config.APP_NAME.encode())
    if config.BRAND_DIR.is_dir():
        for p in sorted(config.BRAND_DIR.glob("*.png")):
            h.update(p.name.encode()); h.update(p.read_bytes())
    return h.hexdigest()[:10]


BUILD = _build_id()
log.info("web build %s", BUILD)
_TEXT = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".webmanifest": "application/manifest+json"}


def _inside_web(rel: str):
    """The file this address names, only if it really is a file inside the web folder (after resolving
    any ".." and links). A plain text-prefix test is not enough: /src/web-old starts with /src/web."""
    path = (config.WEB_DIR / rel).resolve()
    if not path.is_relative_to(config.WEB_DIR.resolve()) or not path.is_file():
        raise HTTPException(404)
    return path


def _shell(rel: str, versioned: bool = False) -> Response:
    path = _inside_web(rel)
    body = path.read_text().replace("__V__", BUILD).replace("__APP__", config.APP_NAME)
    # Entry points (/, index.html, sw.js) are never cached; everything else is requested with ?v=<hash>
    # and can be cached forever, so a deploy costs one small HTML fetch instead of 14 files.
    cache = "private, max-age=31536000, immutable" if versioned else "no-store"
    return Response(body, media_type=_TEXT[path.suffix], headers={"Cache-Control": cache})


@app.get("/", include_in_schema=False)
def index():
    return _shell("index.html")


@app.get("/help/{name}.md", include_in_schema=False)
def help_page(name: str):
    """Instructions an AI assistant can follow, filled in for this instance (see services.export.render_help)."""
    from .services import export
    if name not in export.HELP_PAGES or (name == "self-host-for-claude" and not config.MIGRATION):
        raise HTTPException(404)
    return Response(export.render_help(name), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/{rel:path}", include_in_schema=False)
def web_file(rel: str, v: str | None = None):
    # Lower-case only: on a case-insensitive disk /HELP/x.md or /SW.JS would name the same file as the
    # lower-case address while slipping past the rules written for it. The help texts are templates that
    # help_page above fills in; the raw files are not served.
    if rel != rel.lower() or rel.startswith("help/"):
        raise HTTPException(404)
    if rel.rsplit(".", 1)[-1] in ("html", "js", "css", "webmanifest") and "." in rel:
        return _shell(rel, versioned=(v == BUILD and rel not in ("index.html", "sw.js")))
    path = _inside_web(rel)
    if path.parent == config.WEB_DIR / "icons" and (config.BRAND_DIR / path.name).is_file():
        path = config.BRAND_DIR / path.name          # this installation's own icon, same file name
    cache = "private, max-age=31536000, immutable" if v == BUILD else "private, max-age=86400"
    return FileResponse(path, headers={"Cache-Control": cache})
