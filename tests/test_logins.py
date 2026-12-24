"""The app's own sign-in (FORKR_AUTH=password): closed until a login exists, sessions, wrong guesses."""
import time

import pytest

from app import config, db, logins

PW = "correct horse battery"
SITE = "https://forkr.example.test"


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(config, "DATA_DIR", tmp_path); monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path / "images"); monkeypatch.setattr(config, "AUTH_MODE", "password")
    logins.forget_failures()
    with TestClient(app, base_url=SITE, follow_redirects=False) as c:
        yield c


def sign_in(c, name="alex", password=PW, **headers):
    return c.post("/api/login", data={"name": name, "password": password}, headers=headers)


def test_nobody_gets_in_before_a_login_exists(client):
    assert logins.count(db.conn()) == 0
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login" and not r.content     # the one page: to the sign-in page
    for path in ("/index.html", "/sw.js", "/manifest.webmanifest", "/js/app.js", "/styles.css", "/icons/icon-192.png",
                 "/images/1/card.webp", "/help/import-for-claude.md"):
        r = client.get(path)
        assert r.status_code == 401 and "location" not in r.headers and "<" not in r.text, path
    for path in ("/api/users", "/api/users/me", "/api/recipes", "/api/export/data"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/users", json={"name": "Mallory"}).status_code == 401
    assert client.get("/api/users/me", headers={"X-Forkr-User": "1"}).status_code == 401      # the dev header means nothing
    page = client.get("/login")
    assert page.status_code == 200 and "Nobody can sign in yet" in page.text and page.headers["cache-control"] == "no-store"
    assert "<script" not in page.text and "script-src 'self'" in page.headers["content-security-policy"]
    assert sign_in(client).status_code == 401 and logins.COOKIE not in client.cookies         # no default account
    assert client.get("/healthz").status_code == 200


def test_sign_in_and_out(client):
    assert logins.set_password(db.conn(), "Alex", PW) == "added"
    assert "Nobody can sign in yet" not in client.get("/login").text
    bad = sign_in(client, password="wrong wrong wrong")
    assert bad.status_code == 401 and "Wrong name or password" in bad.text and "set-cookie" not in bad.headers
    nobody = sign_in(client, name="nobody", password="wrong wrong wrong")
    assert nobody.status_code == 401 and nobody.text == bad.text.replace('value="alex"', 'value="nobody"')   # same answer either way
    ok = sign_in(client, name=" ALEX ")
    assert ok.status_code == 303 and ok.headers["location"] == "/"
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie and "path=/" in cookie
    me = client.get("/api/users/me").json()
    assert me["access_email"] == "alex@local" and me["auth"] == "password" and me["user"] is None
    assert client.post("/api/users/claim", json={"user_id": 1}).status_code == 200
    assert client.get("/api/users/me").json()["user"]["id"] == 1
    assert client.get("/").status_code == 200 and client.get("/login").status_code == 303     # already in
    out = client.post("/api/logout")
    assert out.status_code == 303 and out.headers["location"] == "/login"
    assert client.get("/api/users/me").status_code == 401 and client.get("/").status_code == 303


def test_plain_http_gets_a_cookie_it_can_use(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(config, "DATA_DIR", tmp_path); monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path / "images"); monkeypatch.setattr(config, "AUTH_MODE", "password")
    logins.forget_failures()
    with TestClient(app, base_url="http://localhost", follow_redirects=False) as c:
        logins.set_password(db.conn(), "alex", PW)
        ok = sign_in(c, origin="http://localhost")          # what a browser sends from the sign-in page itself
        assert ok.status_code == 303 and "secure" not in ok.headers["set-cookie"].lower()
        assert c.get("/api/users/me").json()["access_email"] == "alex@local"


def test_another_site_cannot_sign_someone_in_or_out(client):
    logins.set_password(db.conn(), "alex", PW)
    for bad in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Origin": "http://forkr.example.test"}):
        assert sign_in(client, **bad).status_code == 403, bad
        assert client.post("/api/logout", headers=bad).status_code == 403, bad
    assert sign_in(client, origin=SITE, **{"Sec-Fetch-Site": "same-origin"}).status_code == 303


def test_a_browser_form_can_sign_in_and_out(client):
    """What a real browser sends when a person presses Sign in. Told to send no referrer (the app's old header,
    or a privacy setting) it posts the form with "Origin: null"; a script-only test never showed that."""
    logins.set_password(db.conn(), "alex", PW)
    form = {"Origin": "null", "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"}
    assert sign_in(client, password="wrong-password-1", **form).status_code == 401
    assert sign_in(client, **form).status_code == 303
    assert client.get("/api/users/me").status_code == 200
    assert client.post("/api/logout", headers=form).status_code == 303
    # a sandboxed frame or a saved file on another site also says "null", and is still refused
    for bad in ("cross-site", "same-site"):
        assert sign_in(client, **{"Origin": "null", "Sec-Fetch-Site": bad}).status_code == 403, bad
    # and the page asks the browser to say where its own forms come from, while telling other sites nothing
    assert client.get("/login").headers["referrer-policy"] == "same-origin"


def test_a_cookie_cannot_be_made_up_or_kept_forever(client, monkeypatch):
    conn = db.conn()
    logins.set_password(conn, "alex", PW); logins.set_password(conn, "sam", PW)
    token = logins.new_session("alex", logins.epoch_of(conn, "alex"))
    body, sig = token.rsplit(".", 1)
    assert logins.session_name(conn, token) == "alex"
    forged = [body.replace(".alex.", ".sam.") + "." + sig, body + "." + sig[:-1] + ("A" if sig[-1] != "A" else "B"), body, "", "x" * 400,
              f"v1.alex.1.{int(time.time())}.", f"v2.alex.1.{int(time.time())}.{sig}", None]
    for t in forged:
        assert logins.session_name(conn, t) is None, t
        if t:
            client.cookies.set(logins.COOKIE, t)
            assert client.get("/api/users/me").status_code == 401
    client.cookies.set(logins.COOKIE, token)
    assert client.get("/api/users/me").status_code == 200
    # another install's key signs nothing here
    (config.DATA_DIR / "session.key").write_bytes(b"k" * 32)       # noticed without a restart
    assert logins.session_name(conn, token) is None
    token = logins.new_session("alex", logins.epoch_of(conn, "alex"))
    assert logins.session_name(conn, token) == "alex"
    monkeypatch.setattr(config, "SESSION_DAYS", 30)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 31 * 86400)
    assert logins.session_name(conn, token) is None                                           # too old
    monkeypatch.setattr(time, "time", lambda: real() - 3600)
    assert logins.session_name(conn, token) is None                                           # dated in the future


