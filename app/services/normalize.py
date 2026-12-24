"""Turn a schema.org Recipe (JSON-LD dict) into Forkr's internal recipe shape.

One code path serves bulk seed files and live URL imports, so every polymorphic
field shape observed in the wild is handled here and covered by tests/test_normalize.py.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

_WS = re.compile(r"\s+")
_FRACTIONS = {
    "¼": "1/4", "½": "1/2", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8",
    "⅜": "3/8", "⅝": "5/8", "⅞": "7/8", "⅕": "1/5", "⅖": "2/5", "⅗": "3/5", "⅘": "4/5", "⅙": "1/6", "⅚": "5/6",
}
_DURATION = re.compile(
    r"^P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?$", re.I
)


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    for _ in range(3):  # sites double-encode (&amp;mdash;)
        unescaped = html.unescape(value)
        if unescaped == value:
            break
        value = unescaped
    value = re.sub(r"<[^>]+>", " ", value)
    value = unicodedata.normalize("NFC", value).replace("\xa0", " ")
    value = _WS.sub(" ", value).strip()
    return value or None


def normalize_fractions(text: str) -> str:
    """'1½ cups' -> '1 1/2 cups'. Keeps the parser and grocery math on ASCII."""
    out = []
    for i, ch in enumerate(text):
        if ch in _FRACTIONS:
            if i > 0 and text[i - 1].isdigit():
                out.append(" ")
            out.append(_FRACTIONS[ch])
        else:
            out.append(ch)
    return "".join(out)


def parse_duration_minutes(value: Any) -> int | None:
    if not value or not isinstance(value, str):
        return None
    m = _DURATION.match(value.strip())
    if not m:
        return None
    parts = {k: int(v) for k, v in m.groupdict().items() if v}
    if not parts:
        return None
    return parts.get("d", 0) * 1440 + parts.get("h", 0) * 60 + parts.get("m", 0) + round(parts.get("s", 0) / 60)


def first_image_url(image: Any) -> str | None:
    if image is None:
        return None
    if isinstance(image, list):
        for candidate in image:
            url = first_image_url(candidate)
            if url:
                return url
        return None
    if isinstance(image, dict):
        return clean_text(image.get("contentUrl") or image.get("url"))
    if isinstance(image, str):
        return clean_text(image)
    return None


def split_list(value: Any) -> list[str]:
    """recipeCategory / keywords / recipeCuisine: comma-separated string, list, or missing."""
    if value is None:
        return []
    if isinstance(value, list):
        items = []
        for v in value:
            items.extend(split_list(v))
        return items
    text = clean_text(value)
    if not text:
        return []
    return [t.strip().lower() for t in text.split(",") if t.strip()]


def flatten_instructions(value: Any) -> list[dict]:
    """HowToStep / HowToSection / str / list / dict / None -> [{heading, text}]."""
    steps: list[dict] = []

    def walk(node: Any, heading: str | None) -> None:
        if node is None:
            return
        if isinstance(node, str):
            text = clean_text(node)
            if text:
                steps.append({"heading": heading, "text": text})
            return
        if isinstance(node, list):
            for n in node:
                walk(n, heading)
            return
        if isinstance(node, dict):
            kind = node.get("@type")
            if kind == "HowToSection" or "itemListElement" in node:
                walk(node.get("itemListElement"), clean_text(node.get("name")) or heading)
                return
            text = clean_text(node.get("text") or node.get("name"))
            if text:
                steps.append({"heading": heading, "text": text})

    walk(value, None)
    # Only the first step of a section carries the heading, so the UI shows it once.
    seen: set[str] = set()
    for s in steps:
        if s["heading"] and s["heading"] in seen:
            s["heading"] = None
        elif s["heading"]:
            seen.add(s["heading"])
    return steps


_WORDS = {w: i for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])}
_NUMBER_WORDS = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)


def parse_servings(yield_text: str | None) -> int | None:
    """Best-effort integer servings: prefer 'N servings', else the first integer."""
    if not yield_text:
        return None
    yield_text = _NUMBER_WORDS.sub(lambda m: str(_WORDS[m.group(0).lower()]), yield_text)
    m = re.search(r"(\d+)(?:\s*(?:to|-|or)\s*(\d+))?\s*(?:main[- ]course\s+)?servings?", yield_text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\d+", yield_text)
    return int(m.group(0)) if m else None


def parse_yield(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    text = clean_text(value)
    return text.rstrip(".") if text else None


def parse_author(value: Any) -> str | None:
    if isinstance(value, list):
        names = [parse_author(v) for v in value]
        names = [n for n in names if n]
        return ", ".join(names) or None
    if isinstance(value, dict):
        return clean_text(value.get("name"))
    return clean_text(value)


def parse_rating(value: Any) -> tuple[float | None, int | None]:
    if not isinstance(value, dict):
        return None, None
    try:
        rating = float(value.get("ratingValue")) if value.get("ratingValue") not in (None, "") else None
    except (TypeError, ValueError):
        rating = None
    try:
        count = int(value.get("ratingCount") or value.get("reviewCount") or 0) or None
    except (TypeError, ValueError):
        count = None
    return rating, count


def parse_date(value: Any) -> str | None:
    text = clean_text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return text[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text) else None


def web_url(url: Any, typed: bool = False) -> str | None:
    """The address if it is a real http(s) one, else None. Recipe links are shown as links people tap and
    come from pages we import, so javascript:, data: and the like must never be stored.
    typed=True is for what a person wrote in the form: "kingarthurbaking.com/recipes/x" gets its https://."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if typed and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?", url, re.I):
        url = "https://" + url
    try:
        parts = urlparse(url)
    except ValueError:
        return None
    return url if parts.scheme.lower() in ("http", "https") and parts.netloc else None


