# Edit PDF Tool Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a fifth Folio tool, "Edit PDF", that lets users add text, freehand pen strokes, 7 shape kinds, and images to any page of a PDF — written as native PDF objects, with full undo/redo and same-page/cross-page copy/paste.

**Architecture:** New `EditView` (PySide6, three-column layout: thumbnail rail | `QGraphicsView` canvas | tool palette) backed by a per-page list of `EditableItem` subclasses. A new pure backend module `backend/pdf_edit.py` flattens those items into a saved PDF via PyMuPDF (`insert_textbox`, `draw_*`, `insert_image`). Single global undo stack with command pattern; internal app clipboard for copy/paste.

**Tech Stack:** PySide6 (QGraphicsView, QGraphicsScene, custom QGraphicsItem subclasses, QShortcut, QFontDatabase), PyMuPDF (`fitz`), pypdf (verification only), Pillow (image bytes).

**Reference:** `docs/plans/2026-05-06-pdf-edit-tool-design.md`

---

## Phase 0 — Scaffolding (sidebar + empty view + bundled fonts)

Goal: a clickable "Edit" tool in the sidebar that opens an empty placeholder view. Nothing functional yet, but everything wired so subsequent phases can plug straight in.

### Task 0.1 — Add the "edit" icon

**Files:**
- Modify: `ui/icons.py`

**Step 1:** Open `ui/icons.py` and find the existing icon dictionary (likely a dict of `name → SVG path string`). Add an entry `"edit"` with a pencil SVG path. Use this 24×24 outline pencil:

```python
"edit": (
    "M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25z "
    "M20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 "
    "3.75 3.75 1.83-1.83z"
),
```

**Step 2:** Run the app to make sure no import error.

```bash
python main.py
```

