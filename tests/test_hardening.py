"""Access gate, SSRF guard, swipe upsert, and stable grocery ids after regenerate."""
import os
import pathlib
import tempfile
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

tmp = tempfile.mkdtemp()
os.environ["FORKR_DATA"] = tmp
os.environ["FORKR_AUTH"] = "access"
os.environ["FORKR_ACCESS_AUD"] = "test-aud"

from app import auth, config, db  # noqa: E402
from app.services import recipes, scrape, swipes  # noqa: E402

config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"; config.IMAGES_DIR = config.DATA_DIR / "images"
config.AUTH_MODE = "access"; config.ACCESS_AUD = "test-aud"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUB = KEY.public_key()


@pytest.fixture(autouse=True)
def jwks(monkeypatch):
    jwk = jwt.PyJWK.from_dict({**jwt.algorithms.RSAAlgorithm.to_jwk(PUB, as_dict=True), "kid": "k1", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(auth, "_JWKS", {"keys": [jwk._jwk_data], "fetched": time.time(), "failed": 0.0, "fetching": False})


def token(email="alex@example.com", aud="test-aud", kid="k1", exp=None):
    claims = {"email": email, "aud": aud, "iat": int(time.time()), "exp": exp or int(time.time()) + 600, "iss": "https://example.cloudflareaccess.com"}
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": kid})


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    with TestClient(app, base_url="http://forkr.example.test") as c:
        yield c


def test_gate_rejects_missing_and_bad_tokens(client):
    assert client.get("/healthz").status_code == 200 and client.head("/healthz").status_code == 200
    r = client.get("/api/users/me")
    assert r.status_code == 401 and "identity" in r.json()["detail"]
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token(aud="other")}).status_code == 401
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token(exp=int(time.time()) - 120)}).status_code == 401
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": "garbage"}).status_code == 401
    # spoofed header alone means nothing in access mode
    assert client.get("/api/users/me", headers={"X-Forkr-User": "1"}).status_code == 401


def test_gate_accepts_valid_token_and_claims_once(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    me = client.get("/api/users/me", headers=h).json()
    assert me["access_email"] == "alex@example.com" and me["user"] is None and me["auth"] == "access"
    users = client.get("/api/users", headers=h).json()
    assert "emails" not in users[0] and "claimed" in users[0]
    # X-Forkr-User is ignored: still unresolved
    assert client.get("/api/users/me", headers={**h, "X-Forkr-User": "1"}).json()["user"] is None
    assert client.post("/api/users/claim", json={"user_id": 1}, headers=h).status_code == 200
    assert client.get("/api/users/me", headers=h).json()["user"]["id"] == 1
    # same login can't rebind; another login can't take a claimed profile
    assert client.post("/api/users/claim", json={"user_id": 2}, headers=h).status_code == 409
    h2 = {"Cf-Access-Jwt-Assertion": token(email="other@example.com")}
    assert client.post("/api/users/claim", json={"user_id": 1}, headers=h2).status_code == 409
    # can only edit your own profile
    assert client.patch("/api/users/2", json={"name": "x"}, headers=h).status_code == 403
    assert client.patch("/api/users/1", json={"name": "Zib Testname"}, headers=h).status_code == 200
    # cookie form works too
    client.cookies.set("CF_Authorization", token())
    assert client.get("/api/users/me").json()["user"]["id"] == 1


def test_service_token_maps_common_name(client):
    claims = {"common_name": "abc123.access", "aud": "test-aud", "iat": int(time.time()), "exp": int(time.time()) + 600}
    h = {"Cf-Access-Jwt-Assertion": jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})}
    assert client.get("/api/users/me", headers=h).json()["user"] is None
    assert client.post("/api/users/claim", json={"user_id": 1}, headers=h).status_code == 200
    assert client.get("/api/users/me", headers=h).json()["user"]["id"] == 1


def test_host_check(client):
    h = {"Cf-Access-Jwt-Assertion": token(), "Host": "evil.example"}
    assert client.get("/healthz", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://localhost:8000/", "http://192.168.7.20:8000/", "http://10.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest", "http://[fd7a:115c::1]/", "ftp://example.com/", "http://example.com:22/", "http://forkr.internal/"])
def test_ssrf_guard_rejects_private(url):
    with pytest.raises(scrape.ScrapeError):
        scrape.assert_public_url(url)


def test_ssrf_guard_allows_public(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    scrape.assert_public_url("https://example.com/recipe")
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443)), (2, 1, 6, "", ("10.0.0.5", 443))])
    with pytest.raises(scrape.ScrapeError):  # any private A record poisons it (DNS rebinding style)
        scrape.assert_public_url("https://example.com/recipe")


