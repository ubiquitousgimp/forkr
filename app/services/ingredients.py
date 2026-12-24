"""Ingredient line parsing (ingredient-parser-nlp) and unit normalisation for grocery merging."""
from __future__ import annotations

import json
import logging
import re
from fractions import Fraction
from functools import lru_cache

log = logging.getLogger(__name__)

# Canonical unit names and how to convert within a family. Volumes in ml, weights in g.
UNIT_ALIASES = {
    "teaspoon": "tsp", "teaspoons": "tsp", "tsp": "tsp", "tsps": "tsp", "t": "tsp",
    "tablespoon": "tbsp", "tablespoons": "tbsp", "tbsp": "tbsp", "tbsps": "tbsp", "tbs": "tbsp", "tbl": "tbsp",
    "cup": "cup", "cups": "cup", "c": "cup",
    "fluid ounce": "fl oz", "fluid ounces": "fl oz", "fl oz": "fl oz", "fl. oz.": "fl oz", "fl_oz": "fl oz",
    "pint": "pint", "pints": "pint", "pt": "pint",
    "quart": "quart", "quarts": "quart", "qt": "quart",
    "gallon": "gallon", "gallons": "gallon", "gal": "gallon",
    "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml", "ml": "ml",
    "liter": "l", "liters": "l", "litre": "l", "litres": "l", "l": "l",
    "ounce": "oz", "ounces": "oz", "oz": "oz",
    "pound": "lb", "pounds": "lb", "lb": "lb", "lbs": "lb",
    "gram": "g", "grams": "g", "g": "g",
    "kilogram": "kg", "kilograms": "kg", "kg": "kg",
    "clove": "clove", "cloves": "clove",
    "can": "can", "cans": "can",
    "bunch": "bunch", "bunches": "bunch",
    "sprig": "sprig", "sprigs": "sprig",
    "stalk": "stalk", "stalks": "stalk",
    "slice": "slice", "slices": "slice",
    "pinch": "pinch", "pinches": "pinch",
    "dash": "dash", "dashes": "dash",
    "package": "package", "packages": "package", "pkg": "package",
    "stick": "stick", "sticks": "stick",
    "head": "head", "heads": "head",
    "piece": "piece", "pieces": "piece",
    "handful": "handful", "handfuls": "handful",
    "jar": "jar", "jars": "jar", "bottle": "bottle", "bottles": "bottle",
    "ear": "ear", "ears": "ear", "leaf": "leaf", "leaves": "leaf", "sheet": "sheet", "sheets": "sheet",
}
VOLUME_ML = {"tsp": 4.929, "tbsp": 14.787, "fl oz": 29.574, "cup": 236.588, "pint": 473.176, "quart": 946.353, "gallon": 3785.41, "ml": 1.0, "l": 1000.0}
WEIGHT_G = {"oz": 28.3495, "lb": 453.592, "g": 1.0, "kg": 1000.0}


def canonical_unit(unit) -> str | None:
    if unit is None:
        return None
    text = str(unit).strip().lower()
    if not text:
        return None
    text = text.replace("_", " ")
    if text in UNIT_ALIASES:
        return UNIT_ALIASES[text]
    # pint Unit objects stringify as e.g. "tablespoon"; also handle "fluid_ounce"
    text2 = re.sub(r"[^a-z. ]", "", text)
    return UNIT_ALIASES.get(text2, text2 or None)


def unit_family(unit: str | None) -> str | None:
    if unit in VOLUME_ML:
        return "volume"
    if unit in WEIGHT_G:
        return "weight"
    return None


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, Fraction):
            return float(value)
        return float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return None


@lru_cache(maxsize=1)
def _parser():
    from ingredient_parser import parse_ingredient  # slow import: NLTK data
    return parse_ingredient


def parse_line(raw_text: str) -> dict:
    """Parse one ingredient line into {qty, qty_max, unit, item, prep, note, amounts}."""
    result = {"raw_text": raw_text, "qty": None, "qty_max": None, "unit": None, "item": None, "size": None, "prep": None, "note": None, "amounts_json": None}
    try:
        parsed = _parser()(raw_text, string_units=False)
    except Exception as exc:  # never let one odd line abort an import
        log.warning("ingredient parse failed for %r: %s", raw_text, exc)
        result["item"] = raw_text.lower()
        return result
    names = parsed.name if isinstance(parsed.name, list) else ([parsed.name] if parsed.name else [])
    if names:
        result["item"] = names[0].text.strip().lower()
        if len(names) > 1:
            result["note"] = "also: " + ", ".join(n.text for n in names[1:])
    else:
        result["item"] = raw_text.lower()
    amounts = []
    for a in parsed.amount:
        qty = _num(getattr(a, "quantity", None))
        qty_max = _num(getattr(a, "quantity_max", None)) if getattr(a, "RANGE", False) else None
        amounts.append({"qty": qty, "qty_max": qty_max, "unit": canonical_unit(getattr(a, "unit", None)), "text": a.text})
    if amounts:
        result["qty"] = amounts[0]["qty"]
        result["qty_max"] = amounts[0]["qty_max"]
        result["unit"] = amounts[0]["unit"]
        result["amounts_json"] = json.dumps(amounts)
    if parsed.size:
        result["size"] = parsed.size.text
    if parsed.preparation:
        result["prep"] = parsed.preparation.text
    if parsed.comment:
        result["note"] = (result["note"] + "; " if result["note"] else "") + parsed.comment.text
    return result
