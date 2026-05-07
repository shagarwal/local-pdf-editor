"""
Pure flatten-edits-onto-a-PDF backend. No Qt imports.

`apply_edits` opens `source_path` with PyMuPDF, walks each page, applies
the per-page edit list (text / stroke / shape / image dicts), and writes
the result to `output_path`.

Coordinate convention: edits store positions in scene-pixel space at the
canvas DPI declared by the caller (see `SCENE_TO_PDF`). PyMuPDF's
top-left-origin matches the scene's top-left, so only a uniform scale is
applied — no Y-flip.

This module is intentionally pure: it imports only `fitz` (PyMuPDF) and
takes plain Python dicts as input. Any UI layer (Qt) is responsible for
serialising its in-memory items into the dict shape documented per
edit-kind handler below.
"""
from __future__ import annotations

from typing import Any

import fitz


# ── Coordinate-space constants ──────────────────────────────────────────────
# The EditView lays out the scene at SCENE_DPI. Edit dicts therefore carry
# pixel coordinates at that DPI; the backend converts to PDF points
# (PDF_DPI = 72) by multiplying by SCENE_TO_PDF.
SCENE_DPI = 144.0
PDF_DPI = 72.0
SCENE_TO_PDF = PDF_DPI / SCENE_DPI  # = 0.5


def apply_edits(
    source_path: str,
    edits_by_page: dict[int, list[dict[str, Any]]],
    output_path: str,
) -> None:
    """
    Apply the per-page edits to `source_path` and save to `output_path`.

    `edits_by_page` maps a 0-based page index to a list of edit dicts.
    Pages that are missing from the dict (or whose list is empty) are
    written through unchanged. Each edit dict is dispatched on its
    `"kind"` field; unknown kinds raise `NotImplementedError`.
    """
    doc = fitz.open(source_path)
    try:
        for page_idx, edits in edits_by_page.items():
            if not edits:
                continue
            page = doc[page_idx]
            for edit in edits:
                _apply_one(page, edit)
        doc.save(output_path)
    finally:
        doc.close()


def _apply_one(page: fitz.Page, edit: dict[str, Any]) -> None:
    """Dispatch a single edit dict to its per-kind handler."""
    kind = edit["kind"]
    if kind == "text":
        _apply_text(page, edit)
        return
    if kind == "stroke":
        _apply_stroke(page, edit)
        return
    raise NotImplementedError(f"Unknown edit kind: {kind}")


def _scene_to_pdf_rect(rect: list[float]) -> fitz.Rect:
    """Convert a scene-pixel `[x, y, w, h]` to a PDF-points `fitz.Rect`."""
    x, y, w, h = rect
    s = SCENE_TO_PDF
    # Top-left origin in both spaces, so just a uniform scale.
    return fitz.Rect(x * s, y * s, (x + w) * s, (y + h) * s)


def _apply_text(page: fitz.Page, edit: dict[str, Any]) -> None:
    """
    Insert a text box onto `page`.

    Edit dict shape:
        rect:          [x, y, w, h]  in scene-pixel space
        text:          str
        font_path:     str  — filesystem path to a .ttf/.otf file
        font_name:     str  — internal name PyMuPDF will register the font under
        font_size_pt:  float
        color:         [r, g, b] floats in 0..1 (optional, defaults to black)

    PyMuPDF embeds (and subsets) the font automatically when `fontfile=` is
    provided. The same `fontname` may be reused across pages without
    re-embedding.
    """
    rect = _scene_to_pdf_rect(edit["rect"])
    color = tuple(edit.get("color", [0, 0, 0]))
    page.insert_textbox(
        rect,
        edit["text"],
        fontsize=float(edit["font_size_pt"]),
        fontname=edit["font_name"],
        fontfile=edit["font_path"],
        color=color,
    )


def _apply_stroke(page: fitz.Page, edit: dict[str, Any]) -> None:
    """
    Draw a freehand polyline onto `page`.

    Edit dict shape:
        points:    list[[x, y], ...]   in scene-pixel space
        color:     [r, g, b]           floats in 0..1
        width_pt:  float               stroke width in PDF points

    `lineCap=1` / `lineJoin=1` give rounded caps + joins so the stroke
    matches the canvas preview's pen-tool aesthetic.
    """
    s = SCENE_TO_PDF
    pts = [fitz.Point(x * s, y * s) for x, y in edit["points"]]
    page.draw_polyline(
        pts,
        color=tuple(edit["color"]),
        width=float(edit["width_pt"]),
        lineCap=1,   # round
        lineJoin=1,  # round
    )