def test_changing_a_password_or_removing_a_login_ends_its_sessions(client):
    conn = db.conn()
    logins.set_password(conn, "alex", PW)
    assert sign_in(client).status_code == 303 and client.post("/api/users/claim", json={"user_id": 1}).status_code == 200
    assert logins.set_password(conn, "alex", "a different password") == "changed"
    assert client.get("/api/users/me").status_code == 401
    assert sign_in(client).status_code == 401 and sign_in(client, password="a different password").status_code == 303
    assert logins.sign_out_everywhere(conn, "alex") and client.get("/api/users/me").status_code == 401
    sign_in(client, password="a different password")
    assert logins.remove(conn, "alex") and client.get("/api/users/me").status_code == 401
    assert conn.execute("SELECT count(*) FROM users WHERE id = 1").fetchone()[0] == 1          # the profile stays
    assert conn.execute("SELECT count(*) FROM user_emails WHERE email = 'alex@local'").fetchone()[0] == 0
    assert sign_in(client, password="a different password").status_code == 401


def test_wrong_guesses_pause_the_name(client):
    logins.set_password(db.conn(), "alex", PW); logins.set_password(db.conn(), "sam", PW)
    for _ in range(logins.PER_NAME):
        assert sign_in(client, password="guess guess guess").status_code == 401
    held = sign_in(client)                                                                    # even the right password waits
    assert held.status_code == 429 and int(held.headers["retry-after"]) > 60 and "Too many wrong tries" in held.text
    assert sign_in(client, name="sam").status_code == 303                                     # other people are not locked out
    logins._failures["alex"][:] = [t - logins.WINDOW - 1 for t in logins._failures["alex"]]
    assert sign_in(client).status_code == 303
    # a name that does not exist is paused the same way, so the pause gives nothing away
    for _ in range(logins.PER_NAME):
        assert sign_in(client, name="nobody", password="guess guess guess").status_code == 401
    assert sign_in(client, name="nobody", password="guess guess guess").status_code == 429
    # and a sweep over thousands of made-up names never loosens the count kept for a real one
    client.cookies.delete(logins.DEVICE)                                                      # a browser that has never signed in
    logins._failures["alex"] = [time.time()] * logins.PER_NAME
    logins._ghosts.update({f"ghost{i}": [time.time() - logins.WINDOW - 5] for i in range(2500)})   # tries too old to count
    logins._ghosts["fresh-ghost"] = [time.time()] * logins.PER_NAME
    sign_in(client, name="another-ghost", password="guess guess guess")
    assert len(logins._ghosts) < 10 and sign_in(client).status_code == 429
    # a made-up name stays paused through such a sweep exactly as a real one does: the two cannot be told apart
    assert sign_in(client, name="fresh-ghost", password="guess guess guess").status_code == 429


