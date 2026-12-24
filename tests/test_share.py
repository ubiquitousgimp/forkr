"""Two-household sharing: the share-key gate, the export shape, exclusions, pull + dedup, profile creation.
One app plays both roles: its upstream client is pointed back at itself through the TestClient."""
import io
import json
import os
import pathlib
import tempfile

import pytest
from PIL import Image

tmp = tempfile.mkdtemp()
os.environ["FORKR_DATA"] = tmp
os.environ["FORKR_AUTH"] = "off"

from app import config, db  # noqa: E402
from app.services import images, recipes, share  # noqa: E402

KEY = "k" * 40


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    data = pathlib.Path(tempfile.mkdtemp())
    monkeypatch.setattr(config, "DATA_DIR", data); monkeypatch.setattr(config, "DB_PATH", data / "t.db")
    monkeypatch.setattr(config, "IMAGES_DIR", data / "images"); monkeypatch.setattr(config, "AUTH_MODE", "off")
    monkeypatch.setattr(config, "HOUSEHOLD", []); monkeypatch.setattr(config, "OPEN_PROFILES", 2)
    (data / "share.json").write_text(json.dumps({"keys": {KEY: "house-b"}, "exclude_tags": ["private"]}))
    (data / "upstream.json").write_text(json.dumps({"name": "Pat & Lee", "url": "http://forkr", "key": KEY}))
    with TestClient(app, base_url="http://forkr") as c:  # an allowed internal host, whichever auth mode app.main was built with
        conn = db.conn()
        a = recipes.insert_recipe(conn, {"title": "Ginger Chicken", "source_url": None, "servings": 4, "rating": 5, "ingredients": ["2 tbsp grated ginger", "1 lb chicken thighs"],
                                         "instructions": [{"heading": None, "text": "Cook it."}], "tags": [("weeknight", "user")]})
        recipes.add_extra(conn, a, "2 cups basmati rice", None)
        conn.execute("INSERT INTO recipe_notes (recipe_id, user_id, body) VALUES (?, NULL, 'secret family note')", (a,))
        buf = io.BytesIO(); Image.new("RGB", (640, 480), (200, 120, 40)).save(buf, "JPEG")
        recipes.set_image(conn, a, images.store_bytes(a, buf.getvalue()))
        b = recipes.insert_recipe(conn, {"title": "Hidden Stew", "ingredients": ["1 onion"], "instructions": [{"heading": None, "text": "Stew."}], "tags": [("private", "user")]})
        monkeypatch.setattr(share, "client", lambda: c)  # the "other household" is this same app
        c.headers["X-Forkr-Share-Key"] = KEY
        yield c, a, b


def test_share_requires_key(client):
    c, a, _ = client
    assert c.get("/api/share/recipes", headers={"X-Forkr-Share-Key": "wrong"}).status_code == 401
    del c.headers["X-Forkr-Share-Key"]
    assert c.get("/api/share/recipes").status_code == 401
    assert c.get(f"/api/share/recipes/{a}").status_code == 401
    assert c.get(f"/api/share/images/{a}/thumb").status_code == 401


def test_export_is_recipes_only_and_honours_exclusions(client):
    c, a, b = client
    lst = c.get("/api/share/recipes").json()
    assert [i["title"] for i in lst["items"]] == ["Ginger Chicken"] and lst["total"] == 1   # the "private" tag is excluded
    assert c.get(f"/api/share/recipes/{b}").status_code == 404 and c.get(f"/api/share/images/{b}/thumb").status_code == 404
    r = c.get(f"/api/share/recipes/{a}").json()
    assert "notes" not in r and "secret" not in json.dumps(r)
    assert r["extras"] == ["2 cups basmati rice"] and r["has_image"] and r["ingredients"][0]["raw_text"] == "2 tbsp grated ginger"
    assert c.get(f"/api/share/images/{a}/thumb").headers["content-type"] == "image/webp"
    assert c.get("/api/share/recipes", params={"q": "ginger"}).json()["total"] == 1


