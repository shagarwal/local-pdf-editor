# PDF Edit Tool — Design

**Date:** 2026-05-06
**Status:** Approved, ready for implementation planning
**Scope:** Add a fifth tool to Folio, "Edit PDF", that lets the user add text, freehand pen strokes, shapes, and images to any page of an opened PDF, with full undo/redo and copy/paste, and save the result as a new PDF.

---

## 1. Goals & non-goals

**Goals**
- Add text, freehand strokes, 7 shapes, and images to any page of a PDF.
- Edits are written as native PDF objects (text remains selectable/searchable; drawings stay crisp at any zoom).
- Edits remain mutable on the canvas after creation: re-select, resize, restyle, delete.
- Free-angle image rotation.
- Full undo/redo across the session, including across pages.
- Copy / cut / paste of any single edit, on the same page or to a different page.
- Save the edited document as a new PDF (Save As).

**Non-goals (deliberate YAGNI)**
- Multi-select and marquee-drag selection.
- OS clipboard interop (the edit clipboard is internal to the running app).
- Saving an in-progress edit session (`.folio` sidecar) — re-open the source PDF to edit again.
- Z-order controls beyond "added later = on top".
- Eraser tool (delete + redraw covers the use case).
- Page rotation in this tool (Custom Combine already does it).
- Encrypted-PDF editing (read-only support: friendly error toast).

---

## 2. High-level architecture

A new fifth tool **"Edit"** added to the sidebar (`extract`, `combine`, `custom`, `convert`, **`edit`**). Same shell pattern as the existing four: a single `EditView(QWidget)` registered in `ui/views/edit.py` and added to the QStackedWidget in `ui/shell.py`.

The view has three columns:

1. **Left rail (~220px)** — thumbnail navigator. Same visual treatment as the Extract view's thumbnail grid, but here clicking a thumbnail loads that page into the centre canvas. A small badge on each thumbnail shows that page's edit count.
2. **Centre canvas** — a `QGraphicsView` + `QGraphicsScene` displaying the current page rendered via `fitz.get_pixmap` as a background, with editable items (text/strokes/shapes/images) layered on top as `QGraphicsItem` subclasses. Pan + zoom on the canvas.
3. **Right rail (~280px)** — tool palette + properties panel. Top half: 5 tool buttons (Select, Text, Pen, Shapes ▾, Image). Bottom half: properties for the currently-selected tool or item (font/size/colour for text, stroke width/colour for pen, etc.).

Above the canvas: a slim toolbar with **Open PDF**, **Save As…**, **Undo**, **Redo**, page X/Y, zoom controls.

**Two new modules:**
- `ui/views/edit.py` — the view, scene, tool palette, custom QGraphicsItem subclasses.
- `backend/pdf_edit.py` — pure flattening logic that takes the per-page edit lists and produces a PDF via PyMuPDF.

---

## 3. Editable items + scene model

Four custom `QGraphicsItem` subclasses, each carrying enough state to be re-rendered onto the PDF later:

- **`TextBoxItem`** — bounding rect, text string, font family (one of the curated set), font size in points, weight, italic, colour. Editable in place: double-click → text caret, click+drag a corner handle → resize the box (text re-wraps), drag the body → move. Box stays after typing — clicking it again re-selects.
- **`StrokeItem`** — list of (x, y) points captured during the drag, stroke colour, stroke width. Renders as a smoothed `QPainterPath` (Catmull-Rom or simple Bezier smoothing). Selectable as a single object after the stroke ends. Resizable as a unit.
- **`ShapeItem`** — one variant per shape (rectangle, ellipse, rounded-rect, line, arrow, triangle, star). Stores: bounding rect, shape kind, stroke colour, stroke width, fill colour or `None`. Drag-create on the canvas, then resize via 8 handles.
- **`ImageItem`** — wraps a `QGraphicsPixmapItem`. Stores: source bytes (always — see §6), rect, rotation in degrees. Eight resize handles + a rotation handle above the top edge.

**Common base.** All four inherit from an `EditableItem` base that owns the bounding rect, the eight resize handles, and (optionally) the rotation handle. Each subclass paints its content inside that rect.

**Per-page state.** The scene holds `page_index → list[EditableItem]`. Switching pages swaps the displayed items via `scene.removeItem` / `scene.addItem` — items live in Python regardless of whether they're currently on screen.

**Coordinate space.** Items live in scene coordinates that match the rendered page bitmap (default 144 DPI). On save, scene px → PDF points using the page's known PDF rect. Zoom is a `QGraphicsView` transform — it does not affect stored coordinates.

