"""One-page (or two if long) printable recipe card, built with reportlab from the database record."""
from __future__ import annotations

import io
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from .. import config


def _minutes(m: int | None) -> str | None:
    if not m:
        return None
    h, r = divmod(m, 60)
    return f"{h} h {r} min" if h and r else f"{h} h" if h else f"{m} min"


def _banner(recipe_id: int) -> io.BytesIO | None:
    """Card photo cropped to a 2.2:1 banner, or None when the recipe has no photo."""
    from PIL import Image
    p = config.IMAGES_DIR / str(recipe_id) / "card.webp"
    if not p.exists():
        return None
    im = Image.open(p).convert("RGB")
    w, h = im.size
    bh = int(w / 2.2)
    if bh <= h:
        top = (h - bh) // 2
        im = im.crop((0, top, w, top + bh))
    else:  # portrait-ish photo: crop width instead
        bw = int(h * 2.2)
        left = (w - bw) // 2
        im = im.crop((left, 0, left + bw, h))
    im.thumbnail((2200, 1000))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    buf.seek(0)
    return buf


def build(recipe: dict, servings: int | None = None) -> bytes:
    """recipe: the dict from services.recipes.get_recipe (with ingredients/instructions/extras/notes)."""
    ink, accent, muted, rule = colors.HexColor("#1c1a17"), colors.HexColor("#b4451f"), colors.HexColor("#6b655c"), colors.HexColor("#e8e1d6")
    H1 = ParagraphStyle("h1", fontName="Times-Bold", fontSize=25, leading=29, textColor=ink, spaceAfter=2)
    SUB = ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, leading=13, textColor=muted, spaceAfter=8)
    H2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=accent, spaceBefore=4, spaceAfter=5)
    BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9.6, leading=13.5, textColor=ink, alignment=TA_LEFT)
    ING = ParagraphStyle("ing", parent=BODY, fontSize=9.2, leading=12.5, leftIndent=9, firstLineIndent=-9, spaceAfter=1.5)
    STEP = ParagraphStyle("step", parent=BODY, leftIndent=18, firstLineIndent=-18, spaceAfter=6)
    HEAD = ParagraphStyle("head", parent=BODY, fontName="Helvetica-Bold", fontSize=9.2, textColor=accent, spaceBefore=4, spaceAfter=2)
    NOTE = ParagraphStyle("note", parent=BODY, fontSize=8.6, leading=11.5, textColor=muted)
    INTRO = ParagraphStyle("intro", parent=BODY, fontName="Times-Italic", fontSize=10.5, leading=14, spaceAfter=8)

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=letter, leftMargin=0.7 * inch, rightMargin=0.7 * inch, topMargin=0.55 * inch, bottomMargin=0.6 * inch,
                            title=recipe["title"], author=recipe.get("author") or config.APP_NAME)
    W = letter[0] - 1.4 * inch
    story = []
    banner = _banner(recipe["id"])
    if banner:
        story += [RLImage(banner, width=W, height=W / 2.2), Spacer(1, 12)]
    story.append(Paragraph(escape(recipe["title"]), H1))
    meta = []
    if recipe.get("author"):
        meta.append(escape(recipe["author"]))
    if recipe.get("source_site"):
        meta.append(escape(recipe["source_site"]))
    yield_text = recipe.get("yield_text")
    base = recipe.get("servings")
    factor = 1.0
    if servings and base and servings != base:
        factor = servings / base
        meta.append(f"Scaled to {servings} servings (from {escape(str(yield_text or base))})")
    elif yield_text:
        meta.append(escape(yield_text))
    t = _minutes(recipe.get("total_min"))
    if t:
        meta.append(t)
    if meta:
        story.append(Paragraph(" &nbsp;·&nbsp; ".join(meta), SUB))
    if recipe.get("description"):
        story.append(Paragraph(escape(recipe["description"]), INTRO))

    from ..services.grocery import _fmt
    def line(ing: dict) -> str:
        if factor == 1.0 or ing.get("qty") is None:
            return escape(ing["raw_text"])
        q = _fmt(ing["qty"] * factor) + (f"–{_fmt(ing['qty_max'] * factor)}" if ing.get("qty_max") else "")
        parts = [q, ing.get("unit") or "", ing.get("size") or "", ing.get("item") or ""]
        s = " ".join(p for p in parts if p)
        if ing.get("prep"):
            s += ", " + ing["prep"]
        return escape(s)

    ings = [Paragraph("Ingredients", H2)] + [Paragraph("• " + line(i), ING) for i in recipe["ingredients"]]
    if recipe.get("extras"):
        ings += [Paragraph("Also", H2)] + [Paragraph("• " + line(x), ING) for x in recipe["extras"]]
    steps = [Paragraph("Method", H2)]
    for n, s in enumerate(recipe["instructions"], 1):
        if s.get("heading"):
            steps.append(Paragraph(escape(s["heading"]), HEAD))
        steps.append(Paragraph(f"<b>{n}.</b>&nbsp; {escape(s['text'])}", STEP))
    notes = [n for n in recipe.get("notes", []) if n.get("body")]
    if notes:
        steps += [Spacer(1, 4), Paragraph("Notes", H2)]
        for n in notes:
            who = f" <i>({escape(n['user_name'])})</i>" if n.get("user_name") else ""
            steps.append(Paragraph("• " + escape(n["body"]) + who, NOTE))
    # Two columns when it fits on the first page; otherwise stack (ingredients, then method) so the
    # content flows across pages instead of a single unsplittable table jumping to page 2.
    col = Table([[ings, steps]], colWidths=[W * 0.34, W * 0.66])
    col.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (0, 0), 14),
                             ("RIGHTPADDING", (1, 0), (1, 0), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                             ("LINEAFTER", (0, 0), (0, 0), 0.6, rule)]))
    used = sum(f.wrap(W, 10_000)[1] + getattr(f, "spaceAfter", 0) for f in story if hasattr(f, "wrap"))
    avail = letter[1] - 1.15 * inch - used - 6
    if col.wrap(W, 10_000)[1] <= avail:
        story.append(col)
    else:
        story += ings + [Spacer(1, 8)] + steps
    doc.build(story)
    return out.getvalue()


def filename(title: str) -> str:
    safe = re.sub(r"[^\w\s&'-]", "", title).strip() or "recipe"
    return f"{safe}.pdf"