def test_profile_creation_then_pull_and_dedup(client):
    c, a, _ = client
    assert c.get("/api/users/me").json()["can_create"] is True
    me = c.post("/api/users", json={"name": "  Dana ", "emoji": "🌶️"}).json()
    assert me["name"] == "Dana" and me["is_household"] == 1
    assert c.post("/api/users", json={"name": "dana"}).status_code == 409
    c.post("/api/users", json={"name": "Sam"})
    assert c.post("/api/users", json={"name": "Third"}).status_code == 403          # FORKR_OPEN_PROFILES = 2 in this fixture
    h = {"X-Forkr-User": str(me["id"])}
    assert c.get("/api/upstream").json() == {"configured": True, "name": "Pat & Lee", "sharing_with": ["house-b"], "migration": False}
    items = c.get("/api/upstream/recipes", headers=h).json()["items"]
    assert items[0]["id"] == a and items[0]["local_id"] is None
    assert c.get(f"/api/upstream/thumb/{a}").status_code == 200
    res = c.post(f"/api/upstream/recipes/{a}/import", headers=h).json()
    assert res["created"] and res["warning"] is None
    new = c.get(f"/api/recipes/{res['recipe_id']}").json()
    assert new["id"] != a and new["title"] == "Ginger Chicken" and new["origin"] == f"upstream:{a}" and new["image"]
    assert [i["raw_text"] for i in new["ingredients"]] == ["2 tbsp grated ginger", "1 lb chicken thighs"] and new["ingredients"][0]["item"]
    assert [x["raw_text"] for x in new["extras"]] == ["2 cups basmati rice"] and new["notes"] == []
    again = c.post(f"/api/upstream/recipes/{a}/import", headers=h).json()
    assert again == {"recipe_id": res["recipe_id"], "created": False}
    assert c.get("/api/upstream/recipes", headers=h).json()["items"][0]["local_id"] == res["recipe_id"]
    assert c.post("/api/upstream/recipes/99999/import", headers=h).status_code == 503


def test_default_instance_cannot_create_profiles(client, monkeypatch):
    c, _, _ = client
    monkeypatch.setattr(config, "OPEN_PROFILES", 0)
    assert c.get("/api/users/me").json()["can_create"] is False
    assert c.post("/api/users", json={"name": "Intruder"}).status_code == 403


def test_quick_import_adds_once_and_reports_failures(client, monkeypatch):
    from app.routers import imports
    from app.services.scrape import ScrapeError
    c, _, _ = client
    me = c.post("/api/users", json={"name": "Dana"}).json()
    h = {"X-Forkr-User": str(me["id"])}
    def fake(url):
        if "broken" in url:
            raise ScrapeError("no recipe found on that page")
        return ({"title": "Miso Soup", "source_url": "https://cooking.nytimes.com/recipes/1234-miso-soup", "source_site": "cooking.nytimes.com",
                 "ingredients": ["2 tbsp miso"], "instructions": [{"heading": None, "text": "Stir."}], "tags": [("soup", "category")]}, [])
    monkeypatch.setattr(imports, "scrape_url", fake)
    r = c.post("/api/import/quick", json={"url": "https://cooking.nytimes.com/recipes/1234-miso-soup?smid=x", "tags": ["From NYT box"]}, headers=h).json()
    assert r["status"] == "added" and r["title"] == "Miso Soup"
    got = c.get(f"/api/recipes/{r['recipe_id']}").json()
    assert {t["name"] for t in got["tags"]} == {"soup", "from nyt box"} and got["ingredients"][0]["item"]
    again = c.post("/api/import/quick", json={"url": "https://cooking.nytimes.com/recipes/1234-renamed-slug"}, headers=h).json()
    assert again == {"status": "exists", "recipe_id": r["recipe_id"], "title": "Miso Soup", "warnings": []}
    bad = c.post("/api/import/quick", json={"url": "https://example.com/broken"}, headers=h).json()
    assert bad["status"] == "failed" and "no recipe" in bad["warnings"][0]
    assert c.post("/api/import/quick", json={"url": "https://x.example/y"}).status_code == 401   # needs a profile


def test_help_page_is_filled_in_for_this_instance(client, monkeypatch):
    c, _, _ = client
    monkeypatch.setattr(config, "PUBLIC_HOST", "ladle.example.test")
    t = c.get("/help/import-for-claude.md").text
    assert "{{" not in t and "https://ladle.example.test/#/add" in t and "Browse Pat & Lee's" in t and "/api/import/quick" in t
    (config.DATA_DIR / "upstream.json").unlink()
    t = c.get("/help/import-for-claude.md").text
    assert "{{" not in t and "linked household" not in t


# Words that must never appear in the source download: the hosting household's own names, domains and
# addresses. They are private, so they are not written here; list them in FORKR_TEST_PRIVATE_WORDS
# (comma-separated) when running the tests on a real installation.
FORBIDDEN = tuple(w.strip() for w in os.environ.get("FORKR_TEST_PRIVATE_WORDS", "").split(",") if w.strip())


