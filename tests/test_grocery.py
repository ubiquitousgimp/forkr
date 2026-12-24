from datetime import date

from app.services.grocery import merge_lines, normalize_item, section_for, singularize
from app.services.weeks import week_start


def test_merge_same_unit():
    assert merge_lines([{"qty": 1, "unit": "cup"}, {"qty": 0.5, "unit": "cup"}]) == (1.5, "cup", "1 1/2 cups")


def test_merge_volume_family():
    q, u, d = merge_lines([{"qty": 2, "unit": "tbsp"}, {"qty": 3, "unit": "tsp"}])
    assert u == "tbsp" and abs(q - 3) < 0.01 and d == "3 tbsp"
    q, u, d = merge_lines([{"qty": 12, "unit": "tbsp"}, {"qty": 4, "unit": "tbsp"}])
    assert d == "16 tbsp"  # same unit is kept as-is


def test_merge_weight_family():
    q, u, d = merge_lines([{"qty": 8, "unit": "oz"}, {"qty": 1, "unit": "lb"}])
    assert u == "lb" and abs(q - 1.5) < 0.01 and d == "1 1/2 lb"


def test_incompatible_listed_separately():
    q, u, d = merge_lines([{"qty": 2, "unit": "can"}, {"qty": 28, "unit": "oz"}])
    assert q is None and d == "2 cans + 28 oz"
    q, u, d = merge_lines([{"qty": None, "unit": None, "text": "a handful of parsley"}, {"qty": 1, "unit": "bunch"}])
    assert d == "a handful of parsley + 1 bunch"


def test_normalize_and_singularize():
    assert normalize_item("fresh flat-leaf parsley leaves, chopped") == "flat leaf parsley leaves"
    assert normalize_item("large eggs") == "egg"
    assert normalize_item("boneless, skinless chicken thighs") == "chicken thigh"
    assert normalize_item("jalapeño, minced") == "jalapeño"
    assert normalize_item("crème fraîche") == "crème fraîche"
    assert singularize("tomatoes") == "tomato" and singularize("cherries") == "cherry" and singularize("hummus") == "hummus"


def test_sections():
    assert section_for("yellow onion", {}) == "produce"
    assert section_for("whole peeled tomatoes", {}) == "pantry"
    assert section_for("ground cumin", {}) == "spices"
    assert section_for("ground beef", {}) == "meat & seafood"
    assert section_for("unsalted butter", {}) == "dairy & eggs"
    assert section_for("mystery thing", {"mystery thing": "frozen"}) == "frozen"


def test_week_start_monday():
    assert week_start(date(2026, 9, 7)) == date(2026, 9, 7)   # a Monday
    assert week_start(date(2026, 9, 13)) == date(2026, 9, 7)  # the Sunday after


def test_section_order_setting():
    import os, pathlib, tempfile
    from app import config, db
    from app.services import grocery
    tmp = tempfile.mkdtemp(); config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"
    c = db.connect(); db.migrate(c)
    assert grocery.section_order(c) == grocery.SECTIONS
    out = grocery.set_section_order(c, ["bakery", "bogus", "produce"])
    assert out[:2] == ["bakery", "produce"] and len(out) == len(grocery.SECTIONS)


def test_regenerate_unchecks_when_amount_changes():
    import os, pathlib, tempfile
    from datetime import date
    from app import config, db
    from app.services import grocery, plan, recipes
    tmp = tempfile.mkdtemp(); config.DATA_DIR = pathlib.Path(tmp); config.DB_PATH = config.DATA_DIR / "t.db"; config.IMAGES_DIR = config.DATA_DIR / "images"
    c = db.connect(); db.migrate(c); db.seed_users(c)
    a = recipes.insert_recipe(c, {"title": "A", "servings": 2, "ingredients": ["1 tbsp honey"], "instructions": [{"heading": None, "text": "x"}], "tags": []})
    b = recipes.insert_recipe(c, {"title": "B", "servings": 2, "ingredients": ["2 tsp honey", "1 lemon"], "instructions": [{"heading": None, "text": "x"}], "tags": []})
    monday = date(2026, 9, 7)
    plan.add_entry(c, monday, 0, "dinner", a, None, 2, 1)
    lst = grocery.generate(c, monday)
    honey = next(i for i in lst["items"] if i["item"] == "honey")
    grocery.update_item(c, honey["id"], {"checked": 1})
    plan.add_entry(c, monday, 1, "dinner", b, None, 2, 1)   # adds more honey
    lst = grocery.generate(c, monday)
    honey = next(i for i in lst["items"] if i["item"] == "honey")
    assert honey["checked"] == 0 and honey["display"] == "1 2/3 tbsp"
    lst = grocery.generate(c, monday)                        # unchanged amount keeps its state
    grocery.update_item(c, honey["id"] if False else next(i for i in lst["items"] if i["item"] == "honey")["id"], {"checked": 1})
    lst = grocery.generate(c, monday)
    assert next(i for i in lst["items"] if i["item"] == "honey")["checked"] == 1
    assert grocery.section_for("dried lentils", {}) == "pantry"
