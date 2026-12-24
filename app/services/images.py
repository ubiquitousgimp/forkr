"""Download a recipe photo and store original + card/thumb WebP renditions under the data dir."""
from __future__ import annotations

import io
import logging
import shutil
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from .. import config

Image.MAX_IMAGE_PIXELS = 40_000_000  # ~6300x6300; anything bigger is a decompression bomb for our purposes
MAX_IMAGE_BYTES = 20 * 1024 * 1024

# Photos come from web pages and phones: only the formats those really use are decoded, so a hostile file
# cannot reach one of Pillow's many rarely-used decoders. (MPO is what some phone cameras call their JPEGs.)
Image.init()
_FORMATS = [f for f in ("JPEG", "MPO", "PNG", "WEBP", "GIF", "AVIF") if f in Image.OPEN]

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
MIN_PX = 200
CARD_W = 1200
THUMB_W = 400
_client: httpx.Client | None = None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"}, follow_redirects=False, timeout=30)
    return _client


def recipe_dir(recipe_id: int) -> Path:
    return config.IMAGES_DIR / str(recipe_id)


def store_bytes(recipe_id: int, data: bytes) -> str:
    """Write original + renditions. Returns the relative image_path ('<id>/card.webp'). Raises on bad image."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    img = Image.open(io.BytesIO(data), formats=_FORMATS)
    if img.width * img.height > Image.MAX_IMAGE_PIXELS:
        raise ValueError(f"image dimensions too large: {img.size}")
    img.draft("RGB", (CARD_W * 2, CARD_W * 2))  # cheap JPEG downscale on decode
    img.load()
    fmt = (img.format or "jpeg").lower()
    if min(img.size) < MIN_PX:
        raise ValueError(f"image too small: {img.size}")
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    d = recipe_dir(recipe_id)
    d.mkdir(parents=True, exist_ok=True)
    ext = {"jpeg": "jpg", "png": "png", "webp": "webp", "gif": "gif"}.get(fmt, fmt)
    for old in d.glob("original.*"):
        old.unlink()
    (d / f"original.{ext}").write_bytes(data)
    for name, width in (("card", CARD_W), ("thumb", THUMB_W)):
        copy = img.copy()
        if copy.width > width:
            copy = copy.resize((width, round(copy.height * width / copy.width)), Image.LANCZOS)
        tmp = d / f".{name}.webp.tmp"
        copy.save(tmp, "WEBP", quality=82 if name == "card" else 78, method=4)
        tmp.replace(d / f"{name}.webp")
    return f"{recipe_id}/card.webp"


def fetch_and_store(recipe_id: int, url: str) -> str:
    from .scrape import ScrapeError, _read_capped, assert_public_peer, assert_public_url
    try:
        for _ in range(6):  # follow redirects by hand so every hop is checked before it is requested
            assert_public_url(url)
            with _http().stream("GET", url) as resp:
                assert_public_peer(resp)
                if resp.is_redirect and resp.next_request is not None:
                    url = str(resp.next_request.url)
                    continue
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "")
                if not ctype.startswith("image/") and not url.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    raise ValueError(f"not an image: {ctype}")
                data = _read_capped(resp, MAX_IMAGE_BYTES)
                break
        else:
            raise ValueError("too many redirects")
    except ScrapeError as exc:
        raise ValueError(str(exc))
    return store_bytes(recipe_id, data)


def remove(recipe_id: int) -> None:
    shutil.rmtree(recipe_dir(recipe_id), ignore_errors=True)
