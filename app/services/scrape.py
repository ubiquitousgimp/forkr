"""Fetch a recipe page and turn it into the internal recipe shape.

Order: schema.org JSON-LD (via extruct) -> recipe-scrapers (site-specific parsers + wild mode).
JSON-LD first because it is what most recipe sites publish, so one normaliser serves nearly all of them.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .. import config
from .normalize import clean_steps, clean_text, normalize_ingredient_line, normalize_jsonld, parse_servings, site_from_url

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"


MAX_HTML = 5 * 1024 * 1024


def assert_public_url(url: str) -> None:
    """Refuse URLs that resolve to private, loopback, link-local or ULA addresses (SSRF guard)."""
    import ipaddress
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ScrapeError("only http(s) URLs can be imported")
    if u.port not in (None, 80, 443, 8080, 8443):
        raise ScrapeError("that port is not allowed")
    host = u.hostname.lower()
    if host in ("localhost",) or host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa")):
        raise ScrapeError("local addresses can't be imported")
    try:
        infos = socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ScrapeError("that host doesn't resolve")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ScrapeError("local addresses can't be imported")


def assert_public_peer(resp: httpx.Response) -> None:
    """Refuse an answer that came from a private address. assert_public_url checks what a name resolves to;
    the connection resolves it again, and a hostile name can answer differently the second time. This looks
    at the address actually connected to, before any of the answer is read."""
    import ipaddress
    stream = resp.extensions.get("network_stream")
    if stream is None:      # no socket at all (a test transport)
        return
    addr = stream.get_extra_info("server_addr")
    try:
        ip = ipaddress.ip_address(addr[0])
    except (TypeError, ValueError, IndexError):
        raise ScrapeError("could not tell where the answer came from")
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if not ip.is_global or ip.is_multicast:
        raise ScrapeError("local addresses can't be imported")


def _read_capped(resp: httpx.Response, limit: int) -> bytes:
    chunks, size = [], 0
    for chunk in resp.iter_bytes():
        size += len(chunk)
        if size > limit:
            raise ScrapeError(f"the page is too large (> {limit // (1024 * 1024)} MB)")
        chunks.append(chunk)
    return b"".join(chunks)


class ScrapeError(Exception):
    def __init__(self, message: str, blocked: bool = False):
        super().__init__(message)
        self.blocked = blocked


def fetch_via_flaresolverr(url: str) -> tuple[str, str]:
    """Render the page in FlareSolverr's headless browser. Raises ScrapeError."""
    if not config.FLARESOLVERR_URL:
        raise ScrapeError("blocked")
    assert_public_url(url)
    try:
        with httpx.Client(timeout=55) as client:
            resp = client.post(config.FLARESOLVERR_URL + "/v1", json={"cmd": "request.get", "url": url, "maxTimeout": 45000})
        data = resp.json()
    except Exception as exc:
        raise ScrapeError(f"browser fallback failed: {exc.__class__.__name__}") from exc
    if data.get("status") != "ok" or not data.get("solution"):
        raise ScrapeError(f"browser fallback failed: {data.get('message') or 'unknown error'}")
    sol = data["solution"]
    if int(sol.get("status", 0)) >= 400:
        raise ScrapeError(f"the page returned HTTP {sol.get('status')} even in a browser")
    final = sol.get("url") or url
    assert_public_url(final)   # the browser follows redirects on its own: never hand back a page from inside
    return sol.get("response", ""), final


def fetch_html(url: str) -> tuple[str, str]:
    try:
        return _fetch_plain(url)
    except ScrapeError as exc:
        if exc.blocked and config.FLARESOLVERR_URL:
            log.info("plain fetch blocked for %s; using FlareSolverr", url)
            return fetch_via_flaresolverr(url)
        raise


