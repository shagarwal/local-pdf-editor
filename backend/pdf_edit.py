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

import math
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
    if kind == "shape":
        _apply_shape(page, edit)
        return
    if kind == "image":
        _apply_image(page, edit)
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


def _apply_shape(page: fitz.Page, edit: dict[str, Any]) -> None:
    """
    Draw one of the seven supported geometric shapes onto `page`.

    Edit dict shape:
        shape:            "rectangle" | "ellipse" | "rounded_rect"
                          | "line" | "arrow" | "triangle" | "star"
        rect:             [x, y, w, h] in scene-pixel space (the bounding box)
        stroke_color:     [r, g, b]
        stroke_width_pt:  float
        fill_color:       [r, g, b] or None  (None = unfilled outline only)
    """
    rect = _scene_to_pdf_rect(edit["rect"])
    stroke = tuple(edit["stroke_color"])
    fill = tuple(edit["fill_color"]) if edit.get("fill_color") else None
    width = float(edit["stroke_width_pt"])
    kind = edit["shape"]

    if kind == "rectangle":
        page.draw_rect(rect, color=stroke, fill=fill, width=width)
    elif kind == "ellipse":
        page.draw_oval(rect, color=stroke, fill=fill, width=width)
    elif kind == "rounded_rect":
        # PyMuPDF's `radius=` expects a *fraction* (0 < v <= 0.5) of the
        # shorter side, NOT an absolute point value — passing 11.25pt raises
        # `ValueError: bad radius value`. 0.15 → corners are 15% of the
        # shorter side, which matches the intent in the plan.
        page.draw_rect(rect, color=stroke, fill=fill, width=width, radius=0.15)
    elif kind == "line":
        # A straight diagonal from the rect's top-left to its bottom-right.
        page.draw_line(
            fitz.Point(rect.x0, rect.y0),
            fitz.Point(rect.x1, rect.y1),
            color=stroke, width=width,
        )
    elif kind == "arrow":
        # Shaft (tl → br) plus a small filled triangle for the head at br.
        p0 = fitz.Point(rect.x0, rect.y0)
        p1 = fitz.Point(rect.x1, rect.y1)
        page.draw_line(p0, p1, color=stroke, width=width)
        # Head geometry: rotate two points back from p1 along the shaft angle.
        ang = math.atan2(p1.y - p0.y, p1.x - p0.x)
        head_len = max(8.0, width * 4)
        spread = math.radians(25)
        a = fitz.Point(
            p1.x - head_len * math.cos(ang - spread),
            p1.y - head_len * math.sin(ang - spread),
        )
        b = fitz.Point(
            p1.x - head_len * math.cos(ang + spread),
            p1.y - head_len * math.sin(ang + spread),
        )
        page.draw_polyline(
            [p1, a, b, p1],
            color=stroke, fill=stroke, width=width, closePath=True,
        )
    elif kind == "triangle":
        # Apex top-centre, base on the rect's bottom edge.
        apex = fitz.Point((rect.x0 + rect.x1) / 2, rect.y0)
        bl = fitz.Point(rect.x0, rect.y1)
        br = fitz.Point(rect.x1, rect.y1)
        page.draw_polyline(
            [apex, bl, br, apex],
            color=stroke, fill=fill, width=width, closePath=True,
        )
    elif kind == "star":
        # 5-pointed star inscribed in the rect: alternate outer/inner radius
        # at 36° increments, starting straight up (-π/2).
        cx, cy = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
        r_outer = min(rect.width, rect.height) / 2
        r_inner = r_outer * 0.45
        pts: list[fitz.Point] = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r = r_outer if i % 2 == 0 else r_inner
            pts.append(fitz.Point(cx + r * math.cos(angle),
                                   cy + r * math.sin(angle)))
        pts.append(pts[0])
        page.draw_polyline(
            pts, color=stroke, fill=fill, width=width, closePath=True,
        )
    else:
        raise ValueError(f"Unknown shape kind: {kind}")


def _apply_image(page: fitz.Page, edit: dict[str, Any]) -> None:
    """
    Insert a raster image onto `page`.

    Edit dict shape:
        rect:          [x, y, w, h]   in scene-pixel space
        image_bytes:   bytes          encoded image (PNG/JPEG/etc.)
        rotation_deg:  float          rotation about the rect's centre
                                      (optional, defaults to 0)

    Image data is passed via `stream=` rather than a file path so the save
    is independent of the original image file's location at save time —
    important for cross-page paste once the UI clipboard is wired up.
    """
    rect = _scene_to_pdf_rect(edit["rect"])
    rotation = float(edit.get("rotation_deg", 0.0)) % 360

    # PyMuPDF's `insert_image(rotate=...)` only accepts multiples of 90.
    # For cardinal angles, hand the rotation to PyMuPDF so the image stays
    # losslessly encoded. For everything else, pre-rotate the bitmap with
    # Pillow and grow the destination rect to fit the rotated bounds —
    # otherwise the rotated image would be squashed into the original rect.
    if rotation % 90 == 0:
        page.insert_image(rect, stream=edit["image_bytes"], rotate=int(rotation))
        return

    import io
    import math

    from PIL import Image

    src = Image.open(io.BytesIO(edit["image_bytes"]))
    if src.mode != "RGBA":
        src = src.convert("RGBA")
    # Pillow rotates counter-clockwise; PyMuPDF's `rotate=` is clockwise.
    # Match the PyMuPDF convention so the UI doesn't have to know which is
    # which. expand=True grows the canvas so corners aren't clipped.
    rotated = src.rotate(-rotation, expand=True, resample=Image.BICUBIC)

    buf = io.BytesIO()
    rotated.save(buf, format="PNG")
    rotated_bytes = buf.getvalue()

    # Grow the destination rect around its centre to fit the rotated bbox.
    # New dims = |w·cos θ| + |h·sin θ|, |w·sin θ| + |h·cos θ| (in PDF points).
    theta = math.radians(rotation)
    cos_t, sin_t = abs(math.cos(theta)), abs(math.sin(theta))
    new_w = rect.width * cos_t + rect.height * sin_t
    new_h = rect.width * sin_t + rect.height * cos_t
    cx, cy = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
    grown = fitz.Rect(cx - new_w / 2, cy - new_h / 2,
                      cx + new_w / 2, cy + new_h / 2)
    page.insert_image(grown, stream=rotated_bytes)