@pytest.fixture
def conn():
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    c = db.connect(); db.migrate(c); db.seed_users(c)
    for i in range(3):
        recipes.insert_recipe(c, {"title": f"R{i}", "ingredients": ["1 egg", "2 cups flour"], "instructions": [{"heading": None, "text": "cook"}], "tags": []}, parse_ingredients=False)
    return c


def test_swipe_upsert_keeps_one_row(conn):
    for d in ("like", "pass", "like", "super"):
        swipes.swipe(conn, 1, 1, d)
    rows = conn.execute("SELECT direction FROM swipes WHERE user_id = 1 AND recipe_id = 1").fetchall()
    assert [r[0] for r in rows] == ["super"]


def test_regenerate_keeps_item_ids(conn):
    from datetime import date
    from app.services import grocery, plan
    monday = date(2026, 9, 28)
    plan.add_entry(conn, monday, 0, "dinner", recipe_id=1, label=None, servings=None, created_by=1)
    first = grocery.generate(conn, monday)
    ids = {i["item"]: i["id"] for i in first["items"]}
    egg = next(i for i in first["items"] if "egg" in i["item"])
    conn.execute("UPDATE grocery_items SET checked = 1 WHERE id = ?", (egg["id"],))
    plan.add_entry(conn, monday, 1, "dinner", recipe_id=2, label=None, servings=None, created_by=1)
    second = grocery.generate(conn, monday)
    ids2 = {i["item"]: i["id"] for i in second["items"]}
    assert ids2 == ids  # same lines, same ids: queued checkbox writes keyed by id still land
    assert next(i for i in second["items"] if "egg" in i["item"])["checked"] == 1  # display unchanged (unparsed) → kept
    conn.execute("DELETE FROM meal_plan")
    assert grocery.generate(conn, monday)["items"] == []  # lines the plan no longer produces are removed


def test_shopping_window_drops_past_days(conn):
    from datetime import date
    from app.services import grocery, plan
    monday = date(2026, 10, 19)
    # Mon: R0 (1 egg), Wed: R1 (1 egg), Sat: R2 (1 egg)
    for day, rid in ((0, 1), (2, 2), (5, 3)):
        plan.add_entry(conn, monday, day, "dinner", recipe_id=rid, label=None, servings=None, created_by=1)
    assert grocery.window(monday, 0, today=date(2026, 10, 21)) == (2, 6)      # Wednesday, rest of week
    assert grocery.window(monday, 2, today=date(2026, 10, 21)) == (2, 3)      # Wednesday, 2-day trip
    assert grocery.window(monday, 3, today=date(2026, 10, 24)) == (5, 6)      # Saturday, clipped at Sunday
    assert grocery.window(monday, 1, today=date(2026, 11, 2)) == (0, 0)       # another week: from Monday
    whole = grocery.generate(conn, monday, 0, 6)
    assert [s["title"] for s in next(i for i in whole["items"] if "egg" in i["item"])["sources"]] == ["R0", "R1", "R2"]
    wed = grocery.generate(conn, monday, 2, 6)
    egg = next(i for i in wed["items"] if "egg" in i["item"])
    assert [s["title"] for s in egg["sources"]] == ["R1", "R2"]               # Monday's dish is gone
    assert (wed["from_day"], wed["to_day"]) == (2, 6) and [d["title"] for d in wed["dishes"]] == ["R1", "R2"]
    just_wed = grocery.generate(conn, monday, 2, 2)
    assert [s["title"] for s in next(i for i in just_wed["items"] if "egg" in i["item"])["sources"]] == ["R1"]
    assert grocery.set_shop_span(conn, 2) == 2 and grocery.shop_span(conn) == 2
    with pytest.raises(ValueError):
        grocery.set_shop_span(conn, 5)