def _fetch_plain(url: str) -> tuple[str, str]:
    assert_public_url(url)
    try:
        with httpx.Client(headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"},
                          follow_redirects=False, timeout=httpx.Timeout(30, connect=10)) as client:
            for _ in range(6):  # follow redirects by hand so every hop is checked
                with client.stream("GET", url) as resp:
                    assert_public_peer(resp)
                    if resp.is_redirect and resp.next_request is not None:
                        url = str(resp.next_request.url)
                        assert_public_url(url)
                        continue
                    ctype = resp.headers.get("content-type", "")
                    if "html" not in ctype and "xml" not in ctype and resp.status_code < 400:
                        raise ScrapeError(f"that URL is not a web page ({ctype.split(';')[0] or 'unknown type'})")
                    body = _read_capped(resp, MAX_HTML)
                    resp._content = body  # so .text works below
                    break
            else:
                raise ScrapeError("too many redirects")
    except httpx.TimeoutException as exc:
        # slow/anti-bot origins (Williams-Sonoma) — let the FlareSolverr fallback take a run at it
        raise ScrapeError("the site did not respond in time", blocked=True) from exc
    except httpx.HTTPError as exc:
        raise ScrapeError(f"could not fetch the page: {exc.__class__.__name__}") from exc
    if resp.status_code in (401, 403, 429, 503):
        raise ScrapeError(f"the site refused the request (HTTP {resp.status_code}). Paywalled or bot-protected pages need the manual form.", blocked=True)
    if resp.status_code >= 400:
        raise ScrapeError(f"the page returned HTTP {resp.status_code}")
    ctype = resp.headers.get("content-type", "")
    if "html" not in ctype and "xml" not in ctype:
        raise ScrapeError(f"that URL is not a web page ({ctype.split(';')[0] or 'unknown type'})")
    return resp.text, str(resp.url)


def _find_recipe_nodes(data: Any) -> list[dict]:
    found: list[dict] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x.lower() == "recipe" for x in types):
                found.append(node)
            for key in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement", "hasPart"):
                if key in node:
                    walk(node[key])

    walk(data)
    return found


def jsonld_recipe(html: str, url: str) -> dict | None:
    try:
        import extruct
        data = extruct.extract(html, base_url=url, syntaxes=["json-ld"], uniform=True)
    except Exception as exc:
        log.info("extruct failed for %s: %s", url, exc)
        return None
    nodes = _find_recipe_nodes(data.get("json-ld", []))
    if not nodes:
        return None
    # prefer the node with the most ingredients
    nodes.sort(key=lambda n: len(n.get("recipeIngredient") or []), reverse=True)
    return nodes[0]


def _taglist(value) -> list[str]:
    """recipe-scrapers returns category/keywords as a string on most sites and a list on some."""
    if not value:
        return []
    items = value if isinstance(value, (list, tuple)) else re.split(r",", str(value))
    out, seen = [], set()
    for t in items:
        t = str(t).strip().lower()
        if t and t not in seen:
            seen.add(t); out.append(t)
    return out


def scrapers_recipe(html: str, url: str) -> dict | None:
    try:
        from recipe_scrapers import scrape_html
        s = scrape_html(html, org_url=url, supported_only=False)
    except Exception as exc:
        log.info("recipe-scrapers failed for %s: %s", url, exc)
        return None

    def get(name, default=None):
        try:
            v = getattr(s, name)()
            return v if v not in ("", [], None) else default
        except Exception:
            return default

    ingredients = get("ingredients", []) or []
    steps = get("instructions_list", []) or []
    if not ingredients and not steps:
        return None
    yield_text = clean_text(get("yields"))
    return {
        "source_url": clean_text(get("canonical_url") or url),
        "source_site": site_from_url(get("canonical_url") or url),
        "title": clean_text(get("title")) or "Untitled recipe",
        "description": clean_text(get("description")),
        "author": clean_text(get("author")),
        "image_source_url": clean_text(get("image")),
        "prep_min": get("prep_time"),
        "cook_min": get("cook_time"),
        "total_min": get("total_time"),
        "yield_text": yield_text,
        "servings": parse_servings(yield_text),
        "rating": get("ratings"),
        "rating_count": get("ratings_count"),
        "nutrition": get("nutrients"),
        "instructions": clean_steps([{"heading": None, "text": clean_text(t)} for t in steps if clean_text(t)]),
        "ingredients": [x for x in (normalize_ingredient_line(i) for i in ingredients) if x],
        "tags": [(t, "category") for t in _taglist(get("category"))] + [(t, "keyword") for t in _taglist(get("keywords"))],
        "cuisine": clean_text(get("cuisine")),
        "published_at": None,
        "needs_review": not ingredients or not steps,
    }


