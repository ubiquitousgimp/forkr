import os, pathlib, tempfile
from datetime import date

tmp = tempfile.mkdtemp(); os.environ["FORKR_DATA"] = tmp
from app import config, db  # noqa: E402
config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"; config.IMAGES_DIR = config.DATA_DIR / "images"
from app.services import grocery, plan, recipes  # noqa: E402


def test_extras_reach_the_grocery_list():
    c = db.connect(); db.migrate(c); db.seed_users(c)
    rid = recipes.insert_recipe(c, {"title": "Curry", "servings": 4, "ingredients": ["1 lb chicken thighs"], "instructions": [{"heading": None, "text": "cook"}], "tags": []}, parse_ingredients=False)
    e = recipes.add_extra(c, rid, "2 cups basmati rice", user_id=1)
    assert e["item"] == "basmati rice" and e["qty"] == 2 and e["unit"] == "cup"
    assert recipes.get_recipe(c, rid)["extras"][0]["raw_text"] == "2 cups basmati rice"
    monday = date(2026, 9, 7)
    plan.add_entry(c, monday, 0, "dinner", rid, None, 8, 1)  # double servings
    items = {i["item"]: i for i in grocery.generate(c, monday)["items"]}
    assert "basmati rice" in items and items["basmati rice"]["display"] == "4 cups"
    assert items["basmati rice"]["sources"][0]["title"] == "Curry (also buy)"
    recipes.delete_extra(c, rid, e["id"])
    assert recipes.get_recipe(c, rid)["extras"] == []


def test_held_entries_stay_off_the_list():
    c = db.connect(); db.migrate(c); db.seed_users(c)
    a = recipes.insert_recipe(c, {"title": "Fish", "servings": 2, "ingredients": ["1 lb cod"], "instructions": [{"heading": None, "text": "x"}], "tags": []})
    b = recipes.insert_recipe(c, {"title": "Pasta", "servings": 2, "ingredients": ["1 lb spaghetti"], "instructions": [{"heading": None, "text": "x"}], "tags": []})
    monday = date(2026, 9, 21)
    fish = plan.add_entry(c, monday, 5, "dinner", a, None, 2, 1)
    plan.add_entry(c, monday, 0, "dinner", b, None, 2, 1)
    plan.update_entry(c, fish["id"], {"held": 1})
    lst = grocery.generate(c, monday)
    assert [i["item"] for i in lst["items"]] == ["spaghetti"]
    assert [h["title"] for h in lst["held"]] == ["Fish"]
    plan.update_entry(c, fish["id"], {"held": 0})
    lst = grocery.generate(c, monday)
    assert sorted(i["item"] for i in lst["items"]) == ["cod", "spaghetti"] and lst["held"] == []