def test_cross_site_writes_are_refused(client):
    """The Access cookie is SameSite=None, so another site can make a signed-in browser send requests here.
    Anything that changes data must come from this app's own pages (or from a script, which sends no Origin)."""
    h = {"Cf-Access-Jwt-Assertion": token()}
    assert client.post("/api/users/claim", json={"user_id": 1}, headers=h).status_code == 200            # a script
    own = {**h, "Origin": "https://forkr.example.test", "Sec-Fetch-Site": "same-origin"}
    assert client.patch("/api/users/1", json={"name": "Al"}, headers=own).status_code == 200              # the app itself
    for bad in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://forkr.example.test"},
                {"Origin": "https://forkr.example.test.evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://evil.example", "Sec-Fetch-Site": "same-origin"}):
        for method in ("post", "put", "patch", "delete"):
            r = client.request(method, "/api/users/1", json={"name": "Hacked"}, headers={**h, **bad})
            assert r.status_code == 403 and "another site" in r.json()["detail"], (bad, method, r.status_code)
    assert client.get("/api/users/me", headers=h).json()["user"]["name"] == "Al"
    # Reading is not blocked: links from other sites, bookmarks and the login redirect all arrive cross-site.
    assert client.get("/", headers={**h, "Sec-Fetch-Site": "cross-site"}).status_code == 200
    assert client.get("/api/users/me", headers={**h, "Origin": "https://evil.example"}).status_code == 200


def test_security_headers_and_no_api_docs(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    for path in ("/", "/js/app.js", "/api/users/me", "/nope", "/healthz"):
        r = client.get(path, headers=h)
        assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff", path
        assert r.headers["strict-transport-security"].startswith("max-age="), path
        csp = r.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and "unsafe-eval" not in csp, path
    assert "'unsafe-inline'" not in client.get("/", headers=h).headers["content-security-policy"].split("script-src")[1].split(";")[0]
    # The page itself must not need an inline script (the policy would block it).
    import re
    page = client.get("/", headers=h).text
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page), "inline <script> in index.html"
    assert not re.search(r"\son[a-z]+=", page), "inline event handler in index.html"
    # Swagger UI loads its code from a public CDN into this origin; it stays off outside local development.
    assert client.get("/api/docs", headers=h).status_code == 404
    assert client.get("/api/openapi.json", headers=h).status_code == 404


def test_static_files_stay_inside_the_web_folder(client, tmp_path, monkeypatch):
    web = tmp_path / "web"; web.mkdir(); (web / "ok.txt").write_text("fine")
    (tmp_path / "web-private").mkdir(); (tmp_path / "web-private" / "secret.txt").write_text("secret")
    (tmp_path / "web-private" / "secret.js").write_text("secret")
    monkeypatch.setattr(config, "WEB_DIR", web)
    h = {"Cf-Access-Jwt-Assertion": token()}
    assert client.get("/ok.txt", headers=h).text == "fine"
    for path in ("/..%2fweb-private/secret.txt", "/..%2fweb-private/secret.js", "/%2e%2e/web-private/secret.txt", "/x/..%2f..%2fweb-private/secret.txt"):
        r = client.get(path, headers=h)
        assert r.status_code in (400, 404) and "secret" not in r.text, path
    from fastapi import HTTPException
    from app import main
    for rel in ("../web-private/secret.txt", "x/../../web-private/secret.js", "/etc/passwd", "nope.txt"):
        with pytest.raises(HTTPException):
            main._inside_web(rel)
    (web / "link.txt").symlink_to(tmp_path / "web-private" / "secret.txt")      # a link out of the folder is refused too
    with pytest.raises(HTTPException):
        main._inside_web("link.txt")
    assert main._inside_web("ok.txt") == (web / "ok.txt").resolve()


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "javascript://example.com/%0aalert(1)", " JavaScript://example.com/%0aalert(1)",
                                 "data:text/html,<script>alert(1)</script>", "vbscript:x", "file:///etc/passwd", "//example.com/x", "example.com/x", "https://"])
