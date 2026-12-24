"""Grocery list generation: scale plan entries, merge ingredient lines, group by store section."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from fractions import Fraction

from .ingredients import VOLUME_ML, WEIGHT_G, unit_family

SECTIONS = ["produce", "meat & seafood", "dairy & eggs", "bakery", "pantry", "spices", "frozen", "other"]

_SECTION_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("spices", ("salt", "peppercorn", "cumin", "paprika", "cayenne", "chili powder", "chile powder", "chili flakes", "red-pepper flakes", "red pepper flakes",
                "turmeric", "coriander seed", "ground coriander", "cinnamon", "nutmeg", "whole clove", "allspice", "cardamom", "oregano", "dried thyme", "dried basil", "bay lea",
                "curry powder", "garam masala", "za'atar", "sumac", "smoked paprika", "fennel seed", "mustard seed", "caraway", "star anise", "five-spice", "saffron",
                "vanilla", "ground ginger", "onion powder", "garlic powder", "seasoning", "spice", "chili crisp", "msg")),
    ("dairy & eggs", ("milk", "butter", "cream", "yogurt", "cheese", "parmesan", "pecorino", "feta", "mozzarella", "cheddar", "ricotta", "gruyère", "gruyere", "egg", "crème fraîche",
                      "creme fraiche", "buttermilk", "sour cream", "mascarpone", "halloumi", "paneer", "ghee", "labneh", "kefir", "burrata", "goat cheese", "cotija", "queso",
                      "manchego", "parmigiano", "gorgonzola", "piave", "ciliegine", "half-and-half", "lard", "brie", "camembert", "fontina", "provolone", "taleggio", "asiago",
                      "pecorino", "comté", "comte", "emmental", "raclette", "stilton", "roquefort", "cream cheese", "crema", "quark", "skyr")),
    ("meat & seafood", ("chicken", "beef", "pork", "lamb", "turkey", "sausage", "bacon", "pancetta", "prosciutto", "steak", "ground", "shrimp", "salmon", "fish", "cod", "tuna", "halibut",
                        "scallop", "clam", "mussel", "anchov", "crab", "lobster", "squid", "trout", "duck", "veal", "chorizo", "ham", "brisket", "rib", "thigh", "breast", "tilapia",
                        "snapper", "bass", "mackerel", "sardine", "oyster", "meat", "fillet", "tofu", "tempeh", "seitan", "bone")),
    ("bakery", ("bread", "baguette", "tortilla", "pita", "naan", "bun", "roll", "croissant", "brioche", "sourdough", "english muffin", "crouton", "flatbread", "ciabatta", "loaf")),
    ("frozen", ("frozen", "ice cream", "puff pastry", "phyllo", "ice")),
    ("produce", ("onion", "garlic", "shallot", "scallion", "leek", "tomato", "potato", "carrot", "celery", "pepper", "chile", "chili", "jalapeño", "jalapeno", "lemon", "lime", "orange",
                 "apple", "pear", "banana", "berry", "berries", "grape", "melon", "peach", "plum", "cherry", "mango", "avocado", "cucumber", "zucchini", "squash", "pumpkin", "eggplant",
                 "spinach", "kale", "chard", "lettuce", "arugula", "cabbage", "broccoli", "broccolini", "cauliflower", "brussels", "asparagus", "green bean", "pea", "corn", "mushroom",
                 "ginger", "herb", "parsley", "cilantro", "basil", "mint", "dill", "thyme", "rosemary", "sage", "chive", "tarragon", "fennel", "radish", "beet", "turnip", "sweet potato",
                 "yam", "fruit", "vegetable", "greens", "bok choy", "napa", "sprout", "watercress", "endive", "radicchio", "artichoke", "okra", "plantain", "pomegranate", "fig", "date",
                 "citrus", "grapefruit", "lemongrass", "edamame", "microgreen", "salad", "snap pea", "snow pea", "tomatillo", "celery root", "parsnip", "rhubarb", "apricot", "nectarine",
                 "kiwi", "pineapple", "coconut", "papaya", "persimmon", "quince", "lychee", "tangerine", "clementine", "blood orange", "shiso", "makrut", "kaffir", "curry lea",
                 "blueberr", "strawberr", "raspberr", "blackberr", "cranberr", "cherries", "purslane", "haricots", "chervil", "coleslaw", "slaw", "gala", "honeycrisp", "granny smith",
                 "celeriac", "kohlrabi", "jicama", "daikon", "sunchoke", "romaine", "frisée", "frisee", "escarole", "mesclun", "collard", "mustard greens", "dandelion", "sorrel",
                 "lovage", "marjoram", "epazote", "oregano leaves", "fresh oregano", "fresh thyme", "fresh basil", "fresh dill")),
    ("pantry", ("oil", "vinegar", "flour", "sugar", "rice", "pasta", "noodle", "spaghetti", "penne", "orzo", "couscous", "quinoa", "lentil", "bean", "chickpea", "stock", "broth",
                "tomato paste", "canned", "can ", "coconut milk", "soy sauce", "fish sauce", "miso", "tahini", "honey", "maple", "molasses", "mustard", "mayonnaise", "ketchup",
                "hot sauce", "sriracha", "gochujang", "harissa", "nut", "almond", "walnut", "pecan", "peanut", "cashew", "pistachio", "seed", "sesame", "oat", "cereal", "cracker",
                "chocolate", "cocoa", "baking", "yeast", "cornstarch", "cornmeal", "polenta", "panko", "breadcrumb", "wine", "beer", "sake", "mirin", "vermouth", "bourbon", "rum",
                "vodka", "gin", "tequila", "liqueur", "bitters", "syrup", "jam", "preserve", "pickle", "caper", "olive", "sun-dried", "dried fruit", "raisin", "date", "chip",
                "tortilla chip", "wrapper", "extract", "gelatin", "capers", "sardine", "anchovy paste", "worcestershire", "hoisin", "oyster sauce", "curry paste", "tamarind",
                "chutney", "salsa", "coffee", "espresso", "tea", "water", "juice", "seltzer", "soda", "tonic", "ice cube",
                "pappardelle", "fusilli", "linguine", "fettuccine", "rigatoni", "bucatini", "tagliatelle", "farfalle", "macaroni", "ziti", "lasagna", "gnocchi", "ramen", "udon",
                "soba", "vermicelli", "arborio", "carnaroli", "bulgur", "farro", "barley", "kasha", "amaranth", "millet", "freekeh", "grits", "masa", "matzo", "semolina",
                "tamari", "ponzu", "sherry", "agave", "nori", "pepita", "pie dough", "pie crust", "puff pastry", "absinthe", "brandy", "cognac", "grand marnier", "marsala",
                "madeira", "port", "chianti", "prosecco", "champagne", "cider", "kombu", "dashi", "bonito", "furikake", "xawaash", "berbere", "ras el hanout", "dukkah",
                "cassareep", "pomegranate molasses", "rose water", "orange blossom", "stock cube", "bouillon", "gelatin", "pectin", "agar", "shortening", "coconut oil", "sesame oil")),
]

_STRIP_WORDS = {"fresh", "freshly", "large", "small", "medium", "ripe", "whole", "boneless", "skinless", "extra-virgin", "extra virgin", "finely", "thinly", "roughly", "coarsely",
                "chopped", "minced", "sliced", "diced", "grated", "shredded", "peeled", "trimmed", "halved", "quartered", "toasted", "packed", "plus", "more",
                "for", "serving", "garnish", "divided", "optional", "or", "and", "of", "the", "about", "to", "taste", "good", "quality", "best", "very", "roughly", "cut", "into",
                "pieces", "piece", "at", "room", "temperature", "softened", "melted", "cooked", "uncooked", "raw", "low-sodium", "low sodium",
                "reduced-sodium", "reduced sodium", "full-fat", "full fat", "low-fat", "low fat", "nonfat", "flaky"}

PANTRY_DEFAULTS = ["kosher salt", "salt", "black pepper", "pepper", "olive oil", "extra-virgin olive oil", "water", "neutral oil", "vegetable oil", "sugar", "granulated sugar", "flour", "all-purpose flour"]


def normalize_item(item: str) -> str:
    text = item.lower()
    text = re.sub(r"\(.*?\)", " ", text)
    text = text.replace("-", " ")
    text = re.sub(r"[^\w' ]", " ", text)  # \w keeps accented letters (jalapeño, crème fraîche)
    words = [w for w in text.split() if w not in _STRIP_WORDS]
    if not words:
        words = text.split()
    text = " ".join(words).strip()
    return singularize(text)


def singularize(text: str) -> str:
    if not text:
        return text
    words = text.split()
    w = words[-1]
    if w in ("hummus", "couscous", "asparagus", "molasses", "swiss", "brussels", "greens", "oats", "grits", "chips", "lentils", "beans", "peas", "berries", "sprouts", "capers", "olives"):
        w = {"greens": "greens", "oats": "oats", "grits": "grits", "chips": "chip", "lentils": "lentil", "beans": "bean", "peas": "pea", "berries": "berry", "sprouts": "sprout", "capers": "caper", "olives": "olive"}.get(w, w)
    elif w.endswith("ves"):
        pass  # leaves, chives, olives, cloves
    elif w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith(("oes", "shes", "ches", "sses", "xes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        w = w[:-1]
    words[-1] = w
    return " ".join(words)


_PHRASES: list[tuple[str, tuple[str, ...]]] = [
    ("spices", ("red-pepper flakes", "red pepper flakes", "crushed red pepper", "chili flakes", "chile flakes", "chili powder", "chile powder", "black pepper",
                "white pepper", "peppercorn", "cayenne", "aleppo", "ancho", "chipotle powder", "gochugaru", "dried chile", "dried chili", "urfa", "pepper flakes")),
    ("pantry", ("tomato paste", "canned tomato", "crushed tomato", "whole peeled tomato", "diced tomato", "tomato sauce", "sun-dried tomato", "chili crisp", "chili oil",
                "chile oil", "chipotle in adobo", "chipotles in adobo", "canned", "jarred", "pickled", "roasted red pepper", "peppadew", "frozen pea", "frozen corn")),
    ("produce", ("bell pepper", "red pepper", "green pepper", "yellow pepper", "orange pepper", "poblano", "jalapeño", "jalapeno", "serrano", "habanero", "fresno",
                 "thai chile", "thai chili", "bird's eye", "shishito", "padrón", "padron", "banana pepper", "chile", "chili", "chiles", "chilies", "chilis")),
]


def _has(text: str, keyword: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(keyword), text) is not None


def section_for(item: str, overrides: dict[str, str]) -> str:
    key = normalize_item(item)
    if key in overrides:
        return overrides[key]
    if item.lower() in overrides:
        return overrides[item.lower()]
    text = item.lower()
    for section, phrases in _PHRASES:
        if any(_has(text, k) for k in phrases):
            return section
    if any(_has(text, k) for k in ("dried", "ground", "powder", "flakes")) and not any(_has(text, k) for k in ("ground beef", "ground pork", "ground turkey", "ground chicken", "ground lamb", "ground meat", "ground bison")):
        if any(_has(text, k) for k in ("cumin", "coriander", "cinnamon", "ginger", "turmeric", "pepper", "oregano", "thyme", "basil", "clove", "cardamom", "nutmeg", "mustard", "fennel", "paprika", "garlic", "onion", "allspice", "spice", "curry", "sumac", "chile", "chili")):
            return "spices"
    for section, keywords in _SECTION_KEYWORDS:
        if any(_has(text, k) for k in keywords):
            return section
    return "other"


def _fmt(q: float | None) -> str:
    if q is None:
        return ""
    if q >= 10:
        return f"{q:.1f}".rstrip("0").rstrip(".")
    fr = Fraction(q).limit_denominator(8)
    whole, rem = divmod(fr.numerator, fr.denominator)
    parts = []
    if whole:
        parts.append(str(whole))
    if rem:
        parts.append(f"{rem}/{fr.denominator}")
    return " ".join(parts) or "0"


def _best_volume(ml: float) -> tuple[float, str]:
    if ml >= VOLUME_ML["cup"] * 0.75:
        return ml / VOLUME_ML["cup"], "cup"
    if ml >= VOLUME_ML["tbsp"]:
        return ml / VOLUME_ML["tbsp"], "tbsp"
    return ml / VOLUME_ML["tsp"], "tsp"


def _best_weight(g: float, prefer_metric: bool) -> tuple[float, str]:
    if prefer_metric:
        return (g / 1000, "kg") if g >= 1000 else (g, "g")
    return (g / WEIGHT_G["lb"], "lb") if g >= WEIGHT_G["lb"] else (g / WEIGHT_G["oz"], "oz")


def _plural(unit: str, q: float) -> str:
    if q > 1 and unit in ("cup", "clove", "can", "bunch", "sprig", "stalk", "slice", "piece", "head", "package", "stick", "ear", "sheet", "jar", "bottle", "pinch", "dash", "handful", "pint", "quart"):
        return unit + "s"
    if q > 1 and unit == "leaf":
        return "leaves"
    return unit


def merge_lines(lines: list[dict]) -> tuple[float | None, str | None, str]:
    """lines: [{qty, unit}] already scaled. Returns (qty, unit, display)."""
    units = {l["unit"] for l in lines}
    qtys_known = all(l["qty"] is not None for l in lines)
    if len(units) == 1 and qtys_known:
        unit = next(iter(units))
        total = sum(l["qty"] for l in lines)
        return total, unit, (_fmt(total) + (" " + _plural(unit, total) if unit else "")).strip()
    families = {unit_family(u) for u in units}
    if qtys_known and len(families) == 1 and None not in families:
        fam = next(iter(families))
        if fam == "volume":
            ml = sum(l["qty"] * VOLUME_ML[l["unit"]] for l in lines)
            q, u = _best_volume(ml)
        else:
            g = sum(l["qty"] * WEIGHT_G[l["unit"]] for l in lines)
            q, u = _best_weight(g, prefer_metric=all(l["unit"] in ("g", "kg") for l in lines))
        return q, u, f"{_fmt(q)} {_plural(u, q)}"
    # incompatible: list each amount
    parts = []
    for l in lines:
        if l["qty"] is None:
            parts.append(l.get("text") or "some")
        else:
            parts.append((_fmt(l["qty"]) + (" " + _plural(l["unit"], l["qty"]) if l["unit"] else "")).strip())
    return None, None, " + ".join(parts)


def section_order(conn: sqlite3.Connection) -> list[str]:
    """Store-layout order for sections (settings.section_order), falling back to the default list."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'section_order'").fetchone()
    try:
        saved = [s for s in json.loads(row["value"]) if s in SECTIONS] if row else []
    except (ValueError, TypeError):
        saved = []
    return saved + [s for s in SECTIONS if s not in saved]


