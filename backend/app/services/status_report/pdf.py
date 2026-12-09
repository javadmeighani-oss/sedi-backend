"""R-110 am.1 / R-148: the PDF file of a status report (or of one programme), made on the server from the SAME report data the app already shows.

The app lets the user review and remove lines first; the ids of the removed lines come back with the request and are left out here. The file is only
handed back to the user - Sedi never sends it anywhere. Persian / Arabic text is shaped (arabic-reshaper) and put in display order (python-bidi);
the fonts are the licensed ones the app already bundles (R-041: Vazirmatn fa, IBM Plex Sans Arabic ar, IBM Plex Sans en - SIL OFL, files in assets/fonts).
Nothing here reads the database or writes anything: ``render`` takes the report dict.
"""
from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from backend.app import sedi_copy, typography

logger = logging.getLogger(__name__)

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_FAMILY = {
    "fa": ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf"),
    "ar": ("IBMPlexSansArabic-Regular.ttf", "IBMPlexSansArabic-Bold.ttf"),
    "en": ("IBMPlexSans-Regular.ttf", "IBMPlexSans-Bold.ttf"),
}
_RTL = ("fa", "ar")
_registered: dict[str, tuple[str, str]] = {}
_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

PAGE_W, PAGE_H = 595.27, 841.89  # A4 in points
MARGIN = 54.0
BODY, HEAD, TITLE, SMALL = 11.0, 13.5, 19.0, 8.5
LEADING = 1.65
INK = (0.13, 0.15, 0.10)
ACCENT = (0.28, 0.33, 0.12)  # the pistachio-dark of the app
MUTED = (0.42, 0.45, 0.38)


def _fonts(lang: str) -> tuple[str, str]:
    """Register (once) and return the regular / bold font names of the language."""
    if lang in _registered:
        return _registered[lang]
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular, bold = _FAMILY[lang]
    names = (f"Sedi-{lang}-R", f"Sedi-{lang}-B")
    pdfmetrics.registerFont(TTFont(names[0], str(FONT_DIR / regular)))
    pdfmetrics.registerFont(TTFont(names[1], str(FONT_DIR / bold)))
    _registered[lang] = names
    return names


_reshaper: Any = None


def shape(text: str, lang: str) -> str:
    """The text as it is DRAWN: Arabic-script text joined and in visual order; Latin text is left as it is."""
    if lang not in _RTL or not text:
        return text
    global _reshaper
    import arabic_reshaper
    from bidi.algorithm import get_display

    if _reshaper is None:
        _reshaper = arabic_reshaper.ArabicReshaper()
    return get_display(_reshaper.reshape(text))


def _lang(language: Optional[str]) -> str:
    raw = str(language or "").strip().lower()
    for code in ("fa", "ar", "en"):
        if raw.startswith(code):
            return code
    return "fa"


def _wrap(text: str, lang: str, font: str, size: float, width: float) -> list[str]:
    """Greedy word wrap in LOGICAL order (each line is shaped when it is drawn); a single over-long word is kept whole."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    lines: list[str] = []
    current: list[str] = []
    for word in text.split():
        trial = " ".join(current + [word])
        if current and stringWidth(shape(trial, lang), font, size) > width:
            lines.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        lines.append(" ".join(current))
    return lines or [""]


def _visible(report: dict, exclude: Iterable[str]) -> list[dict]:
    """The sections that still have lines after the user removed some (a section left without lines is dropped)."""
    gone = {str(x) for x in exclude or ()}
    out = []
    for section in report.get("sections") or []:
        lines = [ln for ln in section.get("lines") or [] if str(ln.get("id")) not in gone and str(ln.get("text") or "").strip()]
        if lines:
            out.append({"key": section.get("key"), "title": section.get("title") or "", "lines": lines})
    return out


def render(report: dict, *, exclude: Iterable[str] = ()) -> bytes:
    """The PDF bytes of a report built by ``builder.build_status_report`` / ``programme_report.build``. Raises on a missing font or library
    (the router turns that into an honest error; nothing is half-written)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lang = _lang(report.get("language"))
    regular, bold = _fonts(lang)
    rtl = lang in _RTL
    sections = _visible(report, exclude)
    day = str(report.get("generated_on") or "")
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1, pageCompression=1)
    title = str(report.get("title") or "")
    pdf.setTitle(title or "Sedi")
    pdf.setAuthor("Sedi")
    pdf.setSubject(sedi_copy.t("report.note", lang))
    width = PAGE_W - 2 * MARGIN
    state = {"y": PAGE_H - MARGIN, "page": 1}

    def digits(text: str) -> str:
        if not text:
            return text
        if rtl:  # a «2026-12-08» date would be shown in reverse order inside Arabic-script text; a slash keeps its three parts in reading order
            text = _DATE.sub(r"\1/\2/\3", text)
        return typography.normalize(text, lang, paragraphs=False)

    def draw(text: str, font: str, size: float, color: tuple, *, y: float) -> None:
        pdf.setFont(font, size)
        pdf.setFillColorRGB(*color)
        shaped = shape(text, lang)
        if rtl:
            pdf.drawRightString(PAGE_W - MARGIN, y, shaped)
        else:
            pdf.drawString(MARGIN, y, shaped)

    def footer() -> None:
        pdf.setStrokeColorRGB(0.82, 0.85, 0.76)
        pdf.setLineWidth(0.5)
        pdf.line(MARGIN, MARGIN - 8, PAGE_W - MARGIN, MARGIN - 8)
        draw(digits(sedi_copy.t("report.pdf.page", lang, n=state["page"])), regular, SMALL, MUTED, y=MARGIN - 22)
        label = digits(sedi_copy.t("report.pdf.generated", lang, day=day)) if day else ""
        if label:
            pdf.setFont(regular, SMALL)
            pdf.setFillColorRGB(*MUTED)
            shaped = shape(label, lang)
            if rtl:
                pdf.drawString(MARGIN, MARGIN - 22, shaped)
            else:
                pdf.drawRightString(PAGE_W - MARGIN, MARGIN - 22, shaped)

    def need(height: float) -> None:
        if state["y"] - height < MARGIN + 6:
            footer()
            pdf.showPage()
            state["page"] += 1
            state["y"] = PAGE_H - MARGIN

    def paragraph(text: str, font: str, size: float, color: tuple, *, bullet: bool = False, gap: float = 0.0) -> None:
        text = digits(text)
        if bullet:
            text = "• " + text
        step = size * LEADING
        for line in _wrap(text, lang, font, size, width):
            need(step)
            state["y"] -= step
            draw(line, font, size, color, y=state["y"])
        state["y"] -= gap

    paragraph(title, bold, TITLE, ACCENT, gap=6)
    for section in sections:
        need(HEAD * LEADING * 2 + BODY * LEADING)  # a heading is never left alone at the bottom of a page
        state["y"] -= 8
        paragraph(str(section["title"]), bold, HEAD, ACCENT, gap=1)
        pdf.setStrokeColorRGB(0.82, 0.85, 0.76)
        pdf.setLineWidth(0.6)
        pdf.line(MARGIN, state["y"] + 1, PAGE_W - MARGIN, state["y"] + 1)
        state["y"] -= 3
        for line in section["lines"]:
            paragraph(str(line["text"]), regular, BODY, INK, bullet=True, gap=2)
    note = str(report.get("note") or "")
    if note:
        state["y"] -= 10
        paragraph(note, regular, SMALL + 1, MUTED)
    footer()
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