def test_only_web_links_are_stored(conn, bad):
    """A recipe's source link is shown as a link people tap, so only real web addresses may be saved,
    whatever the page being imported (or a caller of the API) claims."""
    base = {"title": "T", "ingredients": [], "instructions": [], "tags": []}
    rid = recipes.insert_recipe(conn, {**base, "source_url": bad, "source_site": "example.com", "image_source_url": bad}, parse_ingredients=False)
    row = conn.execute("SELECT source_url, source_site, image_source_url FROM recipes WHERE id = ?", (rid,)).fetchone()
    assert tuple(row) == (None, None, None)
    good = recipes.insert_recipe(conn, {**base, "source_url": "https://example.com/r/1", "source_site": "example.com", "image_source_url": "http://example.com/a.jpg"}, parse_ingredients=False)
    recipes.update_recipe(conn, good, {"source_url": bad, "image_source_url": bad}, parse_ingredients=False)
    assert tuple(conn.execute("SELECT source_url, source_site, image_source_url FROM recipes WHERE id = ?", (good,)).fetchone()) == (None, None, None)


def test_web_links_are_kept(conn):
    base = {"title": "T", "ingredients": [], "instructions": [], "tags": []}
    rid = recipes.insert_recipe(conn, {**base, "source_url": "https://Example.com/r/1?x=1#top", "source_site": "example.com", "image_source_url": "http://example.com/a.jpg"}, parse_ingredients=False)
    assert tuple(conn.execute("SELECT source_url, source_site, image_source_url FROM recipes WHERE id = ?", (rid,)).fetchone()) == ("https://Example.com/r/1?x=1#top", "example.com", "http://example.com/a.jpg")
    recipes.update_recipe(conn, rid, {"title": "Renamed"}, parse_ingredients=False)   # a partial update leaves the link alone
    assert conn.execute("SELECT source_url FROM recipes WHERE id = ?", (rid,)).fetchone()[0] == "https://Example.com/r/1?x=1#top"


def test_typed_source_gets_its_scheme():
    from app.services.normalize import web_url
    assert web_url("kingarthurbaking.com", typed=True) == "https://kingarthurbaking.com"
    assert web_url(" KingArthurBaking.com/recipes/x-recipe ", typed=True) == "https://KingArthurBaking.com/recipes/x-recipe"
    assert web_url("https://example.com/a", typed=True) == "https://example.com/a"
    for bad in ("javascript:alert(1)", "javascript://example.com/%0aalert(1)", "grandma's card", "", None, "data:text/html,x", "a.b c"):
        assert web_url(bad, typed=True) is None, bad
    assert web_url("example.com/x") is None   # only what a person typed is completed


# --- fetching pages and photos must never touch the home network ---

def _public_dns(monkeypatch):
    def fake(host, port, *a, **k):
        ip = host if host[0].isdigit() else "93.184.216.34"
        return [(2, 1, 6, "", (ip, port))]
    monkeypatch.setattr("socket.getaddrinfo", fake)


def test_photo_download_checks_every_redirect(monkeypatch):
    import httpx
    from app.services import images
    _public_dns(monkeypatch)
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "public.example":
            return httpx.Response(302, headers={"Location": "http://192.168.1.50/relay/0?turn=off"})
        if request.url.host == "192.168.1.50":
            return httpx.Response(302, headers={"Location": "https://cdn.example/a.jpg"})
        return httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=b"x")
    monkeypatch.setattr(images, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ValueError):
        images.fetch_and_store(1, "https://public.example/a.jpg")
    assert seen == ["https://public.example/a.jpg"], "the address inside the home network must never be requested"


def test_answer_from_a_private_address_is_refused():
    """A name can resolve to a public address when checked and a private one when connected to."""
    class Stream:
        def __init__(self, ip): self.ip = ip
        def get_extra_info(self, key): return (self.ip, 443) if key == "server_addr" else None
    class Resp:
        def __init__(self, ip): self.extensions = {"network_stream": Stream(ip)}
    for ip in ("192.168.1.50", "10.0.0.5", "127.0.0.1", "172.20.0.1", "100.64.0.9", "169.254.1.1", "::1", "fd7a:115c::1", "::ffff:192.168.1.1"):
        with pytest.raises(scrape.ScrapeError):
            scrape.assert_public_peer(Resp(ip))
    scrape.assert_public_peer(Resp("93.184.216.34"))
    scrape.assert_public_peer(Resp("2606:2800:220:1:248:1893:25c8:1946"))