def test_a_burst_of_guesses_counts_like_guesses_one_by_one(client):
    """Tries are reserved before the slow hash, so 300 requests sent together get no more guesses than 5."""
    import threading
    conn = db.conn()
    logins.set_password(conn, "alex", PW)
    real, running, peak, gate, lock = logins.check_password, [0], [0], threading.Event(), threading.Lock()

    def slow(password, stored):
        with lock:
            running[0] += 1; peak[0] = max(peak[0], running[0])
        gate.wait(5)
        try:
            return real(password, stored)
        finally:
            with lock:
                running[0] -= 1
    logins.check_password = slow
    try:
        states, threads = [], []
        for i in range(60):
            state, _ = logins.begin("alex")
            states.append(state)
            if state == "ok":
                t = threading.Thread(target=lambda n=i: logins.sign_in(db.connect(), "alex", f"guess number {n}", "alex")); t.start(); threads.append(t)
        assert states.count("ok") == logins.HASHES_AT_ONCE - logins.KEPT_FOR_KNOWN and "busy" in states   # the rest never reached a hash
        # the last slot is kept for a browser that has signed in here before: strangers cannot crowd it out
        known = logins.bucket("alex", logins.new_device("alex"))
        assert logins.known(known) and logins.begin(known)[0] == "ok" and logins.begin(known)[0] == "busy"
        logins.cancel(known)
        gate.set(); [t.join() for t in threads]
        assert peak[0] <= logins.HASHES_AT_ONCE
        for _ in range(20):                                                                   # keep going, one after another
            state, _ = logins.begin("alex")
            if state == "ok":
                logins.sign_in(conn, "alex", "another wrong one", "alex")
        assert len(logins._failures["alex"]) == logins.PER_NAME                               # 5 guesses in all, never more
        assert logins.begin("alex")[0] == "wait"
        assert sign_in(client).status_code == 429                                             # the right password too, for now
    finally:
        logins.check_password = real
    assert logins._hashing == 0 and not logins._pending


