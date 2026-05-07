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
    # Per-kind handlers will be added in subsequent tasks; until then any
    # edit kind we receive is unknown.
    raise NotImplementedError(f"Unknown edit kind: {kind}")