def test_browser_fallback_refuses_a_page_that_ended_up_inside(monkeypatch):
    import httpx
    _public_dns(monkeypatch)
    monkeypatch.setattr(config, "FLARESOLVERR_URL", "http://solver.test")
    answer = {"status": "ok", "solution": {"status": 200, "url": "http://192.168.1.50:8080/", "response": "<html>private</html>"}}
    monkeypatch.setattr(httpx.Client, "post", lambda self, url, **k: httpx.Response(200, json=answer))
    with pytest.raises(scrape.ScrapeError):
        scrape.fetch_via_flaresolverr("https://public.example/recipe")
    answer["solution"]["url"] = "https://public.example/recipe/final"
    assert scrape.fetch_via_flaresolverr("https://public.example/recipe") == ("<html>private</html>", "https://public.example/recipe/final")


def test_photo_failure_says_nothing_about_the_cause(conn, monkeypatch):
    from app.routers import imports
    from app.services import images
    said = set()
    for exc in (ValueError("not an image: application/json"), ConnectionError("refused"), TimeoutError("slow")):
        def boom(rid, url, exc=exc): raise exc
        monkeypatch.setattr(images, "fetch_and_store", boom)
        said.add(imports._fetch_image(conn, 1, "https://public.example/a.jpg"))
    assert len(said) == 1 and "Error" not in said.pop()


def test_only_plain_addresses_reach_the_app(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    client.post("/api/users/claim", json={"user_id": 1}, headers=h)
    for path in ("/x/..%2findex.html", "/js//app.js", "/x/%2e%2e/index.html", "/..%5cindex.html", "/x%5c..%5cindex.html",
                 "/api/share/..%2f..%2findex.html", "/healthz/..%2fapi/users/me", "/api/users/%2e%2e/users/me", "/%2e", "/index.html%00.png"):
        r = client.get(path, headers=h)
        assert r.status_code == 400, (path, r.status_code)
    # The test client tidies a literal ".." away before sending, so the plain spellings are checked on the function.
    from types import SimpleNamespace
    from app import main
    odd = lambda path, raw=None: main._odd_address(SimpleNamespace(scope={"path": path, "raw_path": (raw or path).encode()}))
    for path in ("/x/../index.html", "/./index.html", "/index.html/.", "/api/users/../users/me", "/x\\..\\index.html", "/a//b", "//index.html", "/.."):
        assert odd(path), path
    assert odd("/index.html", "/index%2Ehtml") and odd("/a/b", "/a%2Fb") and odd("/a\\b", "/a%5Cb")
    for path in ("/", "/index.html", "/js/app.js", "/api/recipes/12/pdf", "/images/3/card.webp", "/.well-known/x", "/help/import-for-claude.md"):
        assert not odd(path), path
    for path in ("/", "/index.html", "/js/app.js", "/api/users/me", "/healthz", "/api/recipes?q=a/../b&x=%2f"):
        assert client.get(path, headers=h).status_code == 200, path
    # The help pages are filled in per installation by their own route; the raw templates are not served.
    assert client.get("/help/import-for-claude.md", headers=h).status_code == 200
    assert client.get("/help/self-host-for-claude.md", headers=h).status_code == 404          # FORKR_MIGRATION is off
    assert client.get("/HELP/self-host-for-claude.md", headers=h).status_code == 404


def test_unknown_signing_key_does_not_cost_the_good_keys(client, monkeypatch):
    import httpx
    calls = []
    def down(*a, **k): calls.append(1); raise httpx.ConnectError("no route")
    monkeypatch.setattr(httpx, "get", down)
    monkeypatch.setattr(auth, "_FORCED", 0.0, raising=False)
    for _ in range(5):
        assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token(kid="nope")}).status_code == 401
    assert len(calls) <= 1, "one refresh attempt at most, however many bad tokens arrive"
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200   # real logins still work


def test_a_slow_key_download_holds_nobody_up(client, monkeypatch):
    """A token with an unknown key id forces one refresh of the signing keys. Requests with a good token must
    not wait for that download: it runs off the event loop, outside the lock, with the old keys still in use."""
    import threading
    started, release = threading.Event(), threading.Event()

    class Slow:
        def json(self):
            return {"keys": auth._JWKS["keys"]}

    def get(*a, **kw):
        started.set(); release.wait(5)
        return Slow()
    monkeypatch.setattr(auth.httpx, "get", get); monkeypatch.setattr(auth, "_FORCED", 0.0)
    out = []
    t = threading.Thread(target=lambda: out.append(client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token(kid="unknown")}).status_code)); t.start()
    assert started.wait(5)
    began = time.time()
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200
    assert client.get("/healthz").status_code == 200 and time.time() - began < 2
    release.set(); t.join()
    assert out == [401]