Expected: app launches normally. (Icon won't be visible yet — no sidebar entry.)

**Step 3:** Commit.

```bash
git add ui/icons.py
git commit -m "icons: add pencil glyph for the upcoming Edit tool"
```

---

### Task 0.2 — Register the "edit" tool in the sidebar and shell

**Files:**
- Modify: `ui/sidebar.py` (the `TOOLS` tuple, ~line 64)
- Modify: `ui/shell.py` (the `_TOOL_IDS` tuple ~line 44; the `_register_views` specs ~line 143)

**Step 1:** In `ui/sidebar.py`, append `("edit", "Edit PDF", "edit")` to the `TOOLS` tuple.

**Step 2:** In `ui/shell.py`, append `"edit"` to `_TOOL_IDS`. In `_register_views`, add a fifth entry:

```python
specs = (
    ("extract", "Extract", ExtractView),
    ("combine", "Combine", CombineView),
    ("custom",  "Custom",  CustomView),
    ("convert", "Convert", ConvertView),
    ("edit",    "Edit",    EditView),
)
```

…and add `from .views.edit import EditView` at the top of `_register_views`.

**Step 3:** Create a one-line stub view at `ui/views/edit.py` so the import resolves:

```python
"""Edit PDF tool — Phase 0 stub."""
from PySide6.QtWidgets import QLabel
class EditView(QLabel):
    def __init__(self):
        super().__init__("Edit PDF — coming")
```

**Step 4:** Run the app.

```bash
python main.py
```

Expected: sidebar shows 5 tools including "Edit PDF" with the pencil icon. Clicking it shows the placeholder text. The other 4 tools still work.

**Step 5:** Commit.

```bash
git add ui/sidebar.py ui/shell.py ui/views/edit.py
git commit -m "edit: register fifth tool in sidebar + shell with stub view"
```

---

### Task 0.3 — Bundle the new font families

**Files:**
- Create: `resources/fonts/edit/` directory
- Add: 6 family files (TTF or OTF, OFL-licensed)

**Step 1:** Create `resources/fonts/edit/`.

**Step 2:** Download these OFL/free fonts and place them in the directory (use lowercase-hyphenated filenames):

- TeX Gyre Heros — `texgyreheros-regular.otf`, `texgyreheros-bold.otf`, `texgyreheros-italic.otf`
- TeX Gyre Termes — `texgyretermes-regular.otf`, `texgyretermes-bold.otf`, `texgyretermes-italic.otf`
- TeX Gyre Cursor — `texgyrecursor-regular.otf`, `texgyrecursor-bold.otf`
- Inter, Instrument Serif, JetBrains Mono — **symlink or copy** from existing `resources/fonts/` (avoid duplicating bytes; prefer relative-path symlinks where supported, otherwise copy and live with the size).

**Step 3:** Confirm the OFL license file for each new family lives alongside its TTFs — match the existing `resources/fonts/` layout.

**Step 4:** Verify the existing PyInstaller spec already collects this directory recursively. Open `PDF Editor.spec` and confirm:

```python
datas += [('resources/fonts', 'resources/fonts')]
```

…is present. (It is — no spec change needed.)

**Step 5:** Commit.

```bash
git add resources/fonts/edit/
git commit -m "fonts: bundle Helvetica/Times/Courier-equivalent families for Edit tool text input"
```

---

## Phase 1 — Backend `apply_edits` (TDD)

Goal: complete `backend/pdf_edit.apply_edits` with passing smoke tests, fully decoupled from the UI. Every UI-driven edit will eventually serialise into the dict format defined here.

### Task 1.1 — Create the smoke-test scaffold

**Files:**
- Create: `backend/_edit_smoke_test.py`

**Step 1:** Create the file with the same boilerplate as `backend/_smoke_test.py`:

```python
"""
End-to-end smoke tests for `backend.pdf_edit`.

Run directly:  python backend/_edit_smoke_test.py
"""
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz
from pypdf import PdfReader
from PIL import Image

from backend import pdf_edit


def _make_blank_pdf(path: str, n_pages: int = 1, w: float = 595, h: float = 842) -> None:
    doc = fitz.open()
    for _ in range(n_pages):
        doc.new_page(width=w, height=h)
    doc.save(path)
    doc.close()


def main() -> None:
    # Tests will be added in subsequent tasks.
    print("ALL EDIT SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
```

**Step 2:** Run it to confirm the import scaffold works.

```bash
python backend/_edit_smoke_test.py
```

Expected: prints `ALL EDIT SMOKE TESTS PASSED`. Will fail importing `backend.pdf_edit` — that's the next task.

**Step 3:** Commit.

```bash
git add backend/_edit_smoke_test.py
git commit -m "test: scaffold smoke-test file for backend.pdf_edit"
```

---

### Task 1.2 — Empty `apply_edits` + "no edits" test

**Files:**
- Create: `backend/pdf_edit.py`
- Modify: `backend/_edit_smoke_test.py`

**Step 1 (test first):** Add the test inside `main()`:

```python
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src = tmp / "src.pdf"
    out = tmp / "out.pdf"
    _make_blank_pdf(str(src), n_pages=2)

    # 1. Empty edit dict — output is a valid 2-page PDF.
    pdf_edit.apply_edits(str(src), {}, str(out))
    assert out.exists(), "no-edits: output not created"
    assert len(PdfReader(str(out)).pages) == 2, "no-edits: page count drifted"
```

**Step 2:** Run the test.

```bash
python backend/_edit_smoke_test.py
```

Expected: `ImportError: No module named 'backend.pdf_edit'`.

**Step 3:** Create `backend/pdf_edit.py`:

```python
"""
Pure flatten-edits-onto-a-PDF backend. No Qt imports.

`apply_edits` opens `source_path` with PyMuPDF, walks each page, applies
the per-page edit list (text / stroke / shape / image dicts), and writes
the result to `output_path`.

Coordinate convention: edits store positions in scene-pixel space at the
canvas DPI declared by the caller (see `_scene_to_pdf`). PyMuPDF's
top-left-origin matches the scene's top-left, so only a uniform scale is
applied — no Y-flip.
"""
from __future__ import annotations

from typing import Any

import fitz

# DPI the EditView renders at when laying out the scene. Any edit dict's
# coordinates are pixels-at-this-DPI; we convert to PDF points by scaling.
SCENE_DPI = 144.0
PDF_DPI = 72.0
SCENE_TO_PDF = PDF_DPI / SCENE_DPI  # 0.5


def apply_edits(
    source_path: str,
    edits_by_page: dict[int, list[dict[str, Any]]],
    output_path: str,
) -> None:
    """Apply the per-page edits to `source_path` and save to `output_path`."""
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
    kind = edit["kind"]
    # Per-kind dispatch — each handler added in its own task.
    raise NotImplementedError(f"Unknown edit kind: {kind}")
```

**Step 4:** Run the test.

```bash
python backend/_edit_smoke_test.py
```

Expected: prints success line. Empty-edits path doesn't hit `_apply_one`.

**Step 5:** Commit.

```bash
git add backend/pdf_edit.py backend/_edit_smoke_test.py
git commit -m "edit: backend skeleton with no-edits passthrough test"
```

---

### Task 1.3 — Text edit (insert_textbox)

**Files:**
- Modify: `backend/pdf_edit.py`
- Modify: `backend/_edit_smoke_test.py`

**Step 1 (test first):** Append to `main()` inside the same `with tempfile.TemporaryDirectory() as tmp:` block (or a new one):

```python
# 2. Text — inserted text is extractable from the saved PDF.
src2 = tmp / "src2.pdf"; out2 = tmp / "out2.pdf"
_make_blank_pdf(str(src2), n_pages=1)
edits = {0: [{
    "kind": "text",
    "rect": [50, 50, 400, 80],     # scene-px (x, y, w, h)
    "text": "HELLO FOLIO",
    "font_path": "resources/fonts/Inter-Regular.ttf",  # adjust if filename differs
    "font_name": "Inter",
    "font_size_pt": 18,
    "color": [0.0, 0.0, 0.0],
}]}
pdf_edit.apply_edits(str(src2), edits, str(out2))
text = PdfReader(str(out2)).pages[0].extract_text() or ""
assert "HELLO FOLIO" in text, f"text edit: extracted text was {text!r}"
```

**Step 2:** Run.

```bash
python backend/_edit_smoke_test.py
```

Expected: `NotImplementedError: Unknown edit kind: text`.

**Step 3:** Implement the text branch in `_apply_one`:

```python
def _apply_one(page: fitz.Page, edit: dict[str, Any]) -> None:
    kind = edit["kind"]
    if kind == "text":
        _apply_text(page, edit)
        return
    raise NotImplementedError(f"Unknown edit kind: {kind}")


def _scene_to_pdf_rect(rect: list[float]) -> fitz.Rect:
    x, y, w, h = rect
    s = SCENE_TO_PDF
    return fitz.Rect(x * s, y * s, (x + w) * s, (y + h) * s)


def _apply_text(page: fitz.Page, edit: dict[str, Any]) -> None:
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
```

**Step 4:** Make sure the font path in the test matches an actual file under `resources/fonts/`. Run:

```bash
ls resources/fonts/
```

…and adjust the test's `font_path` accordingly.

**Step 5:** Run the test.

```bash
python backend/_edit_smoke_test.py
```

Expected: success.

**Step 6:** Commit.

```bash
git add backend/pdf_edit.py backend/_edit_smoke_test.py
git commit -m "edit: backend supports text edits via insert_textbox"
```

---

### Task 1.4 — Stroke edit (draw_polyline)

**Files:**
- Modify: `backend/pdf_edit.py`
- Modify: `backend/_edit_smoke_test.py`

**Step 1 (test first):**

```python
# 3. Stroke — visible pixels in the stroke bbox.
src3 = tmp / "src3.pdf"; out3 = tmp / "out3.pdf"
_make_blank_pdf(str(src3), n_pages=1)
edits = {0: [{
    "kind": "stroke",
    "points": [[100, 100], [150, 120], [200, 140], [250, 130], [300, 160]],
    "color": [1.0, 0.0, 0.0],
    "width_pt": 2.0,
}]}
pdf_edit.apply_edits(str(src3), edits, str(out3))
doc = fitz.open(str(out3))
pix = doc[0].get_pixmap(dpi=144)
img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
doc.close()
# Sample the bbox; assert at least one non-white pixel.
crop = img.crop((50, 50, 200, 100))   # rough scaled bbox at 144 DPI
extrema = crop.convert("L").getextrema()
assert extrema[0] != extrema[1], "stroke: bbox is uniform — stroke not drawn"
```

**Step 2:** Run, expect `NotImplementedError`.

**Step 3:** Implement:

```python
def _apply_one(page, edit):
    kind = edit["kind"]
    if kind == "text":   _apply_text(page, edit); return
    if kind == "stroke": _apply_stroke(page, edit); return
    raise NotImplementedError(f"Unknown edit kind: {kind}")


def _apply_stroke(page: fitz.Page, edit: dict[str, Any]) -> None:
    s = SCENE_TO_PDF
    pts = [fitz.Point(x * s, y * s) for x, y in edit["points"]]
    page.draw_polyline(
        pts,
        color=tuple(edit["color"]),
        width=float(edit["width_pt"]),
        lineCap=1,   # rounded
        lineJoin=1,
    )
```

**Step 4:** Run the test, expect success.

**Step 5:** Commit.

```bash
git add backend/pdf_edit.py backend/_edit_smoke_test.py
git commit -m "edit: backend supports freehand stroke edits"
```

---

### Task 1.5 — Shape edit (all 7 kinds)

**Files:**
- Modify: `backend/pdf_edit.py`
- Modify: `backend/_edit_smoke_test.py`

**Step 1 (test first):** A loop over all 7 kinds, asserting each leaves visible pixels:

```python
# 4. Shapes — every kind draws something visible.
shape_kinds = ["rectangle", "ellipse", "rounded_rect", "line", "arrow", "triangle", "star"]
for k in shape_kinds:
    srcs = tmp / f"src_{k}.pdf"; outs = tmp / f"out_{k}.pdf"
    _make_blank_pdf(str(srcs), n_pages=1)
    edits = {0: [{
        "kind": "shape",
        "shape": k,
        "rect": [100, 100, 200, 150],
        "stroke_color": [0.0, 0.0, 1.0],
        "stroke_width_pt": 2.0,
        "fill_color": None,
    }]}
    pdf_edit.apply_edits(str(srcs), edits, str(outs))
    doc = fitz.open(str(outs))
    pix = doc[0].get_pixmap(dpi=144); img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples); doc.close()
    crop = img.crop((50, 50, 200, 175))   # contains the shape
    extrema = crop.convert("L").getextrema()
    assert extrema[0] != extrema[1], f"shape {k}: bbox uniform"
```

**Step 2:** Run — `NotImplementedError`.

**Step 3:** Implement:

```python
import math

def _apply_one(page, edit):
    kind = edit["kind"]
    if kind == "text":   _apply_text(page, edit); return
    if kind == "stroke": _apply_stroke(page, edit); return
    if kind == "shape":  _apply_shape(page, edit); return
    raise NotImplementedError(f"Unknown edit kind: {kind}")


def _apply_shape(page: fitz.Page, edit: dict[str, Any]) -> None:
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
        radius = min(rect.width, rect.height) * 0.15
        page.draw_rect(rect, color=stroke, fill=fill, width=width, radius=radius)
    elif kind == "line":
        page.draw_line(fitz.Point(rect.x0, rect.y0), fitz.Point(rect.x1, rect.y1),
                       color=stroke, width=width)
    elif kind == "arrow":
        # Shaft.
        p0, p1 = fitz.Point(rect.x0, rect.y0), fitz.Point(rect.x1, rect.y1)
        page.draw_line(p0, p1, color=stroke, width=width)
        # Head — small filled triangle at p1.
        ang = math.atan2(p1.y - p0.y, p1.x - p0.x)
        head_len = max(8.0, width * 4)
        spread = math.radians(25)
        a = fitz.Point(p1.x - head_len * math.cos(ang - spread),
                       p1.y - head_len * math.sin(ang - spread))
        b = fitz.Point(p1.x - head_len * math.cos(ang + spread),
                       p1.y - head_len * math.sin(ang + spread))
        page.draw_polyline([p1, a, b, p1], color=stroke, fill=stroke, width=width, closePath=True)
    elif kind == "triangle":
        apex = fitz.Point((rect.x0 + rect.x1) / 2, rect.y0)
        bl = fitz.Point(rect.x0, rect.y1)
        br = fitz.Point(rect.x1, rect.y1)
        page.draw_polyline([apex, bl, br, apex], color=stroke, fill=fill, width=width, closePath=True)
    elif kind == "star":
        cx, cy = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
        r_outer = min(rect.width, rect.height) / 2
        r_inner = r_outer * 0.45
        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r = r_outer if i % 2 == 0 else r_inner
            pts.append(fitz.Point(cx + r * math.cos(angle), cy + r * math.sin(angle)))
        pts.append(pts[0])
        page.draw_polyline(pts, color=stroke, fill=fill, width=width, closePath=True)
    else:
        raise ValueError(f"Unknown shape kind: {kind}")
```

**Step 4:** Run, expect success across all 7 kinds.

**Step 5:** Commit.

```bash
git add backend/pdf_edit.py backend/_edit_smoke_test.py
git commit -m "edit: backend supports 7 shape kinds (rect, ellipse, rounded, line, arrow, triangle, star)"
```

---

### Task 1.6 — Image edit (insert_image with rotation)

**Files:**
- Modify: `backend/pdf_edit.py`
- Modify: `backend/_edit_smoke_test.py`

**Step 1 (test first):**

```python
# 5. Image — inserted image renders into the saved PDF.
src5 = tmp / "src5.pdf"; out5 = tmp / "out5.pdf"
_make_blank_pdf(str(src5), n_pages=1)
# Make a synthetic 100x100 red PNG.
red = Image.new("RGB", (100, 100), (200, 0, 0))
buf = io.BytesIO(); red.save(buf, format="PNG"); png_bytes = buf.getvalue()
edits = {0: [{
    "kind": "image",
    "rect": [120, 120, 200, 200],
    "image_bytes": png_bytes,
    "rotation_deg": 30.0,
}]}
pdf_edit.apply_edits(str(src5), edits, str(out5))
doc = fitz.open(str(out5))
pix = doc[0].get_pixmap(dpi=144)
img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
doc.close()
crop = img.crop((40, 40, 240, 240))   # contains the image bbox
# At least one reddish pixel.
red_pixels = sum(1 for px in crop.getdata() if px[0] > 150 and px[1] < 50 and px[2] < 50)
assert red_pixels > 50, f"image edit: only {red_pixels} red pixels found"
```

**Step 2:** Run — `NotImplementedError`.

**Step 3:** Implement:

```python
def _apply_one(page, edit):
    kind = edit["kind"]
    if kind == "text":   _apply_text(page, edit); return
    if kind == "stroke": _apply_stroke(page, edit); return
    if kind == "shape":  _apply_shape(page, edit); return
    if kind == "image":  _apply_image(page, edit); return
    raise NotImplementedError(f"Unknown edit kind: {kind}")


def _apply_image(page: fitz.Page, edit: dict[str, Any]) -> None:
    rect = _scene_to_pdf_rect(edit["rect"])
    rotation = float(edit.get("rotation_deg", 0.0))
    page.insert_image(rect, stream=edit["image_bytes"], rotate=rotation)
```

**Step 4:** Run, expect success.

**Step 5:** Commit.

```bash
git add backend/pdf_edit.py backend/_edit_smoke_test.py
git commit -m "edit: backend supports image edits with arbitrary rotation"
```

---

### Task 1.7 — Multi-page + unknown-kind tests

**Files:**
- Modify: `backend/_edit_smoke_test.py`

**Step 1:** Add tests:

```python
# 6. Multi-page — page 1 unchanged, page 0 + page 2 edited.
src6 = tmp / "src6.pdf"; out6 = tmp / "out6.pdf"
_make_blank_pdf(str(src6), n_pages=3)
edits = {
    0: [{"kind": "text", "rect": [50, 50, 300, 80], "text": "P0",
          "font_path": "resources/fonts/Inter-Regular.ttf",
          "font_name": "Inter", "font_size_pt": 24, "color": [0,0,0]}],
    2: [{"kind": "text", "rect": [50, 50, 300, 80], "text": "P2",
          "font_path": "resources/fonts/Inter-Regular.ttf",
          "font_name": "Inter", "font_size_pt": 24, "color": [0,0,0]}],
}
pdf_edit.apply_edits(str(src6), edits, str(out6))
reader = PdfReader(str(out6))
assert "P0" in (reader.pages[0].extract_text() or "")
assert "P2" in (reader.pages[2].extract_text() or "")
assert "P0" not in (reader.pages[1].extract_text() or "")
assert "P2" not in (reader.pages[1].extract_text() or "")

# 7. Unknown kind raises clearly.
src7 = tmp / "src7.pdf"; out7 = tmp / "out7.pdf"
_make_blank_pdf(str(src7), n_pages=1)
try:
    pdf_edit.apply_edits(str(src7), {0: [{"kind": "wat"}]}, str(out7))
    assert False, "expected NotImplementedError"
except NotImplementedError:
    pass
```

**Step 2:** Run — expect success.

**Step 3:** Commit.

```bash
git add backend/_edit_smoke_test.py
git commit -m "test: cover multi-page edits and unknown-kind error path"
```

---

## Phase 2 — Canvas + page navigator (no edits yet)

Goal: replace the stub `EditView` with the real three-column layout. User can open a PDF, see thumbnails, click one, see it rendered in the centre canvas. Save / Undo / Redo / Tool buttons exist but are inert.

### Task 2.1 — `tokens.HANDLE_BLUE`

**Files:**
- Modify: `ui/tokens.py`

**Step 1:** Add at the end of the colour section:

```python
# Selection-handle blue used by the EditView. Stays visible against any page content.
HANDLE_BLUE = oklch_hex(0.62, 0.18, 245)  # adjust if you have a tokens helper
```

(If `oklch_hex` isn't the helper name, use whatever `tokens.py` exposes — match the existing style.)

**Step 2:** Run `python main.py` to confirm no import error. Commit.

```bash
git add ui/tokens.py
git commit -m "tokens: add HANDLE_BLUE for Edit selection handles"
```

---

### Task 2.2 — `EditView` skeleton with three columns + toolbar

**Files:**
- Rewrite: `ui/views/edit.py`

**Step 1:** Replace the stub with a real shell. The classes filled later in subsequent tasks are deliberately empty `QWidget`s here.

```python
"""
Edit PDF tool view.

Three-column layout: thumbnail rail | canvas | tool palette.
Above the canvas: a slim toolbar with Open / Save / Undo / Redo / page X-of-Y / zoom.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
    QGraphicsView, QGraphicsScene,
)

from .. import tokens


class EditView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(f"background: {tokens.PAPER_2};")

        self._source_path: str | None = None
        self._page_count: int = 0
        self._current_page: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)

        root.addWidget(self._build_toolbar())

        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0)
        body.addWidget(self._build_thumbnail_rail())
        body.addWidget(self._build_canvas(), 1)
        body.addWidget(self._build_tool_palette())
        root.addLayout(body, 1)

    # --- Toolbar (stub; real wiring in later tasks) -----------------------
    def _build_toolbar(self) -> QWidget:
        bar = QWidget(self)
        bar.setFixedHeight(44)
        bar.setStyleSheet(f"background: {tokens.PAPER}; border-bottom: 1px solid {tokens.INK_3};")
        lay = QHBoxLayout(bar); lay.setContentsMargins(12, 0, 12, 0); lay.setSpacing(8)

        self._open_btn = QPushButton("Open PDF…", bar)
        self._open_btn.clicked.connect(self._on_open_clicked)
        lay.addWidget(self._open_btn)

        self._save_btn = QPushButton("Save As…", bar); self._save_btn.setEnabled(False)
        lay.addWidget(self._save_btn)

        self._undo_btn = QPushButton("Undo", bar); self._undo_btn.setEnabled(False)
        self._redo_btn = QPushButton("Redo", bar); self._redo_btn.setEnabled(False)
        lay.addWidget(self._undo_btn); lay.addWidget(self._redo_btn)

        lay.addStretch(1)

        self._page_label = QLabel("— / —", bar)
        lay.addWidget(self._page_label)

        return bar

    # --- Thumbnail rail (real impl in Task 2.4) ---------------------------
    def _build_thumbnail_rail(self) -> QWidget:
        self._thumbs = QWidget(self)
        self._thumbs.setFixedWidth(220)
        self._thumbs.setStyleSheet(f"background: {tokens.PAPER};")
        return self._thumbs

    # --- Canvas (real impl in Task 2.3) ----------------------------------
    def _build_canvas(self) -> QWidget:
        self._scene = QGraphicsScene(self)
        self._view = QGraphicsView(self._scene, self)
        self._view.setRenderHints(self._view.renderHints())
        self._view.setBackgroundBrush(Qt.GlobalColor.lightGray)
        return self._view

    # --- Tool palette (filled in Phase 4+) -------------------------------
    def _build_tool_palette(self) -> QWidget:
        self._palette = QWidget(self)
        self._palette.setFixedWidth(280)
        self._palette.setStyleSheet(f"background: {tokens.PAPER};")
        return self._palette

    # --- Open handler ----------------------------------------------------
    def _on_open_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF files (*.pdf)")
        if not path:
            return
        self._open_pdf(path)

    def _open_pdf(self, path: str) -> None:
        # Filled in Task 2.3.
        self._source_path = path
```

**Step 2:** Run.

```bash
python main.py
```

Expected: clicking "Edit PDF" shows the new layout — three coloured columns, toolbar at top, no functionality yet. Open dialog opens but doesn't render anything.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: scaffold EditView three-column layout + inert toolbar"
```

---

### Task 2.3 — Render the current page to the canvas

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Add a helper that renders one page via `fitz` at `SCENE_DPI` (144) into a `QGraphicsPixmapItem` filling the scene background. Coordinate the DPI with the backend by importing the constant:

```python
import fitz
from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtGui import QPixmap

from backend.pdf_edit import SCENE_DPI


class EditView(QWidget):
    # ... existing __init__ ...

    def _open_pdf(self, path: str) -> None:
        try:
            doc = fitz.open(path)
            self._page_count = len(doc)
            doc.close()
        except Exception as e:
            from .. import toast
            toast.show(self, f"Could not open PDF: {e}", level="error")
            return

        self._source_path = path
        self._current_page = 0
        self._save_btn.setEnabled(True)
        self._render_current_page()
        self._refresh_page_label()

    def _refresh_page_label(self) -> None:
        if self._page_count == 0:
            self._page_label.setText("— / —")
        else:
            self._page_label.setText(f"{self._current_page + 1} / {self._page_count}")

    def _render_current_page(self) -> None:
        if self._source_path is None:
            return
        doc = fitz.open(self._source_path)
        try:
            page = doc[self._current_page]
            mat = fitz.Matrix(SCENE_DPI / 72, SCENE_DPI / 72)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        finally:
            doc.close()

        qimg = ImageQt(img)
        pm = QPixmap.fromImage(qimg)
        self._scene.clear()
        bg = self._scene.addPixmap(pm)
        bg.setZValue(-1000)   # always behind any future edits
        self._scene.setSceneRect(0, 0, pm.width(), pm.height())
        self._view.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
```

(If `..toast` is not the right module, find the existing toast helper used by Convert/Extract views — look at `ui/toast.py`.)

**Step 2:** Run, click Open PDF, pick any PDF.

Expected: first page renders into the centre canvas. Page label shows `1 / N`.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: render current page into QGraphicsScene at SCENE_DPI"
```

---

### Task 2.4 — Thumbnail rail with click-to-switch

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Replace `_build_thumbnail_rail` with a `QScrollArea` containing one `QPushButton` per page, plus per-page badge label (initialised to 0). When clicked, switch the current page.

```python
from PySide6.QtWidgets import QScrollArea

# In __init__:
self._page_count = 0
self._edits: dict[int, list] = {}        # 0-based page → list of edits (later phases)
self._thumb_buttons: list[QPushButton] = []

def _build_thumbnail_rail(self) -> QWidget:
    self._thumbs_outer = QScrollArea(self)
    self._thumbs_outer.setFixedWidth(220)
    self._thumbs_outer.setWidgetResizable(True)
    self._thumbs_outer.setStyleSheet(f"background: {tokens.PAPER};")
    self._thumbs_inner = QWidget()
    self._thumbs_layout = QVBoxLayout(self._thumbs_inner)
    self._thumbs_layout.setContentsMargins(8, 8, 8, 8); self._thumbs_layout.setSpacing(6)
    self._thumbs_layout.addStretch(1)
    self._thumbs_outer.setWidget(self._thumbs_inner)
    return self._thumbs_outer

def _populate_thumbnails(self) -> None:
    # Clear old.
    for b in self._thumb_buttons:
        b.deleteLater()
    self._thumb_buttons = []
    while self._thumbs_layout.count() > 1:   # keep the trailing stretch
        item = self._thumbs_layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()

    if self._source_path is None:
        return

    doc = fitz.open(self._source_path)
    try:
        for i in range(len(doc)):
            page = doc[i]
            mat = fitz.Matrix(0.25, 0.25)   # ~50% of canvas DPI / 4
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            qimg = ImageQt(img)
            pm = QPixmap.fromImage(qimg)

            btn = QPushButton(f"  Page {i + 1}", self._thumbs_inner)
            btn.setIconSize(pm.size())
            btn.setIcon(QIcon(pm))
            btn.clicked.connect(lambda _=False, idx=i: self._switch_page(idx))
            self._thumbs_layout.insertWidget(self._thumbs_layout.count() - 1, btn)
            self._thumb_buttons.append(btn)
    finally:
        doc.close()

def _switch_page(self, idx: int) -> None:
    if idx == self._current_page or not (0 <= idx < self._page_count):
        return
    self._current_page = idx
    self._render_current_page()
    self._refresh_page_label()
```

…and call `self._populate_thumbnails()` from `_open_pdf` after setting `self._source_path`. Add `from PySide6.QtGui import QIcon` to imports.

**Step 2:** Run, open a 5-page PDF.

Expected: thumbnails appear on the left; clicking each one swaps the central canvas.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: thumbnail rail with click-to-switch page"
```

---

## Phase 3 — `EditableItem` base + Select tool

Goal: a base class that any edit will inherit, with eight resize handles and selection state. A "Select" tool button in the right rail that puts the canvas in selection mode (default).

### Task 3.1 — `EditableItem` base class with handles

**Files:**
- Create: `ui/views/edit_items.py`

**Step 1:** Create the file:

```python
"""
Base class + resize handles shared by every editable item on the canvas.

Subclasses override `paint_content(painter, rect)` to draw their content
inside `self._rect`. The base class handles selection state, eight resize
handles, and forwarding mouse drags into rect changes.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QStyleOptionGraphicsItem, QWidget

from .. import tokens


HANDLE_SIZE = 8


class EditableItem(QGraphicsObject):
    """Base for all editable items (text/stroke/shape/image)."""

    # Subclass overrides ---------------------------------------------------
    KIND: str = "abstract"

    def __init__(self, rect: QRectF, parent: Optional[QGraphicsItem] = None) -> None:
        super().__init__(parent)
        self._rect = QRectF(rect)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)

    # Geometry -------------------------------------------------------------
    def boundingRect(self) -> QRectF:
        # Add a margin so handles aren't clipped.
        m = HANDLE_SIZE
        r = self._rect
        return QRectF(r.x() - m, r.y() - m, r.width() + 2 * m, r.height() + 2 * m)

    def rect(self) -> QRectF:
        return QRectF(self._rect)

    def set_rect(self, r: QRectF) -> None:
        self.prepareGeometryChange()
        self._rect = QRectF(r)
        self.update()

    # Painting -------------------------------------------------------------
    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget = None) -> None:
        painter.save()
        self.paint_content(painter, self._rect)
        painter.restore()

        if self.isSelected():
            self._paint_selection(painter)

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        """Subclasses override."""
        pass

    def _paint_selection(self, painter: QPainter) -> None:
        # Dashed selection border + 8 resize handles.
        pen = QPen(QColor(tokens.HANDLE_BLUE)); pen.setWidth(1); pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen); painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(tokens.HANDLE_BLUE)))
        for p in self._handle_centres():
            painter.drawRect(QRectF(p.x() - HANDLE_SIZE / 2, p.y() - HANDLE_SIZE / 2,
                                    HANDLE_SIZE, HANDLE_SIZE))

    def _handle_centres(self) -> list[QPointF]:
        r = self._rect
        cx = r.x() + r.width() / 2
        cy = r.y() + r.height() / 2
        return [
            QPointF(r.x(),         r.y()),          # NW
            QPointF(cx,            r.y()),          # N
            QPointF(r.x() + r.width(), r.y()),      # NE
            QPointF(r.x() + r.width(), cy),         # E
            QPointF(r.x() + r.width(), r.y() + r.height()),  # SE
            QPointF(cx,            r.y() + r.height()),      # S
            QPointF(r.x(),         r.y() + r.height()),      # SW
            QPointF(r.x(),         cy),             # W
        ]
```

**Step 2:** No tests yet — UI base class. Just verify it imports.

```bash
python -c "from ui.views.edit_items import EditableItem; print('ok')"
```

Expected: `ok`.

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: EditableItem base class with selection handles"
```

---

### Task 3.2 — Resize-by-handle behaviour

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Add hit-testing for handles in `mousePressEvent`, drag tracking in `mouseMoveEvent`, and finalisation in `mouseReleaseEvent`. Each handle index resizes a different corner/side. The drag is tracked in scene coordinates.

```python
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGraphicsSceneMouseEvent

class EditableItem(QGraphicsObject):
    rect_changed = Signal(QRectF, QRectF)   # (old, new) — emitted on release for the command stack

    def __init__(self, rect, parent=None):
        super().__init__(parent)
        self._rect = QRectF(rect)
        self._drag_handle: int | None = None
        self._drag_start_rect: QRectF | None = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)

    def _hit_handle(self, scene_point: QPointF) -> int | None:
        item_pt = self.mapFromScene(scene_point)
        for i, c in enumerate(self._handle_centres()):
            if abs(item_pt.x() - c.x()) <= HANDLE_SIZE and abs(item_pt.y() - c.y()) <= HANDLE_SIZE:
                return i
        return None

    def mousePressEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        if self.isSelected():
            h = self._hit_handle(e.scenePos())
            if h is not None:
                self._drag_handle = h
                self._drag_start_rect = QRectF(self._rect)
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        if self._drag_handle is not None:
            self._resize_to(self._drag_handle, self.mapFromScene(e.scenePos()))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        if self._drag_handle is not None:
            new_rect = QRectF(self._rect)
            self._drag_handle = None
            if new_rect != self._drag_start_rect:
                self.rect_changed.emit(self._drag_start_rect, new_rect)
            self._drag_start_rect = None
            return
        super().mouseReleaseEvent(e)

    def _resize_to(self, handle: int, item_pt: QPointF) -> None:
        r = QRectF(self._rect)
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        if handle == 0:        # NW
            r.setTopLeft(item_pt)
        elif handle == 1:      # N
            r.setTop(item_pt.y())
        elif handle == 2:      # NE
            r.setTopRight(item_pt)
        elif handle == 3:      # E
            r.setRight(item_pt.x())
        elif handle == 4:      # SE
            r.setBottomRight(item_pt)
        elif handle == 5:      # S
            r.setBottom(item_pt.y())
        elif handle == 6:      # SW
            r.setBottomLeft(item_pt)
        elif handle == 7:      # W
            r.setLeft(item_pt.x())
        # Enforce min size.
        if r.width() < 10:  r.setWidth(10)
        if r.height() < 10: r.setHeight(10)
        self.set_rect(r)
```

**Step 2:** No automated test (interactive). Verify manually after Phase 4 when there's a real subclass.

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: EditableItem handle hit-testing + resize drag"
```

---

### Task 3.3 — Tool palette buttons (Select / Text / Pen / Shapes / Image)

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Replace `_build_tool_palette` with a column of 5 toggle buttons sharing one `QButtonGroup`. The active tool is stored in `self._active_tool` (default `"select"`). Other phases will hook into `_on_tool_changed`.

```python
from PySide6.QtWidgets import QButtonGroup

class EditView(QWidget):
    # ... existing __init__ ...

    def __init__(self):
        # ... existing setup ...
        self._active_tool = "select"

    def _build_tool_palette(self) -> QWidget:
        self._palette = QWidget(self)
        self._palette.setFixedWidth(280)
        self._palette.setStyleSheet(f"background: {tokens.PAPER};")
        lay = QVBoxLayout(self._palette)
        lay.setContentsMargins(12, 12, 12, 12); lay.setSpacing(6)

        self._tool_group = QButtonGroup(self._palette)
        self._tool_group.setExclusive(True)
        for tool_id, label in [("select", "Select"), ("text", "Text"),
                               ("pen", "Pen"), ("shapes", "Shapes ▾"),
                               ("image", "Image")]:
            btn = QPushButton(label, self._palette)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, t=tool_id: self._on_tool_changed(t))
            self._tool_group.addButton(btn)
            lay.addWidget(btn)
            if tool_id == "select":
                btn.setChecked(True)

        # Properties area placeholder — filled by per-tool tasks.
        self._props_panel = QWidget(self._palette)
        lay.addWidget(self._props_panel, 1)
        return self._palette

    def _on_tool_changed(self, tool_id: str) -> None:
        self._active_tool = tool_id
        # Per-tool wiring added in later phases.
```

**Step 2:** Run app, verify the right rail shows 5 buttons, exactly one checked at a time.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: tool palette with 5 exclusive tool buttons"
```

---

## Phase 4 — Text tool

Goal: with the Text tool active, click on the canvas → a `TextBoxItem` is created at the click site, accepts typed input, persists when deselected. Selecting it shows the resize handles and a properties panel (font / size / colour) that drives live updates.

### Task 4.1 — `TextBoxItem` subclass

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Append:

```python
from PySide6.QtGui import QFont, QFontMetricsF, QTextOption

class TextBoxItem(EditableItem):
    KIND = "text"

    def __init__(self, rect: QRectF):
        super().__init__(rect)
        self._text: str = ""
        self._font_family: str = "Inter"
        self._font_size_pt: float = 14
        self._font_weight: QFont.Weight = QFont.Weight.Normal
        self._italic: bool = False
        self._color = QColor(tokens.INK)

    # Accessors used by the properties panel + serialisation.
    def text(self) -> str: return self._text
    def set_text(self, t: str) -> None:
        self._text = t; self.update()

    def font_family(self) -> str: return self._font_family
    def set_font_family(self, f: str) -> None:
        self._font_family = f; self.update()

    def font_size_pt(self) -> float: return self._font_size_pt
    def set_font_size_pt(self, s: float) -> None:
        self._font_size_pt = float(s); self.update()

    def color(self) -> QColor: return QColor(self._color)
    def set_color(self, c: QColor) -> None:
        self._color = QColor(c); self.update()

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        # Faint border so the empty box is visible until text is typed.
        if not self._text:
            painter.setPen(QPen(QColor(tokens.INK_3), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            return
        font = QFont(self._font_family)
        font.setPointSizeF(self._font_size_pt)
        font.setWeight(self._font_weight)
        font.setItalic(self._italic)
        painter.setFont(font); painter.setPen(self._color)
        opt = QTextOption(); opt.setWrapMode(QTextOption.WrapMode.WordWrap)
        painter.drawText(rect, self._text, opt)
```

**Step 2:** Verify import:

```bash
python -c "from ui.views.edit_items import TextBoxItem; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: TextBoxItem with font/size/colour accessors"
```

---

### Task 4.2 — Click-to-create + keyboard input

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Override the canvas's mouse press behaviour. When `_active_tool == "text"`, a click on empty scene area creates a `TextBoxItem` at a default 200×40 rect anchored at the click, adds it to the scene, makes it the keyboard focus.

The simplest approach: subclass `QGraphicsView` with a custom `mousePressEvent` that emits a signal `canvas_clicked(scene_pos)` when clicking on empty area. Or: install an event filter on the view. For brevity, subclass.

```python
# In ui/views/edit.py:

class _Canvas(QGraphicsView):
    from PySide6.QtCore import Signal
    canvas_clicked = Signal(QPointF)
    def mousePressEvent(self, e):
        scene_pt = self.mapToScene(e.pos())
        item = self.scene().itemAt(scene_pt, self.transform())
        if item is None or item.zValue() < -500:   # background pixmap
            self.canvas_clicked.emit(scene_pt)
            return
        super().mousePressEvent(e)


# In _build_canvas, replace:
self._view = _Canvas(self._scene, self)
self._view.canvas_clicked.connect(self._on_canvas_clicked)


def _on_canvas_clicked(self, pt: QPointF) -> None:
    if self._active_tool == "text":
        from .edit_items import TextBoxItem
        rect = QRectF(pt.x(), pt.y(), 200, 40)
        item = TextBoxItem(rect)
        self._scene.addItem(item)
        self._edits.setdefault(self._current_page, []).append(item)
        item.setSelected(True)
        # Keyboard focus on the view; text capture handled by Task 4.3.
        self._view.setFocus()
```

**Step 2:** Run app, switch to Text tool, click → an empty dashed box appears. (Typing won't show yet — Task 4.3.)

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: text tool creates a TextBoxItem on canvas click"
```

---

### Task 4.3 — Keyboard input into the selected text box

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Override the `_Canvas.keyPressEvent`. When a `TextBoxItem` is selected, append printable characters; backspace removes one; Enter inserts `\n`.

```python
class _Canvas(QGraphicsView):
    canvas_clicked = Signal(QPointF)

    def mousePressEvent(self, e):
        scene_pt = self.mapToScene(e.pos())
        item = self.scene().itemAt(scene_pt, self.transform())
        if item is None or item.zValue() < -500:
            self.canvas_clicked.emit(scene_pt)
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        from .edit_items import TextBoxItem
        sel = [it for it in self.scene().selectedItems() if isinstance(it, TextBoxItem)]
        if sel:
            t = sel[0]
            if e.key() == Qt.Key.Key_Backspace:
                t.set_text(t.text()[:-1])
            elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                t.set_text(t.text() + "\n")
            elif e.text() and e.text().isprintable():
                t.set_text(t.text() + e.text())
            else:
                super().keyPressEvent(e)
            return
        super().keyPressEvent(e)
```

**Step 2:** Run app, Text tool, click, type — text appears inside the box.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: keyboard input into selected TextBoxItem"
```

---

### Task 4.4 — Properties panel for text (font / size / colour)

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Add a `_TextPropertiesPanel(QWidget)` containing a `QComboBox` (font family — populated from a simple curated list), a `QSpinBox` (size 8–96), a "Colour…" button (`QColorDialog`). When the panel is created with a `TextBoxItem`, the controls reflect its state and changes flow back via accessors.

The active panel is shown when a `TextBoxItem` is the only selected item and the active tool is `select` or `text`. Otherwise, the props area is empty.

```python
from PySide6.QtWidgets import QComboBox, QSpinBox, QColorDialog
from PySide6.QtGui import QColor

EDIT_FONTS = [
    "Inter", "Instrument Serif", "JetBrains Mono",
    "TeX Gyre Heros", "TeX Gyre Termes", "TeX Gyre Cursor",
]

class _TextPropertiesPanel(QWidget):
    def __init__(self, item, parent=None):
        super().__init__(parent)
        self._item = item
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 12, 0, 0)

        self._family = QComboBox(self)
        self._family.addItems(EDIT_FONTS)
        self._family.setCurrentText(item.font_family())
        self._family.currentTextChanged.connect(item.set_font_family)
        lay.addWidget(QLabel("Font", self)); lay.addWidget(self._family)

        self._size = QSpinBox(self); self._size.setRange(8, 96)
        self._size.setValue(int(item.font_size_pt()))
        self._size.valueChanged.connect(lambda v: item.set_font_size_pt(float(v)))
        lay.addWidget(QLabel("Size", self)); lay.addWidget(self._size)

        self._color_btn = QPushButton("Colour…", self)
        self._color_btn.clicked.connect(self._pick_color)
        lay.addWidget(self._color_btn)

        lay.addStretch(1)

    def _pick_color(self):
        c = QColorDialog.getColor(self._item.color(), self, "Text colour")
        if c.isValid():
            self._item.set_color(c)
```

Wire selection-change → swap the props area content:

```python
# In EditView.__init__ after building canvas:
self._scene.selectionChanged.connect(self._on_selection_changed)

def _on_selection_changed(self) -> None:
    from .edit_items import TextBoxItem
    sel = self._scene.selectedItems()
    layout = self._palette.layout()
    # Remove old props panel.
    if self._props_panel is not None:
        layout.removeWidget(self._props_panel)
        self._props_panel.deleteLater()
        self._props_panel = QWidget(self._palette)
        layout.addWidget(self._props_panel, 1)

    if len(sel) == 1 and isinstance(sel[0], TextBoxItem):
        panel = _TextPropertiesPanel(sel[0], self._palette)
        layout.removeWidget(self._props_panel)
        self._props_panel.deleteLater()
        self._props_panel = panel
        layout.addWidget(self._props_panel, 1)
```

**Step 2:** Run, select a TextBoxItem with the Select tool, change font/size/colour → live updates.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: text properties panel (font, size, colour) with live updates"
```

---

## Phase 5 — Pen tool

Goal: with the Pen tool active, dragging on canvas leaves a freehand stroke. Releasing finalises it as a `StrokeItem`. Stroke colour + width controlled by the right-rail panel.

### Task 5.1 — `StrokeItem`

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Append:

```python
from PySide6.QtGui import QPainterPath

class StrokeItem(EditableItem):
    KIND = "stroke"

    def __init__(self, points: list[QPointF], color: QColor, width_pt: float):
        # Bounding rect computed from points.
        xs = [p.x() for p in points] or [0]
        ys = [p.y() for p in points] or [0]
        rect = QRectF(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
        super().__init__(rect)
        self._points = list(points)
        self._color = QColor(color)
        self._width = float(width_pt)

    def points(self) -> list[QPointF]: return list(self._points)
    def color(self) -> QColor: return QColor(self._color)
    def width_pt(self) -> float: return self._width

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        if len(self._points) < 2:
            return
        pen = QPen(self._color); pen.setWidthF(self._width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen); painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(self._points[0])
        for p in self._points[1:]:
            path.lineTo(p)
        painter.drawPath(path)
```

**Step 2:** Import-check:

```bash
python -c "from ui.views.edit_items import StrokeItem; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: StrokeItem renders a polyline path"
```

---

### Task 5.2 — Drag-to-draw + properties panel

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Extend `_Canvas` to capture a drag when the active tool is "pen" — collecting points, drawing a temporary preview, finalising on release into a real `StrokeItem`. The view needs to know the active tool — pass a callable.

Easiest: have `_Canvas` keep a reference to the parent `EditView` and call `parent._active_tool` in event handlers. Add a `_pen_color`, `_pen_width` on `EditView` set by the props panel.

```python
class _Canvas(QGraphicsView):
    canvas_clicked = Signal(QPointF)

    def __init__(self, scene, view_parent):
        super().__init__(scene, view_parent)
        self._owner = view_parent
        self._stroke_pts: list[QPointF] = []
        self._stroke_preview = None

    def mousePressEvent(self, e):
        scene_pt = self.mapToScene(e.pos())
        if self._owner._active_tool == "pen":
            self._stroke_pts = [scene_pt]
            return
        item = self.scene().itemAt(scene_pt, self.transform())
        if item is None or item.zValue() < -500:
            self.canvas_clicked.emit(scene_pt)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._stroke_pts:
            scene_pt = self.mapToScene(e.pos())
            self._stroke_pts.append(scene_pt)
            self._refresh_preview()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._stroke_pts:
            from .edit_items import StrokeItem
            if self._stroke_preview is not None:
                self.scene().removeItem(self._stroke_preview)
                self._stroke_preview = None
            if len(self._stroke_pts) >= 2:
                item = StrokeItem(self._stroke_pts, QColor(self._owner._pen_color),
                                  self._owner._pen_width)
                self.scene().addItem(item)
                self._owner._edits.setdefault(self._owner._current_page, []).append(item)
            self._stroke_pts = []
            return
        super().mouseReleaseEvent(e)

    def _refresh_preview(self):
        from .edit_items import StrokeItem
        if self._stroke_preview is not None:
            self.scene().removeItem(self._stroke_preview)
        self._stroke_preview = StrokeItem(self._stroke_pts,
                                          QColor(self._owner._pen_color),
                                          self._owner._pen_width)
        self.scene().addItem(self._stroke_preview)
```

In `EditView.__init__`, add defaults:

```python
self._pen_color = QColor("#000000")
self._pen_width = 2.0
```

In `_on_tool_changed`, when tool is `"pen"`, set the props panel to a `_PenPropertiesPanel` (colour button + width spinbox that mutate `self._pen_color` / `self._pen_width`). Pattern is identical to the text panel.

**Step 2:** Run, switch to Pen tool, drag — a stroke appears under the cursor and finalises on release.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: pen tool captures drag and finalises into a StrokeItem"
```

---

## Phase 6 — Shapes tool

### Task 6.1 — `ShapeItem` rendering for all 7 kinds

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Append a `ShapeItem` whose `paint_content` mirrors the backend dispatch for visual parity:

```python
import math
from PySide6.QtGui import QPolygonF

class ShapeItem(EditableItem):
    KIND = "shape"

    def __init__(self, rect: QRectF, shape: str,
                 stroke: QColor, stroke_width_pt: float, fill: QColor | None):
        super().__init__(rect)
        self._shape = shape
        self._stroke = QColor(stroke)
        self._stroke_width = float(stroke_width_pt)
        self._fill = QColor(fill) if fill is not None else None

    def shape_kind(self) -> str: return self._shape
    def stroke_color(self) -> QColor: return QColor(self._stroke)
    def fill_color(self) -> QColor | None: return QColor(self._fill) if self._fill else None
    def stroke_width_pt(self) -> float: return self._stroke_width

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        pen = QPen(self._stroke); pen.setWidthF(self._stroke_width)
        painter.setPen(pen)
        painter.setBrush(QBrush(self._fill) if self._fill else Qt.BrushStyle.NoBrush)
        s = self._shape
        if s == "rectangle":   painter.drawRect(rect)
        elif s == "ellipse":   painter.drawEllipse(rect)
        elif s == "rounded_rect":
            r = min(rect.width(), rect.height()) * 0.15
            painter.drawRoundedRect(rect, r, r)
        elif s == "line":
            painter.drawLine(rect.topLeft(), rect.bottomRight())
        elif s == "arrow":
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            self._paint_arrow_head(painter, rect.topLeft(), rect.bottomRight())
        elif s == "triangle":
            apex = QPointF((rect.x() + rect.right()) / 2, rect.y())
            poly = QPolygonF([apex, QPointF(rect.x(), rect.bottom()),
                              QPointF(rect.right(), rect.bottom())])
            painter.drawPolygon(poly)
        elif s == "star":
            painter.drawPolygon(self._star_polygon(rect))

    def _paint_arrow_head(self, painter, p0, p1):
        ang = math.atan2(p1.y() - p0.y(), p1.x() - p0.x())
        head = max(8.0, self._stroke_width * 4)
        spread = math.radians(25)
        a = QPointF(p1.x() - head * math.cos(ang - spread),
                    p1.y() - head * math.sin(ang - spread))
        b = QPointF(p1.x() - head * math.cos(ang + spread),
                    p1.y() - head * math.sin(ang + spread))
        painter.setBrush(QBrush(self._stroke))
        painter.drawPolygon(QPolygonF([p1, a, b]))

    def _star_polygon(self, rect):
        cx, cy = (rect.x() + rect.right()) / 2, (rect.y() + rect.bottom()) / 2
        ro = min(rect.width(), rect.height()) / 2
        ri = ro * 0.45
        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r = ro if i % 2 == 0 else ri
            pts.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))
        return QPolygonF(pts)
```

**Step 2:** Import check:

```bash
python -c "from ui.views.edit_items import ShapeItem; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: ShapeItem renders all 7 shape kinds"
```

---

### Task 6.2 — Shapes dropdown + drag-to-create + props panel

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Replace the "Shapes ▾" button with a `QPushButton` that opens a `QMenu` of 7 entries; selecting one sets `self._active_shape = "rectangle" | ...` and `self._active_tool = "shapes"`.

Extend `_Canvas` to handle "shapes" mode like "pen" but the drag forms a rect (press = top-left, release = bottom-right). On release, instantiate `ShapeItem(rect, self._owner._active_shape, ...)`.

```python
# Inside _Canvas:
self._shape_anchor: QPointF | None = None
self._shape_preview = None

def mousePressEvent(self, e):
    scene_pt = self.mapToScene(e.pos())
    if self._owner._active_tool == "shapes":
        self._shape_anchor = scene_pt
        return
    if self._owner._active_tool == "pen":
        # ... existing
        return
    # ... existing background-click branch ...

def mouseMoveEvent(self, e):
    if self._shape_anchor is not None:
        from .edit_items import ShapeItem
        scene_pt = self.mapToScene(e.pos())
        rect = QRectF(self._shape_anchor, scene_pt).normalized()
        if self._shape_preview is not None:
            self.scene().removeItem(self._shape_preview)
        self._shape_preview = ShapeItem(rect, self._owner._active_shape,
                                        self._owner._shape_stroke, self._owner._shape_stroke_width,
                                        self._owner._shape_fill)
        self.scene().addItem(self._shape_preview)
        return
    if self._stroke_pts:
        # ... existing pen branch ...

def mouseReleaseEvent(self, e):
    if self._shape_anchor is not None:
        from .edit_items import ShapeItem
        scene_pt = self.mapToScene(e.pos())
        rect = QRectF(self._shape_anchor, scene_pt).normalized()
        if self._shape_preview is not None:
            self.scene().removeItem(self._shape_preview)
            self._shape_preview = None
        if rect.width() >= 5 and rect.height() >= 5:
            item = ShapeItem(rect, self._owner._active_shape,
                             self._owner._shape_stroke, self._owner._shape_stroke_width,
                             self._owner._shape_fill)
            self.scene().addItem(item)
            self._owner._edits.setdefault(self._owner._current_page, []).append(item)
        self._shape_anchor = None
        return
    if self._stroke_pts:
        # ...
```

Add defaults in `EditView.__init__`:

```python
self._active_shape = "rectangle"
self._shape_stroke = QColor("#000000")
self._shape_fill = None
self._shape_stroke_width = 2.0
```

Build a `_ShapesPropertiesPanel` with stroke/fill colour buttons + width spinbox + a "Shape" combo box that mirrors the menu selection.

**Step 2:** Run, drag with each shape kind selected, verify all 7 draw correctly.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: shapes tool with menu, drag-to-create, and properties panel"
```

---

## Phase 7 — Image tool

### Task 7.1 — `ImageItem` with rotation

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Append:

```python
from PySide6.QtGui import QImage, QPixmap, QTransform

ROTATION_HANDLE_OFFSET = 20

class ImageItem(EditableItem):
    KIND = "image"

    def __init__(self, rect: QRectF, image_bytes: bytes):
        super().__init__(rect)
        self._image_bytes = image_bytes
        img = QImage.fromData(image_bytes)
        self._pixmap = QPixmap.fromImage(img)
        self._rotation = 0.0
        self._drag_rotating = False
        self._rot_start_angle: float | None = None

    def image_bytes(self) -> bytes: return self._image_bytes
    def rotation_deg(self) -> float: return self._rotation
    def set_rotation_deg(self, deg: float) -> None:
        self._rotation = float(deg) % 360
        self.update()

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        cx, cy = rect.x() + rect.width() / 2, rect.y() + rect.height() / 2
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._rotation)
        painter.translate(-rect.width() / 2, -rect.height() / 2)
        painter.drawPixmap(QRectF(0, 0, rect.width(), rect.height()), self._pixmap,
                           QRectF(self._pixmap.rect()))
        painter.restore()

    def _paint_selection(self, painter: QPainter) -> None:
        super()._paint_selection(painter)
        # Rotation handle: a small circle above the top edge.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(tokens.HANDLE_BLUE)))
        cx = self._rect.x() + self._rect.width() / 2
        painter.drawEllipse(QPointF(cx, self._rect.y() - ROTATION_HANDLE_OFFSET),
                            HANDLE_SIZE / 2, HANDLE_SIZE / 2)

    def _hit_handle(self, scene_point):
        item_pt = self.mapFromScene(scene_point)
        cx = self._rect.x() + self._rect.width() / 2
        rot_pt = QPointF(cx, self._rect.y() - ROTATION_HANDLE_OFFSET)
        if (abs(item_pt.x() - rot_pt.x()) <= HANDLE_SIZE
                and abs(item_pt.y() - rot_pt.y()) <= HANDLE_SIZE):
            return "rotation"
        return super()._hit_handle(scene_point)

    def mousePressEvent(self, e):
        if self.isSelected():
            h = self._hit_handle(e.scenePos())
            if h == "rotation":
                self._drag_rotating = True
                self._rot_start_angle = self._rotation
                e.accept(); return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_rotating:
            cx = self._rect.x() + self._rect.width() / 2
            cy = self._rect.y() + self._rect.height() / 2
            ip = self.mapFromScene(e.scenePos())
            ang = math.degrees(math.atan2(ip.y() - cy, ip.x() - cx)) + 90
            self.set_rotation_deg(ang)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag_rotating:
            self._drag_rotating = False
            self._rot_start_angle = None
            return
        super().mouseReleaseEvent(e)
```

**Step 2:** Import check.

```bash
python -c "from ui.views.edit_items import ImageItem; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: ImageItem with rotation handle"
```

---

### Task 7.2 — File-dialog "Add image" button

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** When tool is `"image"`, the props panel shows a single "Choose image…" button. Clicking it opens `QFileDialog.getOpenFileName` filtered to PNG/JPG/JPEG/BMP/TIFF, reads bytes, instantiates `ImageItem` at a default 240×240 rect centred in the canvas, sets it selected.

```python
def _add_image_clicked(self):
    if self._source_path is None:
        return
    path, _ = QFileDialog.getOpenFileName(
        self, "Choose image", "",
        "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
    if not path:
        return
    with open(path, "rb") as f:
        data = f.read()
    sr = self._scene.sceneRect()
    rect = QRectF(sr.center().x() - 120, sr.center().y() - 120, 240, 240)
    from .edit_items import ImageItem
    item = ImageItem(rect, data)
    self._scene.addItem(item)
    self._edits.setdefault(self._current_page, []).append(item)
    item.setSelected(True)
```

Build the image props panel with that button + a rotation spinbox 0-359.

**Step 2:** Run, switch to Image tool, choose a PNG → image appears centred, selected with handles + rotation handle. Drag rotation handle to rotate.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: image tool — file dialog, default placement, rotation"
```

---

## Phase 8 — Undo / redo command stack

### Task 8.1 — `EditCommand` interface + 6 concrete commands

**Files:**
- Create: `ui/views/edit_commands.py`

**Step 1:**

```python
"""
Command pattern for the EditView's undo stack. Every mutation goes through
one of these so it can be reversed.
"""
from __future__ import annotations
from typing import Any
from PySide6.QtCore import QPointF, QRectF


class EditCommand:
    def do(self) -> None: ...
    def undo(self) -> None: ...
    page: int = 0   # which page this command relates to


class AddItemCmd(EditCommand):
    def __init__(self, view, page: int, item):
        self.view = view; self.page = page; self.item = item
    def do(self):
        self.view._items_for(self.page).append(self.item)
        if self.view._current_page == self.page:
            self.view._scene.addItem(self.item)
    def undo(self):
        self.view._items_for(self.page).remove(self.item)
        if self.view._current_page == self.page and self.item.scene() is not None:
            self.view._scene.removeItem(self.item)


class RemoveItemCmd(EditCommand):
    def __init__(self, view, page: int, item):
        self.view = view; self.page = page; self.item = item
    def do(self):
        self.view._items_for(self.page).remove(self.item)
        if self.view._current_page == self.page and self.item.scene() is not None:
            self.view._scene.removeItem(self.item)
    def undo(self):
        self.view._items_for(self.page).append(self.item)
        if self.view._current_page == self.page:
            self.view._scene.addItem(self.item)


class MoveItemCmd(EditCommand):
    def __init__(self, view, page, item, old_pos: QPointF, new_pos: QPointF):
        self.view = view; self.page = page; self.item = item
        self.old_pos = QPointF(old_pos); self.new_pos = QPointF(new_pos)
    def do(self): self.item.setPos(self.new_pos)
    def undo(self): self.item.setPos(self.old_pos)


class ResizeItemCmd(EditCommand):
    def __init__(self, view, page, item, old_rect: QRectF, new_rect: QRectF):
        self.view = view; self.page = page; self.item = item
        self.old_rect = QRectF(old_rect); self.new_rect = QRectF(new_rect)
    def do(self): self.item.set_rect(self.new_rect)
    def undo(self): self.item.set_rect(self.old_rect)


class EditTextCmd(EditCommand):
    def __init__(self, view, page, item, old_text: str, new_text: str):
        self.view = view; self.page = page; self.item = item
        self.old_text = old_text; self.new_text = new_text
    def do(self): self.item.set_text(self.new_text)
    def undo(self): self.item.set_text(self.old_text)


class StylePropCmd(EditCommand):
    def __init__(self, view, page, item, attr_setter, old_value: Any, new_value: Any):
        self.view = view; self.page = page; self.item = item
        self.setter = attr_setter; self.old = old_value; self.new = new_value
    def do(self): self.setter(self.new)
    def undo(self): self.setter(self.old)
```

**Step 2:** Import check.

```bash
python -c "from ui.views.edit_commands import AddItemCmd; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_commands.py
git commit -m "edit: command-pattern primitives for undo/redo"
```

---

### Task 8.2 — Wire the stack into `EditView`

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** In `EditView.__init__` add `self._undo_stack: list = []` and `self._redo_stack: list = []`. Add helpers:

```python
def _items_for(self, page: int) -> list:
    return self._edits.setdefault(page, [])

def push(self, cmd) -> None:
    cmd.do()
    self._undo_stack.append(cmd)
    self._redo_stack.clear()
    self._refresh_undo_redo_buttons()

def undo(self) -> None:
    if not self._undo_stack: return
    cmd = self._undo_stack.pop()
    if cmd.page != self._current_page:
        self._switch_page(cmd.page)
    cmd.undo()
    self._redo_stack.append(cmd)
    self._refresh_undo_redo_buttons()

def redo(self) -> None:
    if not self._redo_stack: return
    cmd = self._redo_stack.pop()
    if cmd.page != self._current_page:
        self._switch_page(cmd.page)
    cmd.do()
    self._undo_stack.append(cmd)
    self._refresh_undo_redo_buttons()

def _refresh_undo_redo_buttons(self):
    self._undo_btn.setEnabled(bool(self._undo_stack))
    self._redo_btn.setEnabled(bool(self._redo_stack))
```

Wire toolbar buttons + `QShortcut(Qt.CTRL | Qt.Key_Z)` and `QShortcut(Qt.CTRL | Qt.Key_Y)` (also `Ctrl+Shift+Z`).

```python
from PySide6.QtGui import QKeySequence, QShortcut
self._undo_btn.clicked.connect(self.undo)
self._redo_btn.clicked.connect(self.redo)
QShortcut(QKeySequence("Ctrl+Z"), self, self.undo)
QShortcut(QKeySequence("Ctrl+Y"), self, self.redo)
QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)
```

**Step 2:** Refactor every existing direct `self._scene.addItem(item)` + `self._edits[...].append(item)` site (text creation, stroke release, shape release, image add) to instead `self.push(AddItemCmd(self, self._current_page, item))`.

Hook `EditableItem.rect_changed` (emitted on resize-release, Task 3.2) → `self.push(ResizeItemCmd(...))`.

For move-finalisation: override `EditableItem.itemChange` to capture position changes; on `mouseReleaseEvent` if position changed since press, push a `MoveItemCmd`. Capture the `pre-press` position in `mousePressEvent`.

For text edit coalescing: on `TextBoxItem.focusOutEvent` (subclass override or signal), push an `EditTextCmd(old, new)`. Track `old` when focus is gained.

For style changes (font/size/colour/stroke width/etc.) from props panels: instead of calling `item.set_*` directly, wrap in `self.push(StylePropCmd(self, page, item, item.set_*, old, new))`.

**Step 3:** Run, verify Ctrl+Z / Ctrl+Y reverse + reapply each operation. Toolbar button enabled state matches stack depth.

**Step 4:** Commit.

```bash
git add ui/views/edit.py ui/views/edit_items.py
git commit -m "edit: wire undo/redo stack with cross-page jump-back"
```

---

## Phase 9 — Copy / cut / paste

### Task 9.1 — Serialise / deserialise an item

**Files:**
- Modify: `ui/views/edit_items.py`

**Step 1:** Add a top-level `serialise(item) -> dict` and `deserialise(d) -> EditableItem`:

```python
def serialise(item: EditableItem) -> dict:
    r = item.rect()
    pos = item.pos()
    base = {
        "kind": item.KIND,
        "rect": [r.x() + pos.x(), r.y() + pos.y(), r.width(), r.height()],
    }
    if isinstance(item, TextBoxItem):
        return {**base,
                "text": item.text(),
                "font_family": item.font_family(),
                "font_size_pt": item.font_size_pt(),
                "color": [item.color().redF(), item.color().greenF(), item.color().blueF()]}
    if isinstance(item, StrokeItem):
        return {**base,
                "points": [[p.x() + pos.x(), p.y() + pos.y()] for p in item.points()],
                "color": [item.color().redF(), item.color().greenF(), item.color().blueF()],
                "width_pt": item.width_pt()}
    if isinstance(item, ShapeItem):
        return {**base,
                "shape": item.shape_kind(),
                "stroke_color": [item.stroke_color().redF(), item.stroke_color().greenF(), item.stroke_color().blueF()],
                "stroke_width_pt": item.stroke_width_pt(),
                "fill_color": ([item.fill_color().redF(), item.fill_color().greenF(), item.fill_color().blueF()]
                               if item.fill_color() else None)}
    if isinstance(item, ImageItem):
        return {**base,
                "image_bytes": item.image_bytes(),
                "rotation_deg": item.rotation_deg()}
    raise ValueError(f"Unknown item type: {type(item).__name__}")


def deserialise(d: dict) -> EditableItem:
    rect = QRectF(*d["rect"])
    k = d["kind"]
    if k == "text":
        item = TextBoxItem(rect)
        item.set_text(d["text"]); item.set_font_family(d["font_family"])
        item.set_font_size_pt(d["font_size_pt"])
        c = d["color"]; item.set_color(QColor.fromRgbF(*c))
        return item
    if k == "stroke":
        pts = [QPointF(x, y) for x, y in d["points"]]
        return StrokeItem(pts, QColor.fromRgbF(*d["color"]), d["width_pt"])
    if k == "shape":
        fill = QColor.fromRgbF(*d["fill_color"]) if d.get("fill_color") else None
        return ShapeItem(rect, d["shape"], QColor.fromRgbF(*d["stroke_color"]),
                          d["stroke_width_pt"], fill)
    if k == "image":
        item = ImageItem(rect, d["image_bytes"])
        item.set_rotation_deg(d.get("rotation_deg", 0.0))
        return item
    raise ValueError(f"Unknown kind: {k}")
```

**Step 2:** Import check.

```bash
python -c "from ui.views.edit_items import serialise, deserialise; print('ok')"
```

**Step 3:** Commit.

```bash
git add ui/views/edit_items.py
git commit -m "edit: serialise/deserialise EditableItems for clipboard + save"
```

---

### Task 9.2 — Copy / cut / paste shortcuts

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Add `self._clipboard: dict | None = None` and `self._paste_offset_count = 0` in `EditView.__init__`. Wire shortcuts:

```python
QShortcut(QKeySequence.StandardKey.Copy, self, self._copy_selection)
QShortcut(QKeySequence.StandardKey.Cut, self, self._cut_selection)
QShortcut(QKeySequence.StandardKey.Paste, self, self._paste_clipboard)

def _copy_selection(self):
    from .edit_items import serialise
    sel = self._scene.selectedItems()
    if not sel:
        return
    self._clipboard = serialise(sel[0])
    self._paste_offset_count = 0   # reset stagger for the new clipboard

def _cut_selection(self):
    from .edit_items import serialise
    sel = self._scene.selectedItems()
    if not sel:
        return
    self._clipboard = serialise(sel[0])
    self._paste_offset_count = 0
    from .edit_commands import RemoveItemCmd
    self.push(RemoveItemCmd(self, self._current_page, sel[0]))

def _paste_clipboard(self):
    if self._clipboard is None:
        return
    from copy import deepcopy
    from .edit_items import deserialise
    from .edit_commands import AddItemCmd
    self._paste_offset_count += 1
    d = deepcopy(self._clipboard)
    offset = 20 * self._paste_offset_count
    d["rect"] = [d["rect"][0] + offset, d["rect"][1] + offset, d["rect"][2], d["rect"][3]]
    if d["kind"] == "stroke":
        d["points"] = [[x + offset, y + offset] for x, y in d["points"]]
    item = deserialise(d)
    self.push(AddItemCmd(self, self._current_page, item))
    self._scene.clearSelection()
    item.setSelected(True)
```

**Step 2:** Run, select an item, Ctrl+C, Ctrl+V, Ctrl+V (each paste offset by another 20). Switch pages, Ctrl+V — paste lands on new page. Ctrl+X removes; Ctrl+V brings back.

**Step 3:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: copy/cut/paste with cross-page paste and offset stagger"
```

---

## Phase 10 — Save flow

### Task 10.1 — Serialise the whole document and call `apply_edits`

**Files:**
- Modify: `ui/views/edit.py`

**Step 1:** Build a `_serialise_all_pages` that returns `dict[int, list[dict]]` from `self._edits`:

```python
def _serialise_all_pages(self) -> dict[int, list[dict]]:
    from .edit_items import serialise
    out: dict[int, list[dict]] = {}
    for page, items in self._edits.items():
        if items:
            out[page] = [serialise(it) for it in items]
    return out
```

Add the font path resolution: serialised `text` entries currently carry `font_family`. The backend wants `font_path` and `font_name`. Map family → bundled file in a small `_FONT_PATHS` dict on the view (path strings relative to repo root), and add the path/name into the dict before calling backend.

```python
_FONT_FILE_MAP = {
    "Inter": ("Inter", "resources/fonts/Inter-Regular.ttf"),
    # ... fill in for the other five families ...
}

def _enrich_for_backend(self, edits: dict) -> dict:
    out = {}
    for page, items in edits.items():
        out[page] = []
        for it in items:
            if it["kind"] == "text":
                fam = it["font_family"]
                name, path = _FONT_FILE_MAP.get(fam, _FONT_FILE_MAP["Inter"])
                out[page].append({**it, "font_name": name, "font_path": path})
            else:
                out[page].append(it)
    return out
```

**Step 2:** Wire the Save As button:

```python
from PySide6.QtCore import QThread, Signal

class _SaveWorker(QThread):
    done = Signal(str)            # output_path on success
    failed = Signal(str)          # error message

    def __init__(self, src: str, edits: dict, dst: str):
        super().__init__()
        self.src, self.edits, self.dst = src, edits, dst

    def run(self):
        from backend import pdf_edit
        try:
            pdf_edit.apply_edits(self.src, self.edits, self.dst)
            self.done.emit(self.dst)
        except Exception as e:
            self.failed.emit(str(e))


def _on_save_clicked(self):
    if self._source_path is None: return
    suggested = str(Path(self._source_path).with_stem(Path(self._source_path).stem + "_edited"))
    path, _ = QFileDialog.getSaveFileName(self, "Save As", suggested, "PDF (*.pdf)")
    if not path:
        return
    edits = self._enrich_for_backend(self._serialise_all_pages())
    self._save_btn.setEnabled(False)
    self._worker = _SaveWorker(self._source_path, edits, path)
    self._worker.done.connect(self._on_save_done)
    self._worker.failed.connect(self._on_save_failed)
    self._worker.start()


def _on_save_done(self, dst: str):
    self._save_btn.setEnabled(True)
    from .. import toast
    toast.show(self, f"Saved: {dst}", level="success")

def _on_save_failed(self, msg: str):
    self._save_btn.setEnabled(True)
    from .. import toast
    toast.show(self, f"Save failed: {msg}", level="error")
```

…and connect `self._save_btn.clicked.connect(self._on_save_clicked)` in `_build_toolbar`.

**Step 3:** Run app → open PDF → make some edits across two pages → Save As. Reopen the saved PDF in another viewer; edits visible.

**Step 4:** Commit.

```bash
git add ui/views/edit.py
git commit -m "edit: save flow on a worker thread; produces _edited.pdf via apply_edits"
```

---

## Phase 11 — Polish, README, build, UX run

### Task 11.1 — UX checklist file

**Files:**
- Create: `ui/views/_edit_ux_checklist.md`

**Step 1:** Copy the manual UX checklist verbatim from `docs/plans/2026-05-06-pdf-edit-tool-design.md` §8.2 into this file.

**Step 2:** Commit.

```bash
git add ui/views/_edit_ux_checklist.md
git commit -m "test: manual UX checklist for the Edit tool"
```

---

### Task 11.2 — Run automated smoke tests

**Step 1:**

```bash
python backend/_edit_smoke_test.py
python backend/_smoke_test.py
```

Expected: both print their `ALL ... PASSED` lines.

**Step 2:** If anything fails, fix in place and re-run before continuing.

---

### Task 11.3 — Run the manual UX checklist

**Step 1:** Open `ui/views/_edit_ux_checklist.md`. Walk through every numbered item, ticking them off. File issues for anything broken; commit each fix as a separate commit.

**Step 2:** Once everything passes, capture a screenshot of the Edit view (with a few visible edits on a page) and save to `screenshots/edit-pdf.png`.

**Step 3:** Commit.

```bash
git add screenshots/edit-pdf.png
git commit -m "screenshots: edit-pdf"
```

---

### Task 11.4 — README updates

**Files:**
- Modify: `README.md`

**Step 1:** Add the highlight bullet near the top (in the "what it does" bullet list right under "Folio runs entirely on your machine"):

```markdown
- Edit PDFs in place — add text, draw freehand, shapes, and images, all written as real PDF objects.
```

**Step 2:** Add a new section between "Custom Combine" and "Convert to PDF":

```markdown
### Edit PDF
Open a PDF and annotate it with text, freehand pen strokes, shapes, and images. Edits become real PDF objects — text stays selectable and searchable, drawings stay crisp at any zoom. Multi-page navigator on the left, tool palette on the right. Full undo/redo, copy/paste between pages, free-angle image rotation. Save as a new PDF when you're done.

![Edit PDF](screenshots/edit-pdf.png)
```

**Step 3:** Commit.

```bash
git add README.md
git commit -m "README: document the new Edit PDF tool"
```

---

### Task 11.5 — Build the executable

**Step 1:**

```bash
pip install -r requirements.txt
pip install pyinstaller
pyinstaller "PDF Editor.spec"
```

Expected: `dist/PDF Editor.exe` is produced.

**Step 2:** Run the built `.exe` and re-do the UX checklist's golden-path items (text, pen, shape, image, save). Confirm:

- Bundled fonts load (no "missing font" warnings).
- PyMuPDF can render pages.
- Save produces a valid PDF that opens in another viewer.

If any of these fail, the most likely cause is a missing PyInstaller hidden import. Re-run `pyinstaller` with the relevant `--hidden-import=` flag, then add it to `PDF Editor.spec`'s `hiddenimports` list and re-build.

**Step 3:** Commit any spec changes.

```bash
git add "PDF Editor.spec"
git commit -m "build: hidden imports needed for the Edit tool's frozen build"
```

---

## Done

At this point: backend tests pass, manual UX checklist passes, README documents the feature, the frozen `.exe` works end-to-end. Open a PR (or merge to `main` directly per the project's existing flow).