---

## 4. Undo / redo command stack

A single `EditCommand` interface, one stack per `EditView` instance:

```python
class EditCommand:
    def do(self) -> None: ...
    def undo(self) -> None: ...
```

Six concrete commands cover every mutation:

- `AddItemCmd(page, item)` — `do` inserts into the page's item list and adds to the scene; `undo` removes.
- `RemoveItemCmd(page, item)` — inverse of the above.
- `MoveItemCmd(item, old_pos, new_pos)` — set position; symmetric.
- `ResizeItemCmd(item, old_rect, new_rect)` — set rect; symmetric. Image rotation reuses this shape with `(old_rotation, new_rotation)`.
- `EditTextCmd(item, old_text, new_text)` — flips the string; symmetric.
- `StylePropCmd(item, prop_name, old_value, new_value)` — generic colour / font / stroke-width / weight changes via `setattr`. Avoids one command class per property.

**Coalescing.** Two cases need it or the stack fills with junk:
- Drag-move and drag-resize emit one command at the end of the gesture (mouse-release), not per-pixel.
- Typing in a text box emits one `EditTextCmd` when focus leaves the box (not per keystroke).

**Stack mechanics.** `undo_stack` and `redo_stack` are plain Python lists. Pushing a new command clears `redo_stack`. `Ctrl+Z` and `Ctrl+Y` / `Ctrl+Shift+Z` are wired through `QShortcut` on the `EditView`. Toolbar Undo/Redo buttons are enabled/disabled based on stack lengths.

**Cross-page.** The stack is global across pages — undoing an action that happened on page 3 while you're on page 1 jumps the view to page 3 first, then performs the undo. Avoids the confusing "where did my undo go" feel.

---

## 5. Backend — flatten edits to PDF

A new pure module `backend/pdf_edit.py` mirrors the style of `pdf_ops.py` — no Qt imports, takes plain dicts, raises on failure.

**Public entry point:**

```python
def apply_edits(
    source_path: str,
    edits_by_page: dict[int, list[dict]],   # 0-based page → list of edit dicts
    output_path: str,
) -> None
```

Each edit dict is a serialised form of one `EditableItem` — `{"kind": "text" | "stroke" | "shape" | "image", ...kind-specific fields...}`. The `EditView` owns the conversion from `EditableItem` → dict; the backend never sees Qt types.

**Coordinate mapping.** The scene renders the page at a known DPI (default 144). For each page:

- `pdf_rect = page.rect` (PyMuPDF, in points)
- `scale = pdf_rect.width / scene_width`
- Every `(x, y, w, h)` in the edit dict is multiplied by `scale`. Y axis matches PDF's top-left origin (PyMuPDF, unlike raw PDF, uses top-left).

**Per-kind dispatch:**

- `text` → `page.insert_textbox(rect, text, fontsize=..., fontname=..., color=..., fontfile=<path-to-bundled-ttf>)`. PyMuPDF embeds + subsets the font automatically.
- `stroke` → `page.draw_polyline(points, color=..., width=...)` after applying the same Catmull-Rom smoother used for canvas preview.
- `shape` → one of `page.draw_rect / draw_oval / draw_line` etc. Rounded-rect uses `draw_rect` with `radius=`. Arrow = `draw_line` + a small filled triangle at the head; triangle = `draw_polyline(closed=True)`; star = points computed from the bounding rect. Stroke + fill colours pass straight through.
- `image` → `page.insert_image(rect, stream=<bytes>, rotate=degrees)`. Uses `stream=` so we never depend on the original file path still existing at save time.

**Pages with no edits** are written unchanged via PyMuPDF's normal save.

**Save flow on the UI side.** `EditView.on_save_clicked()` → `QFileDialog.getSaveFileName` (suggested name `<original>_edited.pdf`) → background `QThread` runs `apply_edits` → toast on success, error dialog on failure. Same threading pattern as the existing Convert view.

---

## 6. Copy / cut / paste

**Internal app clipboard.** A single slot on the `EditView` holding a deep-copy snapshot of one item (the same dict form used by the backend save). Lives only inside the running app — no OS clipboard interop, no cross-session persistence.

**Three new commands wired to standard shortcuts and a right-click menu:**

- **Ctrl+C / "Copy"** — serialise the currently selected item into the clipboard slot. Item stays where it is.
- **Ctrl+X / "Cut"** — copy + push a `RemoveItemCmd` (undoable; redo stack reverses cleanly).
- **Ctrl+V / "Paste"** — deserialise the clipboard, push an `AddItemCmd` that adds the new item to the **currently displayed page** (could be the same page or a different one), positioned 20 px down-and-right of the source so it doesn't sit on top of the original. Repeated pastes nudge another 20 px each time.