def site_from_url(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host or None


_STEP_NOISE = re.compile(r"^(?:recipe (?:courtesy|by|from)|photograph by|photo by|adapted from|serves \d+\.?|makes \d+.*|.*test kitchen\.?|williams[- ]sonoma.*|advertisement|print|share|save)$", re.I)


def clean_steps(steps: list[dict]) -> list[dict]:
    """Drop bylines and credits that sites leave in the instruction list ("Williams-Sonoma Test Kitchen")."""
    out = []
    for s in steps:
        text = (s.get("text") or "").strip()
        bare = text.rstrip(".,;:!")
        if not text or _STEP_NOISE.match(bare):
            continue
        words = bare.split()
        # a name-like fragment: every word Title Case, no digits, no sentence punctuation ("Lori Rice")
        if len(words) <= 4 and not re.search(r"\d", bare) and text == bare and all(w[:1].isupper() for w in words) and len(words) >= 2:
            continue
        out.append({"heading": s.get("heading"), "text": text})
    return out


def normalize_ingredient_line(line: Any) -> str | None:
    text = clean_text(line)
    return normalize_fractions(text) if text else None


def normalize_jsonld(recipe: dict, source_url: str | None = None) -> dict:
    """Map a schema.org Recipe dict to the internal shape consumed by services.recipes.insert_recipe."""
    url = clean_text(source_url or recipe.get("url") or recipe.get("mainEntityOfPage") or recipe.get("@id"))
    if isinstance(recipe.get("mainEntityOfPage"), dict) and not url:
        url = clean_text(recipe["mainEntityOfPage"].get("@id"))
    ingredients = [t for t in (normalize_ingredient_line(i) for i in (recipe.get("recipeIngredient") or [])) if t]
    instructions = clean_steps(flatten_instructions(recipe.get("recipeInstructions")))
    yield_text = parse_yield(recipe.get("recipeYield"))
    rating, rating_count = parse_rating(recipe.get("aggregateRating"))
    tags: list[tuple[str, str]] = []
    seen: set[str] = set()
    for kind, key in (("category", "recipeCategory"), ("keyword", "keywords")):
        for name in split_list(recipe.get(key)):
            if name not in seen:
                seen.add(name)
                tags.append((name, kind))
    nutrition = recipe.get("nutrition") if isinstance(recipe.get("nutrition"), dict) else None
    if nutrition:
        nutrition = {k: v for k, v in nutrition.items() if not k.startswith("@")}
    needs_review = not ingredients or not instructions
    return {
        "source_url": url,
        "source_site": site_from_url(url),
        "title": clean_text(recipe.get("name") or recipe.get("headline")) or "Untitled recipe",
        "description": clean_text(recipe.get("description")),
        "author": parse_author(recipe.get("author")),
        "image_source_url": first_image_url(recipe.get("image")),
        "prep_min": parse_duration_minutes(recipe.get("prepTime")),
        "cook_min": parse_duration_minutes(recipe.get("cookTime")),
        "total_min": parse_duration_minutes(recipe.get("totalTime")),
        "yield_text": yield_text,
        "servings": parse_servings(yield_text),
        "rating": rating,
        "rating_count": rating_count,
        "nutrition": nutrition,
        "instructions": instructions,
        "ingredients": ingredients,
        "tags": tags,
        "cuisine": ", ".join(split_list(recipe.get("recipeCuisine"))) or None,
        "published_at": parse_date(recipe.get("datePublished")),
        "needs_review": needs_review,
    }