def test_a_failed_key_download_is_not_tried_again_at_once(client, monkeypatch):
    import httpx
    calls = []
    def down(*a, **k): calls.append(1); raise httpx.ConnectError("no route")
    monkeypatch.setattr(httpx, "get", down)
    auth._JWKS["fetched"] = time.time() - auth._JWKS_TTL - 5           # the keys we have are due for a refresh
    for _ in range(5):
        assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200   # the old keys still serve
    assert len(calls) == 1
    auth._JWKS["failed"] = time.time() - auth._JWKS_BACKOFF - 1        # a minute later it tries once more
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200 and len(calls) == 2
    monkeypatch.setattr(auth, "_JWKS", {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False})
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 503       # no keys at all: closed


def test_just_started_with_no_keys_yet(client, monkeypatch):
    """No signing keys at all (the app has just started): requests wait for the download under way instead of
    being refused, and one failed download does not shut the app for a minute."""
    import threading
    good = auth._JWKS["keys"]

    class Answer:
        def json(self):
            return {"keys": good}

    def slow(*a, **kw):
        time.sleep(0.5)
        return Answer()
    monkeypatch.setattr(auth, "_JWKS", {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False})
    monkeypatch.setattr(auth.httpx, "get", slow)
    out = []
    threads = [threading.Thread(target=lambda: out.append(client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code)) for _ in range(4)]
    for t in threads:
        t.start(); time.sleep(0.05)
    [t.join() for t in threads]
    assert out == [200] * 4
    # the first download fails (the network was not up yet); a few seconds later the next request tries again
    calls = []

    def down(*a, **kw):
        calls.append(1)
        raise auth.httpx.ConnectError("no route")
    monkeypatch.setattr(auth, "_JWKS", {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False})
    monkeypatch.setattr(auth.httpx, "get", down)
    for _ in range(3):
        assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 503
    assert len(calls) == 1                                              # not hammered meanwhile
    auth._JWKS["failed"] = time.time() - auth._JWKS_BACKOFF_EMPTY - 1
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **kw: Answer())
    assert client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token()}).status_code == 200


def test_auth_log_stays_small(client, monkeypatch):
    log = config.DATA_DIR / "logs" / "auth.log"
    if log.exists(): log.unlink()
    huge = jwt.encode({"email": "a" * 20000 + "@example.com", "aud": "other", "exp": int(time.time()) + 600}, KEY, algorithm="RS256", headers={"kid": "k1"})
    client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": huge, "User-Agent": "u" * 5000})
    assert 0 < log.stat().st_size < 1000
    monkeypatch.setattr(auth, "_LOG_MAX", 2000, raising=False)
    for _ in range(40):
        client.get("/api/users/me", headers={"Cf-Access-Jwt-Assertion": token(aud="other")})
    assert log.stat().st_size <= 2000 + 1000 and (log.parent / "auth.log.1").exists()


def test_only_the_two_renditions_are_served(client):
    h = {"Cf-Access-Jwt-Assertion": token()}
    d = config.IMAGES_DIR / "7"; d.mkdir(parents=True, exist_ok=True)
    for name in ("card.webp", "thumb.webp", "original.webp", "original.jpg"):
        (d / name).write_bytes(b"RIFFxxxxWEBP")
    assert client.get("/images/7/card.webp", headers=h).status_code == 200 and client.get("/images/7/thumb.webp", headers=h).status_code == 200
    assert client.get("/images/7/original.webp", headers=h).status_code == 404 and client.get("/images/7/original.jpg", headers=h).status_code == 404


def test_photos_must_be_ordinary_image_formats():
    import io
    from PIL import Image
    from app.services import images
    buf = io.BytesIO(); Image.new("RGB", (300, 300), "red").save(buf, "TIFF")
    with pytest.raises(Exception):
        images.store_bytes(991, buf.getvalue())
    for fmt in ("JPEG", "PNG", "WEBP"):
        buf = io.BytesIO(); Image.new("RGB", (300, 300), "red").save(buf, fmt)
        assert images.store_bytes(992, buf.getvalue()) == "992/card.webp"