def test_the_households_own_browsers_are_not_locked_out_by_strangers(client):
    logins.set_password(db.conn(), "alex", PW)
    first = sign_in(client)
    cookies = first.headers.get_list("set-cookie")
    device = next(c for c in cookies if c.startswith(logins.DEVICE + "="))
    assert "httponly" in device.lower() and "samesite=lax" in device.lower() and "max-age=31536000" in device.lower()
    client.post("/api/logout")
    assert client.cookies.get(logins.DEVICE)                                                  # signing out keeps it
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url=SITE, follow_redirects=False) as stranger:
        for _ in range(logins.PER_NAME):
            assert sign_in(stranger, password="guess guess guess").status_code == 401
        assert sign_in(stranger).status_code == 429
        # a made-up device cookie, or one for somebody else, buys the stranger nothing
        for fake in ("d1.alex.0011223344556677.AAAA", logins.new_device("sam"), "d1.alex", "x" * 300):
            stranger.cookies.set(logins.DEVICE, fake)
            assert sign_in(stranger).status_code == 429, fake
    again = sign_in(client)                                                                   # the known browser still gets in
    assert again.status_code == 303 and not [c for c in again.headers.get_list("set-cookie") if c.startswith(logins.DEVICE + "=")]
    client.post("/api/logout")
    for _ in range(logins.PER_NAME):                                                          # but it has its own limit of five
        assert sign_in(client, password="guess guess guess").status_code == 401
    assert sign_in(client).status_code == 429