_STEP_CLASS = re.compile(r"(instruction|direction|method|procedure|preparation|step)s?\b", re.I)


def html_instructions_fallback(html: str) -> list[dict]:
    """Last resort for pages with no structured steps: the first block whose class says instructions/directions."""
    try:
        import lxml.html
        doc = lxml.html.fromstring(html)
    except Exception:
        return []
    for el in doc.iter("div", "section", "ol", "ul"):
        cls = " ".join(filter(None, [el.get("class"), el.get("id"), el.get("itemprop")]))
        if not cls or not _STEP_CLASS.search(cls):
            continue
        items = [clean_text(li.text_content()) for li in el.iter("li")]
        items = [t for t in items if t and len(t) > 15]
        if not items:
            items = [clean_text(pp.text_content()) for pp in el.iter("p")]
            items = [t for t in items if t and len(t) > 25]
        if not items:
            # bare text with <br>/newlines (Jetpack recipe blocks do this)
            inner = lxml.html.tostring(el, encoding="unicode")
            parts = re.split(r"<br\s*/?>|</p>|\n\s*\n|</div>", inner, flags=re.I)
            items = [t for t in (clean_text(x) for x in parts) if t and len(t) > 25]
        if items:
            return [{"heading": None, "text": t} for t in items]
    return []


def html_author_fallback(html: str) -> str | None:
    m = re.search(r'<meta[^>]+(?:name|property)=["\'](?:author|article:author)["\'][^>]+content=["\']([^"\']+)', html, re.I)
    if m:
        return clean_text(m.group(1))
    m = re.search(r'rel=["\']author["\'][^>]*>([^<]{2,60})<', html, re.I)
    return clean_text(m.group(1)) if m else None


def scrape_url(url: str) -> tuple[dict, list[str]]:
    """Returns (normalised recipe, warnings). Raises ScrapeError when nothing usable was found."""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    html, final_url = fetch_html(url)
    warnings: list[str] = []
    node = jsonld_recipe(html, final_url)
    data = None
    if node:
        data = normalize_jsonld(node, source_url=final_url)
        if not data["ingredients"]:
            warnings.append("structured data had no ingredients; trying the site parser")
            data = None
        elif not data["instructions"] or not data.get("author"):
            # Old posts often publish ingredients in JSON-LD but keep the method in the article body;
            # recipe-scrapers' site parsers usually recover it.
            alt = scrapers_recipe(html, final_url)
            if alt:
                if not data["instructions"] and alt["instructions"]:
                    data["instructions"] = alt["instructions"]
                    data["needs_review"] = not data["ingredients"]
                for k in ("author", "image_source_url", "total_min", "description"):
                    if not data.get(k) and alt.get(k):
                        data[k] = alt[k]
    if data is None:
        data = scrapers_recipe(html, final_url)
    if data is None and config.FLARESOLVERR_URL:
        log.info("no recipe in plain HTML for %s; retrying via FlareSolverr", url)
        html, final_url = fetch_via_flaresolverr(url)
        node = jsonld_recipe(html, final_url)
        data = normalize_jsonld(node, source_url=final_url) if node else scrapers_recipe(html, final_url)
    if data is None:
        raise ScrapeError("no recipe found on that page. If it is behind a login or paywall, use the manual form.")
    if not data["instructions"]:
        data["instructions"] = clean_steps(html_instructions_fallback(html))
        if data["instructions"]:
            data["needs_review"] = not data["ingredients"]
    if not data.get("author"):
        data["author"] = html_author_fallback(html)
    if not data.get("image_source_url"):
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html, re.I) or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', html, re.I)
        if m:
            data["image_source_url"] = m.group(1)
    if not data.get("image_source_url"):
        warnings.append("no photo found; you can add one after saving")
    if not data["instructions"]:
        warnings.append("no steps found")
    data["source_url"] = data.get("source_url") or final_url
    data["source_site"] = data.get("source_site") or site_from_url(final_url)
    return data, warnings