def test_export_downloads(client, monkeypatch):
    import io, sqlite3, tarfile
    c, a, _ = client
    me = c.post("/api/users", json={"name": "Dana"}).json(); h = {"X-Forkr-User": str(me["id"])}
    assert c.get("/api/export/source", headers=h).status_code == 404 and c.get("/help/self-host-for-claude.md").status_code == 404   # off by default
    monkeypatch.setattr(config, "MIGRATION", True)
    assert c.get("/api/export/source").status_code == 401                                       # needs a profile
    assert c.get("/api/upstream").json()["migration"] is True
    src = tarfile.open(fileobj=io.BytesIO(c.get("/api/export/source", headers=h).content), mode="r:gz")
    names = set(src.getnames())
    assert {"forkr/app/main.py", "forkr/web/index.html", "forkr/requirements.txt", "forkr/compose.example.yaml", "forkr/deploy/entrypoint.sh",
            "forkr/README.md", "forkr/.gitignore", "forkr/app/migrations/001_init.sql", "forkr/web/help/self-host-for-claude.md"} <= names
    # Nothing that describes the hosting household's own setup, and none of their content, may ship.
    assert not [n for n in names if n.startswith(("forkr/docs", "forkr/data", "forkr/.git/")) or n in ("forkr/compose.yaml", "forkr/deploy.sh") or "import_" in n or "forkr_client" in n]
    leaks = []
    for m in src.getmembers():
        if m.isfile() and not m.name.startswith("forkr/web/vendor/") and not m.name.endswith((".png", ".ico", ".webp")):
            text = src.extractfile(m).read().decode("utf-8", "replace")
            leaks += [(m.name, w) for w in FORBIDDEN if w in text]
    assert leaks == []
    # ...and nothing shaped like a credential (audience tags, tokens, keys are 40+ hex or base64url characters).
    import re
    secretish = []
    for m in src.getmembers():
        if m.isfile() and not m.name.startswith("forkr/web/vendor/") and not m.name.endswith((".png", ".ico", ".webp")):
            text = src.extractfile(m).read().decode("utf-8", "replace")
            for x in re.findall(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])", text):
                mixed = any(ch.isdigit() for ch in x) and any(ch.isalpha() for ch in x) and "_" not in x and "-" not in x.strip("-")
                if re.fullmatch(r"[0-9a-f]{40,}", x) or (mixed and x != "k" * 40):
                    secretish.append((m.name, x[:12] + "…"))
    assert secretish == []
    readme = src.extractfile("forkr/README.md").read().decode()
    assert "{{" not in readme and "FORKR_ACCESS_AUD" in readme and "Pat & Lee" in readme
    r = c.get("/api/export/data", headers=h)
    assert r.status_code == 200 and "forkr-data-" in r.headers["content-disposition"]
    data = tarfile.open(fileobj=io.BytesIO(r.content), mode="r:")
    dn = set(data.getnames())
    assert "data/forkr.db" in dn and f"data/images/{a}/card.webp" in dn and not [n for n in dn if "share.json" in n or "upstream.json" in n or "venv" in n]
    snap = config.DATA_DIR / "restored.db"; snap.write_bytes(data.extractfile("data/forkr.db").read())
    db2 = sqlite3.connect(snap)
    assert db2.execute("SELECT count(*) FROM recipes").fetchone()[0] == 2 and db2.execute("SELECT name FROM users").fetchall() == [("Dana",)]
    assert list((config.DATA_DIR / "tmp").glob("export-*")) == []                              # temp file removed after sending
    assert "Download the app" in c.get("/help/self-host-for-claude.md").text


def test_photo_recipe_help_and_manual_create(client):
    c, _, _ = client
    t = c.get("/help/photo-recipe-for-claude.md").text
    assert "{{" not in t and "/api/import/confirm" in t and "Paste a recipe" in t and config.PUBLIC_HOST in t
    assert c.get("/help/nope.md").status_code == 404
    me = c.post("/api/users", json={"name": "Dana"}).json(); h = {"X-Forkr-User": str(me["id"])}
    # the exact call the instructions give an assistant
    recipe = {"title": "Braised Leeks", "servings": 4, "total_min": 50, "tags": ["side dish"], "ingredients": ["4 medium leeks, trimmed", "2 tablespoons olive oil"],
              "instructions": [{"heading": None, "text": "Heat the oven."}, {"heading": "Dressing", "text": "Whisk."}], "source_url": ""}
    r = c.post("/api/import/confirm", json={"recipe": recipe}, headers=h)
    assert r.status_code == 200
    saved = r.json()["recipe"]
    assert saved["title"] == "Braised Leeks" and saved["ingredients"][1]["item"] == "olive oil" and saved["instructions"][1]["heading"] == "Dressing"
    assert c.post(f"/api/recipes/{saved['id']}/notes", json={"body": "used half the oil"}, headers=h).status_code == 200