def set_section_order(conn: sqlite3.Connection, order: list[str]) -> list[str]:
    order = [s for s in order if s in SECTIONS]
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('section_order', ?)", (json.dumps(order),))
    return section_order(conn)


def _staples(conn: sqlite3.Connection) -> list[str]:
    return [r["item_pattern"].lower() for r in conn.execute("SELECT item_pattern FROM pantry_staples WHERE active = 1")]


def is_staple(item_key: str, staples: list[str]) -> bool:
    return any(item_key == s or item_key == normalize_item(s) for s in staples)


SPANS = (1, 2, 3, 0)  # 0 = rest of the week


def shop_span(conn: sqlite3.Connection) -> int:
    """Shared household preference: how many days a shopping trip covers (0 = through Sunday)."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'shop_span'").fetchone()
    try:
        v = int(json.loads(row["value"])) if row else 0
    except (ValueError, TypeError):
        v = 0
    return v if v in SPANS else 0


def set_shop_span(conn: sqlite3.Connection, span: int) -> int:
    if span not in SPANS:
        raise ValueError("span must be 1, 2, 3 or 0 (rest of week)")
    conn.execute("INSERT INTO settings (key, value) VALUES ('shop_span', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (json.dumps(span),))
    return span


def window(monday: date, span: int, today: date | None = None) -> tuple[int, int]:
    """Day indexes (Mon = 0) a list generated now should cover: starts today for the current week,
    Monday for any other week; ends after `span` days or on Sunday."""
    from .weeks import today as _today
    t = today or _today()
    start = (t - monday).days
    start = start if 0 <= start <= 6 else 0
    end = 6 if span == 0 else min(6, start + span - 1)
    return start, end


def generate(conn: sqlite3.Connection, monday: date, from_day: int | None = None, to_day: int | None = None) -> dict:
    from ..db import transaction
    if from_day is None or to_day is None:
        from_day, to_day = window(monday, shop_span(conn))
    if not (0 <= from_day <= to_day <= 6):
        raise ValueError("bad day window")
    with transaction(conn):
        return _generate(conn, monday, from_day, to_day)


def _generate(conn: sqlite3.Connection, monday: date, from_day: int, to_day: int) -> dict:
    week = monday.isoformat()
    overrides = {r["item"]: r["section"] for r in conn.execute("SELECT item, section FROM section_overrides")}
    staples = _staples(conn)
    entries = conn.execute(
        "SELECT p.id, p.recipe_id, p.servings, r.servings AS base, r.title FROM meal_plan p JOIN recipes r ON r.id = p.recipe_id "
        "WHERE p.week_start = ? AND p.held = 0 AND p.day BETWEEN ? AND ?", (week, from_day, to_day)
    ).fetchall()
    groups: dict[str, dict] = {}
    for e in entries:
        factor = (e["servings"] / e["base"]) if e["servings"] and e["base"] else 1.0
        rows = list(conn.execute("SELECT raw_text, qty, qty_max, unit, item, 0 AS extra FROM recipe_ingredients WHERE recipe_id = ? ORDER BY position", (e["recipe_id"],)))
        rows += list(conn.execute("SELECT raw_text, qty, qty_max, unit, item, 1 AS extra FROM recipe_extras WHERE recipe_id = ? ORDER BY id", (e["recipe_id"],)))
        for ing in rows:
            item = ing["item"] or ing["raw_text"]
            if all(w in _STRIP_WORDS for w in item.lower().split()):
                item = ing["raw_text"]  # parser returned only descriptors ("whole", "very ripe"): keep the whole line
            key = normalize_item(item)
            if not key or is_staple(key, staples):
                continue
            g = groups.setdefault(key, {"item": key, "orig": item, "lines": [], "sources": []})
            qty = ing["qty"]
            if qty is not None and ing["qty_max"]:
                qty = ing["qty_max"]  # shop for the upper bound of a range
            g["lines"].append({"qty": qty * factor if qty is not None else None, "unit": ing["unit"], "text": ing["raw_text"]})
            g["sources"].append({"recipe_id": e["recipe_id"], "title": e["title"] + (" (also buy)" if ing["extra"] else ""), "raw_text": ing["raw_text"], "factor": round(factor, 2)})
    # Preserve checked state + manual items from the existing list.
    existing = conn.execute("SELECT id FROM grocery_lists WHERE week_start = ?", (week,)).fetchone()
    checked: dict[str, str] = {}   # item -> display it was checked at; a changed amount means "buy more", so uncheck
    manual: list[sqlite3.Row] = []
    prior_ids: dict[str, int] = {}
    if existing:
        for r in conn.execute("SELECT * FROM grocery_items WHERE list_id = ?", (existing["id"],)):
            if r["manual"]:
                manual.append(r)
            else:
                prior_ids[r["item"]] = r["id"]
                if r["checked"]:
                    checked[r["item"]] = r["display"] or ""
        list_id = existing["id"]
        conn.execute("UPDATE grocery_lists SET generated_at = datetime('now'), from_day = ?, to_day = ? WHERE id = ?", (from_day, to_day, list_id))
    else:
        list_id = conn.execute("INSERT INTO grocery_lists (week_start, generated_at, from_day, to_day) VALUES (?, datetime('now'), ?, ?)", (week, from_day, to_day)).lastrowid
    order = {s: i for i, s in enumerate(section_order(conn))}
    rows = []
    for key, g in groups.items():
        qty, unit, display = merge_lines(g["lines"])
        if all(l["qty"] is None for l in g["lines"]):
            display = ""  # unquantified ("for serving"); the source line is one tap away
        section = section_for(g["orig"], overrides)
        if section not in overrides.values() and any(l["unit"] in ("can", "jar") for l in g["lines"]) and section == "produce":
            section = "pantry"
        still_checked = 1 if key in checked and checked[key] == (display or "") else 0
        rows.append((key, qty, unit, display, section, still_checked, g["sources"]))
    rows.sort(key=lambda r: (order.get(r[4], 99), r[0]))
    keep: list[int] = []
    for pos, (key, qty, unit, display, section, chk, sources) in enumerate(rows):
        if key in prior_ids:  # same line as before: update in place so offline checkbox writes keyed by id still land
            conn.execute("UPDATE grocery_items SET qty = ?, unit = ?, display = ?, section = ?, checked = ?, sources_json = ?, position = ?, updated_at = datetime('now') WHERE id = ?",
                         (qty, unit, display, section, chk, json.dumps(sources), pos, prior_ids[key]))
            keep.append(prior_ids[key])
        else:
            cur = conn.execute(
                "INSERT INTO grocery_items (list_id, item, qty, unit, display, section, checked, manual, sources_json, position) VALUES (?,?,?,?,?,?,?,0,?,?)",
                (list_id, key, qty, unit, display, section, chk, json.dumps(sources), pos))
            keep.append(cur.lastrowid)
    # lines no longer produced by the plan go away
    if keep:
        conn.execute(f"DELETE FROM grocery_items WHERE list_id = ? AND manual = 0 AND id NOT IN ({','.join('?' * len(keep))})", (list_id, *keep))
    else:
        conn.execute("DELETE FROM grocery_items WHERE list_id = ? AND manual = 0", (list_id,))
    return get_list(conn, monday)


def held_entries(conn: sqlite3.Connection, monday: date, from_day: int = 0, to_day: int = 6) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT p.id, p.day, p.slot, p.recipe_id, r.title FROM meal_plan p JOIN recipes r ON r.id = p.recipe_id "
        "WHERE p.week_start = ? AND p.held = 1 AND p.day BETWEEN ? AND ? ORDER BY p.day, p.slot",
        (monday.isoformat(), from_day, to_day))]


def covered_dishes(conn: sqlite3.Connection, monday: date, from_day: int, to_day: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT p.day, p.slot, r.title FROM meal_plan p JOIN recipes r ON r.id = p.recipe_id "
        "WHERE p.week_start = ? AND p.held = 0 AND p.day BETWEEN ? AND ? ORDER BY p.day, p.slot",
        (monday.isoformat(), from_day, to_day))]


def get_list(conn: sqlite3.Connection, monday: date) -> dict:
    week = monday.isoformat()
    lst = conn.execute("SELECT * FROM grocery_lists WHERE week_start = ?", (week,)).fetchone()
    sections = section_order(conn)
    span = shop_span(conn)
    want_from, want_to = window(monday, span)
    if not lst:
        return {"week_start": week, "generated_at": None, "sections": sections, "items": [], "held": held_entries(conn, monday, want_from, want_to),
                "shop_span": span, "from_day": want_from, "to_day": want_to, "stale": False, "dishes": covered_dishes(conn, monday, want_from, want_to)}
    from_day = lst["from_day"] if lst["from_day"] is not None else 0
    to_day = lst["to_day"] if lst["to_day"] is not None else 6
    # Stale: a day in the list has passed (current week) — the client regenerates so cooked dishes drop off.
    stale = lst["generated_at"] is not None and from_day < want_from
    items = []
    for r in conn.execute("SELECT * FROM grocery_items WHERE list_id = ? ORDER BY position, id", (lst["id"],)):
        d = dict(r)
        d["sources"] = json.loads(r["sources_json"]) if r["sources_json"] else []
        d.pop("sources_json")
        items.append(d)
    order = {s: i for i, s in enumerate(sections)}
    items.sort(key=lambda i: (order.get(i["section"], 99), i["position"], i["id"]))
    return {"week_start": week, "generated_at": lst["generated_at"], "sections": sections, "items": items,
            "held": held_entries(conn, monday, from_day, to_day), "shop_span": span, "from_day": from_day, "to_day": to_day,
            "stale": stale, "dishes": covered_dishes(conn, monday, from_day, to_day)}


def add_manual(conn: sqlite3.Connection, monday: date, item: str, qty: float | None, unit: str | None, section: str | None) -> dict:
    week = monday.isoformat()
    conn.execute("INSERT OR IGNORE INTO grocery_lists (week_start) VALUES (?)", (week,))
    list_id = conn.execute("SELECT id FROM grocery_lists WHERE week_start = ?", (week,)).fetchone()["id"]
    overrides = {r["item"]: r["section"] for r in conn.execute("SELECT item, section FROM section_overrides")}
    section = section or section_for(item, overrides)
    display = ((_fmt(qty) + " " if qty else "") + (unit or "")).strip()
    pos = conn.execute("SELECT coalesce(max(position), -1) + 1 FROM grocery_items WHERE list_id = ?", (list_id,)).fetchone()[0]
    cur = conn.execute("INSERT INTO grocery_items (list_id, item, qty, unit, display, section, manual, position) VALUES (?,?,?,?,?,?,1,?)",
                       (list_id, item.strip(), qty, unit, display, section, pos))
    return get_item(conn, cur.lastrowid)


def get_item(conn: sqlite3.Connection, item_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM grocery_items WHERE id = ?", (item_id,)).fetchone()
    if not r:
        return None
    d = dict(r); d["sources"] = json.loads(r["sources_json"]) if r["sources_json"] else []; d.pop("sources_json")
    return d


def update_item(conn: sqlite3.Connection, item_id: int, fields: dict) -> dict | None:
    allowed = {k: v for k, v in fields.items() if k in ("checked", "section", "item", "display", "position")}
    if "section" in allowed:
        row = conn.execute("SELECT item FROM grocery_items WHERE id = ?", (item_id,)).fetchone()
        if row:
            conn.execute("INSERT OR REPLACE INTO section_overrides (item, section) VALUES (?, ?)", (normalize_item(row["item"]), allowed["section"]))
    if allowed:
        sets = ", ".join(f"{k} = ?" for k in allowed) + ", updated_at = datetime('now')"
        conn.execute(f"UPDATE grocery_items SET {sets} WHERE id = ?", (*allowed.values(), item_id))
    return get_item(conn, item_id)


def export_text(conn: sqlite3.Connection, monday: date, include_checked: bool = False) -> str:
    data = get_list(conn, monday)  # items already in store order
    lines = [f"Groceries — week of {monday.strftime('%b %-d')}"]
    current = None
    for it in data["items"]:
        if it["checked"] and not include_checked:
            continue
        if it["section"] != current:
            current = it["section"]; lines.append(""); lines.append(current.upper())
        lines.append(f"- {it['item']}" + (f" ({it['display']})" if it["display"] else ""))
    return "\n".join(lines) + "\n"