def test_a_huge_sign_in_request_is_refused_unread(client):
    assert client.post("/api/login", content=b"name=alex&password=" + b"x" * 5000, headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 413

    def endless():
        while True:
            yield b"x" * 65536
    r = client.post("/api/login", content=endless(), headers={"Content-Type": "application/x-www-form-urlencoded"})   # no length given
    assert r.status_code == 413
    lying = client.build_request("POST", "/api/login", content=b"name=alex&password=" + b"x" * 5000)
    lying.headers["content-length"] = "20"
    assert client.send(lying).status_code in (400, 413, 401)                                  # never read past the limit as a body


def test_a_login_made_again_does_not_revive_old_cookies(client):
    conn = db.conn()
    logins.set_password(conn, "alex", PW)
    old = logins.new_session("alex", logins.epoch_of(conn, "alex"))
    assert logins.remove(conn, "alex") and logins.set_password(conn, "alex", "a brand new password") == "added"
    assert logins.session_name(conn, old) is None
    client.cookies.set(logins.COOKIE, old)
    assert client.get("/api/users/me").status_code == 401
    epochs = {logins.set_password(conn, f"p{i}", PW) and conn.execute("SELECT session_epoch FROM logins WHERE name = ?", (f"p{i}",)).fetchone()[0] for i in range(5)}
    assert len(epochs) == 5 and min(epochs) > 1000                                            # random, not a counter


def test_a_host_header_cannot_talk_its_way_past_the_gate(client):
    """The gate goes by the path the router uses, not by an address rebuilt from the Host header."""
    for host in ("forkr.example.test:80/healthz?", "forkr.example.test/healthz", "forkr.example.test/login?", "localhost:80/healthz?", "localhost/api/login#"):
        for path in ("/api/recipes", "/api/users", "/", "/images/1/card.webp"):
            r = client.get(path, headers={"Host": host})
            assert r.status_code in (400, 401, 303), (host, path, r.status_code)
            assert "recipes" not in r.text and "<div id=\"app\"" not in r.text


def test_signed_in_files_are_not_marked_for_shared_caches(client):
    logins.set_password(db.conn(), "alex", PW); sign_in(client)
    page = client.get("/").text
    import re
    asset = re.search(r'src="(/js/[^"]+)"', page).group(1)
    for path in (asset, "/styles.css", "/sw.js"):
        cc = client.get(path).headers.get("cache-control", "")
        assert "public" not in cc, (path, cc)
    assert client.get("/healthz").json().keys() <= {"ok", "recipes", "upstream"}


def test_password_rules():
    for bad in ("", "short", "x" * 9, "x" * 257):
        with pytest.raises(ValueError):
            logins.hash_password(bad)
    stored = logins.hash_password(PW)
    assert stored.startswith("scrypt$") and PW not in stored and logins.hash_password(PW) != stored       # salted
    assert logins.check_password(PW, stored) and not logins.check_password(PW + "x", stored)
    for junk in ("", "plain", "scrypt$1$2", "md5$1$1$1$aa$bb", "scrypt$x$8$1$aa$bb"):
        assert not logins.check_password(PW, junk)
    for name in ("", "a" * 33, "-alex", "al ex", "alex@home", "../x", "álex"):
        assert logins.clean_name(name) is None, name
    assert logins.clean_name(" Alex.B-1_ ") == "alex.b-1_"


def test_the_data_download_carries_no_sign_in_secrets(client):
    import sqlite3, tarfile
    from app.services import export
    conn = db.conn()
    logins.set_password(conn, "alex", PW)
    sign_in(client); client.post("/api/users/claim", json={"user_id": 1})
    out = export.data_archive()
    try:
        with tarfile.open(out) as tar:
            names = tar.getnames()
            assert "data/forkr.db" in names and not [n for n in names if "session" in n or "key" in n]
            tar.extract("data/forkr.db", config.DATA_DIR / "unpacked", filter="data")
        copy = sqlite3.connect(config.DATA_DIR / "unpacked" / "data" / "forkr.db")
        assert copy.execute("SELECT count(*) FROM logins").fetchone()[0] == 0
        assert copy.execute("SELECT count(*) FROM user_emails").fetchone()[0] == 0
        assert copy.execute("SELECT count(*) FROM users").fetchone()[0] == 2                    # profiles do travel
        assert b"scrypt$" not in (config.DATA_DIR / "unpacked" / "data" / "forkr.db").read_bytes()
    finally:
        out.unlink()
    assert conn.execute("SELECT count(*) FROM logins").fetchone()[0] == 1                       # the live one is untouched
    assert oct((config.DATA_DIR / "session.key").stat().st_mode & 0o777) == "0o600"


def test_a_password_change_beats_a_sign_in_already_under_way(client):
    """The cookie is built from the row whose hash was checked. Someone who knows the old password and has
    a sign-in in flight while it is being changed gets a cookie that is already dead."""
    conn = db.conn()
    logins.set_password(conn, "alex", PW)
    assert logins.begin("alex")[0] == "ok"
    name, epoch = logins.sign_in(conn, "alex", PW, "alex")            # the old password was right at this moment...
    logins.set_password(conn, "alex", "a different password")         # ...and is changed before the cookie is made
    assert logins.session_name(conn, logins.new_session(name, epoch)) is None
    assert logins.begin("alex")[0] == "ok"
    name, epoch = logins.sign_in(conn, "alex", "a different password", "alex")
    logins.sign_out_everywhere(conn, "alex")
    assert logins.session_name(conn, logins.new_session(name, epoch)) is None
    assert logins.begin("alex")[0] == "ok"
    name, epoch = logins.sign_in(conn, "alex", "a different password", "alex")
    logins.remove(conn, "alex")
    assert logins.session_name(conn, logins.new_session(name, epoch)) is None


def test_deleting_the_key_file_signs_everyone_out_at_once(client):
    logins.set_password(db.conn(), "alex", PW)
    assert sign_in(client).status_code == 303 and client.get("/api/users/me").status_code == 200
    key = config.DATA_DIR / "session.key"
    old = key.read_bytes()
    key.unlink()                                                      # no restart, nothing reset by hand
    assert client.get("/api/users/me").status_code == 401
    assert key.exists() and key.read_bytes() != old and (key.stat().st_mode & 0o777) == 0o600
    assert not [p for p in config.DATA_DIR.iterdir() if p.name.startswith(".session.key")]
    assert sign_in(client).status_code == 303 and client.get("/api/users/me").status_code == 200


def test_the_key_is_made_on_a_disk_without_hard_links(client, monkeypatch):
    """FAT, exFAT and some network shares refuse os.link(). The key must still be made there."""
    import errno
    logins.set_password(db.conn(), "alex", PW)
    key = config.DATA_DIR / "session.key"
    if key.exists(): key.unlink()

    def no_links(a, b):
        raise OSError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(logins.os, "link", no_links)
    assert sign_in(client).status_code == 303 and client.get("/api/users/me").status_code == 200
    assert len(key.read_bytes()) == 32 and (key.stat().st_mode & 0o777) == 0o600
    assert not [p for p in config.DATA_DIR.iterdir() if p.name.startswith(".session.key")]


def test_a_database_error_does_not_use_up_the_sign_in_slots(client, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    logins.set_password(db.conn(), "alex", PW)
    real = db.conn
    state = {"broken": False}
    monkeypatch.setattr(db, "conn", lambda: (_ for _ in ()).throw(RuntimeError("disk")) if state["broken"] else real())
    with TestClient(app, base_url=SITE, follow_redirects=False, raise_server_exceptions=False) as c:
        state["broken"] = True
        for _ in range(logins.HASHES_AT_ONCE + 2):
            assert c.post("/api/login", data={"name": "alex", "password": PW}).status_code == 500
        state["broken"] = False
        assert logins._hashing == 0 and not logins._pending
        assert c.post("/api/login", data={"name": "alex", "password": PW}).status_code == 303


def test_a_full_house_waits_a_moment_instead_of_turning_people_away(client):
    """Every hashing slot taken: a sign-in waits up to two seconds for one, and gets in when one frees up."""
    import threading
    logins.set_password(db.conn(), "alex", PW)
    taken = [f"stranger{i}" for i in range(logins.HASHES_AT_ONCE - logins.KEPT_FOR_KNOWN)]
    assert all(logins.begin(k)[0] == "ok" for k in taken)
    threading.Timer(0.6, lambda: [logins.cancel(k) for k in taken]).start()
    began = time.time()
    assert sign_in(client).status_code == 303 and 0.4 < time.time() - began < 3
    assert all(logins.begin(k)[0] == "ok" for k in taken)             # and when nothing frees up, it says so
    busy = sign_in(client, name="sam")
    assert busy.status_code == 503 and "Busy right now" in busy.text and busy.headers["retry-after"] == "2"
    [logins.cancel(k) for k in taken]


def test_odd_cookies_and_proxies(client):
    logins.set_password(db.conn(), "alex", PW)
    # a device cookie with text no signature can contain is ignored, not an error
    for junk in ("d1.alex.00.\u00e9", "d1.alex.00.\u00c3\u00a9", "d1.alex.00.", "d1..", "d1.alex", "x" * 500, ""):
        assert logins.bucket("alex", junk) == "alex", junk
    assert logins.known(logins.bucket("alex", logins.new_device("alex"))) and not logins.known(logins.bucket("sam", logins.new_device("alex")))
    # an https site whose proxy forgot X-Forwarded-Proto: the browser's own Origin still marks the cookie Secure
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url="http://forkr.example.test", follow_redirects=False) as c:
        r = c.post("/api/login", data={"name": "alex", "password": PW}, headers={"Origin": SITE, "Sec-Fetch-Site": "same-origin"})
        assert r.status_code == 303 and all("secure" in h.lower() for h in r.headers.get_list("set-cookie"))
    out = client.post("/api/logout")
    assert out.status_code == 303 and out.headers["location"] == "/login" and "clear-site-data" not in out.headers


def test_only_the_page_is_sent_to_the_sign_in_page(client):
    """A script, image or fetch() that is refused gets 401 with nothing to mistake for its content, whatever
    the browser says it is fetching. (A service worker would otherwise save the sign-in page under that name.)"""
    for dest in ("image", "script", "style", "empty", "document", None):
        h = {"Sec-Fetch-Dest": dest} if dest else {}
        for path in ("/images/1/card.webp", "/js/app.js", "/sw.js", "/favicon.ico", "/styles.css", "/index.html", "/help/import-for-claude.md"):
            r = client.get(path, headers=h)
            assert r.status_code == 401 and "location" not in r.headers and "<form" not in r.text and r.headers["cache-control"] == "no-store", (path, dest)
        assert client.get("/", headers=h).status_code == 303, dest       # a service worker's re-sent page load says "empty"
        assert client.get("/?x=1", headers=h).headers["location"] == "/login"


def test_the_offline_worker_never_keeps_the_sign_in_page_as_something_else():
    """web/sw.js, read as text: every place that saves a response first asks keepable(), which refuses a
    redirected one, and install does not use addAll() (it follows redirects). The real thing is checked in
    a browser; this catches the rule being dropped in an edit."""
    import pathlib
    sw = (pathlib.Path(__file__).resolve().parent.parent / "web" / "sw.js").read_text()
    code = "\n".join(line for line in sw.splitlines() if not line.strip().startswith("//"))
    assert "const keepable = (r) => r.ok && r.type === 'basic' && !r.redirected;" in code and "addAll" not in code
    assert code.count(".put(") == 4 and code.count("if (keepable(r)) {") == 3 and code.count("if (!keepable(r)) throw") == 1
    assert code.count("if (signedOut(r)) return forgetPrivate()") == 3


def test_sign_in_switched_off_only_answers_on_this_machine(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(config, "DATA_DIR", tmp_path); monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path / "images"); monkeypatch.setattr(config, "AUTH_MODE", "off")
    with TestClient(app, base_url="http://forkr.example.test") as c:
        r = c.get("/api/users")
        assert r.status_code == 403 and "localhost" in r.json()["detail"]
        assert c.get("/").status_code == 403 and c.get("/healthz").status_code == 200
    for base in ("http://localhost:8000", "http://127.0.0.1:8000", "http://localhost"):
        with TestClient(app, base_url=base) as c:
            assert c.get("/api/users").status_code == 200, base
    with TestClient(app, base_url="http://localhost:8000") as c:
        # a Host that is not plainly localhost, and anything a proxy has touched, is turned away
        for host in ("forkr.example.test:99999", "forkr.example.test/", "a b", "localhost.evil.example", "localhost:8000/x", "127.0.0.1.evil.example", "evil.example:8000#localhost", ""):
            assert c.get("/api/users", headers={"Host": host}).status_code in (400, 403), host
        for header in ("X-Forwarded-For", "X-Forwarded-Proto", "X-Forwarded-Host", "X-Real-IP", "Forwarded", "Via", "CF-Connecting-IP"):
            assert c.get("/api/users", headers={header: "203.0.113.9"}).status_code == 403, header
        assert c.get("/api/users").status_code == 200


def test_the_default_is_the_sign_in_page_never_open():
    import os, subprocess, sys
    env = {k: v for k, v in os.environ.items() if not k.startswith("FORKR_")}
    code = "from app import config; print(config.AUTH_MODE)"
    assert subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.strip() == "password"
    bad = subprocess.run([sys.executable, "-c", code], env={**env, "FORKR_AUTH": "none"}, capture_output=True, text=True)
    assert bad.returncode != 0 and "FORKR_AUTH must be" in bad.stderr
    # switching sign-in off takes a second, deliberate setting, however the app is started
    off = subprocess.run([sys.executable, "-c", code], env={**env, "FORKR_AUTH": "off"}, capture_output=True, text=True)
    assert off.returncode != 0 and "FORKR_NO_SIGNIN_OK=yes" in off.stderr
    sure = subprocess.run([sys.executable, "-c", code], env={**env, "FORKR_AUTH": "off", "FORKR_NO_SIGNIN_OK": "yes"}, capture_output=True, text=True)
    assert sure.returncode == 0 and sure.stdout.strip() == "off"