def test_any_number_of_profiles_first_two_match_rest_are_family(client, monkeypatch):
    from app.services import swipes
    c, a, _ = client
    monkeypatch.setattr(config, "OPEN_PROFILES", 10**6)
    people = []
    for name in ("Dana", "Sam", "Kit", "Jo"):
        me = c.get("/api/users/me").json()
        assert me["can_create"] and me["as_family"] == (len(people) >= 2)
        people.append(c.post("/api/users", json={"name": name}).json())
    assert [p["is_household"] for p in people] == [1, 1, 0, 0]
    h = lambda p: {"X-Forkr-User": str(p["id"])}
    dana, sam, kit, jo = people
    c.post("/api/swipes", json={"recipe_id": a, "direction": "like"}, headers=h(kit))
    c.post("/api/swipes", json={"recipe_id": a, "direction": "like"}, headers=h(jo))
    card = next(x for x in c.get("/api/deck?limit=50", headers=h(dana)).json()["items"] if x["id"] == a)
    assert card["fans"] == "Kit, Jo" and card["partner_liked"] is False                 # family likes show, and don't count as the partner's
    assert c.get(f"/api/recipes/{a}").json()["fans"] == ["Jo", "Kit"]
    assert c.post("/api/swipes", json={"recipe_id": a, "direction": "like"}, headers=h(dana)).json()["new_match"] is False
    assert c.post("/api/swipes", json={"recipe_id": a, "direction": "like"}, headers=h(sam)).json()["new_match"] is True   # the two matchers decide
    assert c.post("/api/swipes", json={"recipe_id": a, "direction": "pass"}, headers=h(kit)).status_code == 200
    assert swipes.is_match(db.conn(), a)            # a family pass doesn't undo it
    # Kit opts in: now three people must like it, and Kit passed.
    assert c.patch(f"/api/users/{kit['id']}", json={"is_household": True}, headers=h(kit)).json()["is_household"] == 1
    assert not swipes.is_match(db.conn(), a)
    assert c.patch(f"/api/users/{kit['id']}", json={"is_household": False}, headers=h(kit)).status_code == 200
    assert c.patch(f"/api/users/{sam['id']}", json={"is_household": False}, headers=h(sam)).status_code == 200
    assert c.patch(f"/api/users/{dana['id']}", json={"is_household": False}, headers=h(dana)).status_code == 400      # someone has to count
    assert c.patch(f"/api/users/{sam['id']}", json={"is_household": True}, headers=h(dana)).status_code == 403         # only your own switch


def test_installation_can_rename_itself_and_bring_its_own_icon(client, monkeypatch, tmp_path):
    c = client[0]
    stock = c.get("/icons/icon-192.png").content
    assert "<title>Forkr</title>" in c.get("/").text and c.get("/manifest.webmanifest").json()["name"] == "Forkr"
    assert "{{" not in c.get("/help/import-for-claude.md").text

    monkeypatch.setattr(config, "APP_NAME", "Ladle"); monkeypatch.setattr(config, "BRAND_DIR", tmp_path); monkeypatch.setattr(config, "MIGRATION", True)
    buf = io.BytesIO(); Image.new("RGB", (192, 192), (10, 90, 220)).save(buf, "PNG")
    (tmp_path / "icon-192.png").write_bytes(buf.getvalue())
    page = c.get("/").text
    assert "<title>Ladle</title>" in page and "Forkr" not in page and "__APP__" not in page
    m = c.get("/manifest.webmanifest").json()
    assert m["name"] == m["short_name"] == "Ladle"
    assert "Welcome to Ladle" in c.get("/js/app.js").text
    assert c.get("/icons/icon-192.png").content == buf.getvalue() != stock      # its own icon…
    assert c.get("/icons/icon-512.png").status_code == 200                       # …and the stock one where it brought none
    assert c.get("/icons/../forkr.db").status_code in (400, 404)
    text = c.get("/help/import-for-claude.md").text
    assert "into Ladle" in text and "{{" not in text
    host = c.get("/help/self-host-for-claude.md").text
    assert "Running Ladle on your own server" in host and "FORKR_APP_NAME" in host and "the project is called **Forkr**" in host and "{{" not in host
    # the icon moves with the household's data
    me = c.post("/api/users", json={"name": "Dana"}).json()
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(c.get("/api/export/data", headers={"X-Forkr-User": str(me["id"])}).content)) as tar:
        assert "data/brand/icon-192.png" in tar.getnames()