**Image data.** When an `ImageItem` is copied, the clipboard snapshot holds the image bytes inline (read at copy time), not just a path. That way paste still works if the user later moves/deletes the source image, and cross-page paste does not need to re-resolve a path. (This is also why `ImageItem` always stores bytes — §3.)

**Single-select only for now.** Multi-select copy is explicitly out of scope; can be added later by changing the clipboard slot to a list and adding marquee selection.

---

## 7. Fonts, sidebar wiring, miscellany

### Curated font set

Bundled in `resources/fonts/edit/` (separate subdir so they're not confused with UI fonts). Six families covering common cases:

- **Inter** (sans, regular + bold + italic) — already on disk for UI.
- **Instrument Serif** (serif, regular + italic) — already on disk.
- **JetBrains Mono** (mono, regular + bold) — already on disk.
- **Helvetica-equivalent** — bundle a metrically-compatible open clone (e.g. *TeX Gyre Heros*).
- **Times-equivalent** — *TeX Gyre Termes*.
- **Courier-equivalent** — *TeX Gyre Cursor*.

Each family is registered in a small `EDIT_FONTS` list (display name + path-to-ttf + supported weights) so the font dropdown and the backend share one source of truth. PyMuPDF gets the path via `fontfile=`; the canvas preview gets a `QFont` loaded through `QFontDatabase.addApplicationFont`.

### Sidebar wiring

Add `("edit", "Edit PDF", "edit")` to the `TOOLS` tuple in `ui/sidebar.py`. Add an `"edit"` entry to `_TOOL_IDS` in `ui/shell.py` and register `EditView` alongside the others. Add a pencil-or-pen icon to `ui/icons.py` (one new SVG path string, same pattern as existing icons). Active-tool persistence keys off the same `QSettings` machinery already in place.

### Tokens

Reuse the existing palette — accent for the active tool button, paper colours for the canvas background, ink colours for handles. Add one new `tokens.HANDLE_BLUE` for selection handles (a soft blue that reads against any page content). No new font tokens.

### Errors / edge cases

- Encrypted source PDFs → catch `pypdf` / `fitz` exceptions, show a toast.
- Image insert with an unsupported file type → file-dialog filter restricts to PNG/JPG/JPEG/BMP/TIFF up front.
- Empty edit lists on save → still produces output (an unchanged copy); we don't gate on "did they edit anything".

---

## 8. Testing

Following the existing convention (`backend/_smoke_test.py` — plain `assert`s, no pytest), with two new files.

### `backend/_edit_smoke_test.py` — automated end-to-end

Exercises `apply_edits` with no UI:

1. **Text** — write a 2-page PDF, apply a `text` edit on page 1, save, reopen with `pypdf`, assert `extract_text()` on page 1 contains the inserted string.
2. **Stroke** — apply a 5-point stroke, reopen with `fitz`, render to image, assert stroke pixels exist (luminance differs from background within the stroke bbox).
3. **Each shape kind** — for each of the 7 shapes, apply one edit, render, assert non-uniform luminance inside the shape's bbox. Catches a typo'd dispatch table.
4. **Image** — apply an `image` edit with a known PNG and 30° rotation, render the page, assert the inserted image's bounding box has non-background content.
5. **Coordinate mapping** — insert a text box at known scene coordinates, reopen the PDF, parse `/Contents` to assert the text appears in the expected PDF-points rect (within 1pt tolerance).
6. **Multi-page** — edits on pages 0 and 2 of a 3-page PDF; assert page 1 is unchanged byte-for-byte against a baseline copy.
7. **No edits** — empty `edits_by_page` produces a valid PDF identical in page count to the source.
8. **Unsupported image format** — assert raises a clear `ValueError` rather than crashing in `fitz`.

### `ui/views/_edit_ux_checklist.md` — manual UX checklist

Run before each release. Things automation can't usefully cover:

1. **Text tool** — click on canvas → cursor appears → type → text shows in chosen font/size/colour. Click outside → box deselects but persists. Click again → handles reappear. Drag corner → box resizes, text re-wraps. Change font in right rail with text selected → font updates immediately.
2. **Pen tool** — drag across canvas → line follows cursor smoothly, no visible lag at typical speed. Release → stroke becomes a single selectable item. Change colour mid-session → next stroke uses new colour, previous strokes unchanged.
3. **Shapes** — for each of the 7 shapes: select shape, click+drag on canvas, release, verify shape is selected with handles. Drag a corner handle in each direction → shape resizes correctly (not flipped or warped). Change stroke colour, fill colour, stroke width → shape updates live.
4. **Image** — click "Add Image" → file dialog → select PNG → image appears at default size in canvas centre. Drag corner → resizes. Drag rotation handle → rotates, snapping to 0/45/90/etc. on Shift-hold (if we add snapping). Save and reopen the PDF → image appears at correct position, size, rotation.
5. **Multi-page** — edit page 1, click thumbnail of page 3, edit page 3, click back to page 1 → page 1's edits are still there. Thumbnail badge updates to show edited pages.
6. **Undo / redo** — perform 5 different edits, hit Ctrl+Z 5 times → all reverse in order. Hit Ctrl+Y 3 times → first 3 reapply. Make a new edit → redo stack clears (Ctrl+Y is now a no-op).
7. **Cross-page undo** — edit on page 3, switch to page 1, hit Ctrl+Z → view jumps to page 3 and the edit reverses.
8. **Copy / paste** — select an item, Ctrl+C, Ctrl+V → duplicate appears offset down-and-right. Ctrl+V again → another duplicate, further offset. Switch pages, Ctrl+V → paste lands on the new page.
9. **Cut** — Ctrl+X removes the item; Ctrl+V restores it (possibly on another page).
10. **Save** — Save As → file dialog → save → toast appears → reopen the saved PDF in a different viewer (Edge, Acrobat) → all edits visible, text searchable in the viewer's find.
11. **Tool switching** — switch to another Folio tool, come back to Edit → the open document and edits are preserved.
12. **Zoom + pan** — zoom in via toolbar or Ctrl+scroll, place a text box, zoom out → box stays in the right place on the page.
13. **Encrypted PDF** — open a password-protected PDF → friendly toast, no stack trace.

---

## 9. Build process

Identical to the current process, no new commands:

```bash
pip install -r requirements.txt
pip install pyinstaller
pyinstaller "PDF Editor.spec"
# Output: dist/PDF Editor.exe
```

The spec already does `datas += [('resources/fonts', 'resources/fonts')]` recursively, so the new `resources/fonts/edit/` subdir is bundled automatically. **One spec change may be needed:** add a hidden import for any rarely-used PyMuPDF subsymbol that PyInstaller's static analysis misses (we'll know during the first frozen-build smoke test). No new top-level deps — `requirements.txt` stays at `PySide6 / pypdf / pymupdf / Pillow`.

After building, run the manual UX checklist (§8) against the frozen `.exe` to catch anything that only breaks under PyInstaller (font loading, PyMuPDF resource paths, etc.).

---

## 10. README updates

Add an **Edit PDF** section between Custom Combine and Convert to PDF (matching the existing tone — short, screenshot-anchored):

> ### Edit PDF
> Open a PDF and annotate it with text, freehand pen strokes, shapes, and images. Edits become real PDF objects — text stays selectable and searchable, drawings stay crisp at any zoom. Multi-page navigator on the left, tool palette on the right. Full undo/redo, copy/paste between pages, free-angle image rotation. Save as a new PDF when you're done.
>
> ![Edit PDF](screenshots/edit-pdf.png)

Plus one bullet in the top-of-readme highlights:

> Edit PDFs in place — add text, draw freehand, shapes, and images, all written as real PDF objects.

Screenshot lives at `screenshots/edit-pdf.png`, captured manually after the feature ships.

---

## 11. File-by-file change summary

| File | Change |
|---|---|
| `ui/views/edit.py` | **NEW** — `EditView`, scene, custom items, tool palette, command stack, copy/paste. |
| `backend/pdf_edit.py` | **NEW** — `apply_edits(source_path, edits_by_page, output_path)`. |
| `backend/_edit_smoke_test.py` | **NEW** — automated tests (§8). |
| `ui/views/_edit_ux_checklist.md` | **NEW** — manual UX checklist (§8). |
| `ui/sidebar.py` | Add `("edit", "Edit PDF", "edit")` to `TOOLS`. |
| `ui/shell.py` | Add `"edit"` to `_TOOL_IDS`; register `EditView`. |
| `ui/icons.py` | Add `"edit"` icon (pencil). |
| `ui/tokens.py` | Add `HANDLE_BLUE`. |
| `resources/fonts/edit/` | **NEW** — six bundled font families (§7). |
| `PDF Editor.spec` | Possibly add a PyMuPDF hidden import (TBD on first frozen build). |
| `README.md` | Add Edit PDF section + highlight bullet (§10). |
