"""
Edit PDF tool view.

Three-column layout: thumbnail rail (left) | canvas (centre) | tool palette (right).
A slim toolbar above the canvas exposes Open / Save As / Undo / Redo and a
"page X / Y" indicator.

Phase 2 scope: open a PDF, render the current page into a QGraphicsScene as the
background pixmap, populate a thumbnail rail, allow click-to-switch between
pages. Save / Undo / Redo are present but disabled — they get wired up by the
command-stack work in Phases 8 and 10.
"""
from __future__ import annotations

import fitz
from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

# Import SCENE_DPI from the backend so the canvas DPI matches the constant the
# backend uses to interpret edit coordinates when saving (Phase 10). Hard-coding
# 144 in two places would be a recipe for silent miscalibration.
from backend.pdf_edit import SCENE_DPI

from .. import tokens
from ..toast import show_toast


# Curated font list for the Text tool's properties panel. This is also the
# authoritative list the backend serialisation will reference in Phase 9/10
# (each TextBoxItem's font_family is round-tripped on save). Keeping it as a
# module-level constant means a future "bundle more fonts" task only has one
# place to update.
#
# Phase 4 ships only the three families currently bundled under
# resources/fonts/: Inter, Instrument Serif, JetBrains Mono. The original
# plan also listed the TeX Gyre triple, but the bundled-fonts task (0.3) was
# skipped — Qt will fall back gracefully if the user picks an unmatched name,
# but listing names we don't actually ship would be misleading.
EDIT_FONTS = [
    "Inter",
    "Instrument Serif",
    "JetBrains Mono",
]


class _TextPropertiesPanel(QWidget):
    """Right-rail panel shown when exactly one TextBoxItem is selected.

    Three controls — font family (dropdown), size (spinbox 8..96), colour
    (button → QColorDialog). Each control is wired directly to the item's
    setter, so changes are immediately visible on the canvas. We do NOT
    funnel these through a command stack here; Phase 8 will wrap each
    mutation in a Cmd later.
    """

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self._item = item

        lay = QVBoxLayout(self)
        # Top margin only — the panel sits below the tool buttons inside the
        # palette, and a 12px gap separates it visually from them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Font family ---------------------------------------------------------
        lay.addWidget(QLabel("Font", self))
        self._family = QComboBox(self)
        self._family.addItems(EDIT_FONTS)
        # If the item's family isn't in EDIT_FONTS (e.g. loaded from disk in
        # a future phase with a now-removed font), setCurrentText silently
        # leaves the combobox unchanged — that's fine, the user can pick a
        # new family and the item will update accordingly.
        self._family.setCurrentText(item.font_family())
        self._family.currentTextChanged.connect(item.set_font_family)
        lay.addWidget(self._family)

        # Size (pt) -----------------------------------------------------------
        lay.addWidget(QLabel("Size", self))
        self._size = QSpinBox(self)
        self._size.setRange(8, 96)
        self._size.setValue(int(item.font_size_pt()))
        # Lambda widens int → float because the item stores size as float
        # (so we can support fractional pt sizes from a future slider UI).
        self._size.valueChanged.connect(lambda v: item.set_font_size_pt(float(v)))
        lay.addWidget(self._size)

        # Colour --------------------------------------------------------------
        self._color_btn = QPushButton("Colour…", self)
        self._color_btn.clicked.connect(self._pick_color)
        lay.addWidget(self._color_btn)

        # Trailing stretch keeps controls packed at the top of the panel,
        # matching the visual layout of the tool buttons above.
        lay.addStretch(1)

    def _pick_color(self) -> None:
        # QColorDialog.getColor blocks until the user picks or cancels. An
        # invalid QColor (cancel pressed) leaves the item's colour unchanged.
        c = QColorDialog.getColor(self._item.color(), self, "Text colour")
        if c.isValid():
            self._item.set_color(c)


class _Canvas(QGraphicsView):
    """QGraphicsView subclass that distinguishes "clicked empty area" from
    "clicked an existing item".

    The text tool needs the former to spawn a new TextBoxItem at the click
    point, but should never spawn a box on top of an existing item (the user
    is selecting/dragging that item, not creating a new one). We emit
    `canvas_clicked` only when the click hits empty area — defined as
    nothing-at-all OR the background pixmap (which lives at zValue -1000,
    well below the -500 cutoff).

    The keyPressEvent override (Task 4.3) routes typed characters into the
    currently-selected TextBoxItem. We implement it on the view rather than
    on the item itself because QGraphicsItem subclasses don't receive key
    events unless they have keyboard focus, and giving a graphics item
    focus inside a QGraphicsScene is fiddly — easier to have the view
    capture all keys and dispatch.
    """

    canvas_clicked = Signal(QPointF)

    def mousePressEvent(self, e):
        # Translate the viewport-space click into scene coords, then probe
        # what (if anything) is under it. self.transform() gives Qt the
        # current view transform so hit-testing works at any zoom level.
        scene_pt = self.mapToScene(e.pos())
        item = self.scene().itemAt(scene_pt, self.transform())
        # zValue() < -500 → background pixmap (set to -1000 in
        # _render_current_page). Treat it as "empty area" so clicks on the
        # page itself can create text boxes.
        if item is None or item.zValue() < -500:
            self.canvas_clicked.emit(scene_pt)
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        """Route typed keys into the currently-selected TextBoxItem.

        Why on the view, not the item: QGraphicsItems only get key events
        when they explicitly have keyboard focus, and managing focus inside
        a QGraphicsScene is fiddly (focus needs to flip to the new box on
        creation, back to the view when an item is hidden, etc.). It's
        simpler for the view to capture all keys and forward them to whichever
        text box is currently in `selectedItems()`.
        """
        from .edit_items import TextBoxItem

        sel = [it for it in self.scene().selectedItems() if isinstance(it, TextBoxItem)]
        if sel:
            t = sel[0]
            if e.key() == Qt.Key.Key_Backspace:
                # Slice off the last char — works fine on empty string too
                # (""[:-1] == ""), so backspace on an empty box is a no-op
                # rather than a crash.
                t.set_text(t.text()[:-1])
            elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                t.set_text(t.text() + "\n")
            elif e.text() and e.text().isprintable():
                # e.text() is the literal printable string for the key
                # (handles shift/altgr correctly). isprintable() filters out
                # control characters that would otherwise render as boxes.
                t.set_text(t.text() + e.text())
            else:
                # Modifier-only / arrow / function keys — let the base class
                # handle them so we don't swallow tab-traversal, ctrl-X, etc.
                super().keyPressEvent(e)
            return
        super().keyPressEvent(e)


class EditView(QWidget):
    """Skeleton EditView — three columns plus toolbar.

    Subsequent tasks (2.3, 2.4) fill in page rendering and the thumbnail rail.
    The tool palette stays empty until Phase 3 introduces tool buttons.
    """

    def __init__(self) -> None:
        super().__init__()
        # PAPER_2 matches the canvas-background tone used elsewhere in Folio
        # (Convert, Custom Combine), keeping the visual language consistent.
        self.setStyleSheet(f"background: {tokens.PAPER_2};")

        # Document state. Filled in by `_open_pdf` (Task 2.3).
        self._source_path: str | None = None
        self._page_count: int = 0
        self._current_page: int = 0

        # Per-page edit lists, keyed by 0-based page index. Populated by
        # later phases when the user actually creates edits; kept here so
        # the thumbnail rail can show "N edits" badges in a future task.
        self._edits: dict[int, list] = {}

        # Thumbnail buttons in left-rail order. Cleared on every reopen.
        self._thumb_buttons: list[QPushButton] = []

        # Active tool id ("select" / "text" / "pen" / "shapes" / "image").
        # Default = "select" matches the checked button in the palette.
        # Per-tool behaviour is wired up in Phases 4–7; for now this is just
        # state that the canvas's mouse handlers will eventually read from.
        self._active_tool: str = "select"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_toolbar())

        # Body row: rail | canvas | palette. Canvas takes all remaining width.
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_thumbnail_rail())
        body.addWidget(self._build_canvas(), 1)
        body.addWidget(self._build_tool_palette())
        root.addLayout(body, 1)

        # Selection-driven property panel swap (Task 4.4). Connecting *after*
        # _build_canvas + _build_tool_palette have run guarantees both the
        # scene and the palette layout exist by the time the signal could
        # fire. Wiring the slot also covers the empty-selection case (no
        # TextBoxItem selected → we install an empty placeholder), which
        # gracefully handles _scene.clear() during page switches as well.
        self._scene.selectionChanged.connect(self._on_selection_changed)

    # ── Toolbar ──────────────────────────────────────────────────────────────
    def _build_toolbar(self) -> QWidget:
        """Slim top bar: Open / Save / Undo / Redo / page indicator."""
        bar = QWidget(self)
        bar.setFixedHeight(44)
        bar.setStyleSheet(
            f"background: {tokens.PAPER}; border-bottom: 1px solid {tokens.RULE};"
        )
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(8)

        self._open_btn = QPushButton("Open PDF…", bar)
        self._open_btn.clicked.connect(self._on_open_clicked)
        lay.addWidget(self._open_btn)

        # Save / Undo / Redo are scaffolded disabled — wiring lands in Phase 8 and 10.
        self._save_btn = QPushButton("Save As…", bar)
        self._save_btn.setEnabled(False)
        lay.addWidget(self._save_btn)

        self._undo_btn = QPushButton("Undo", bar)
        self._undo_btn.setEnabled(False)
        self._redo_btn = QPushButton("Redo", bar)
        self._redo_btn.setEnabled(False)
        lay.addWidget(self._undo_btn)
        lay.addWidget(self._redo_btn)

        lay.addStretch(1)

        self._page_label = QLabel("— / —", bar)
        lay.addWidget(self._page_label)

        return bar

    # ── Thumbnail rail ───────────────────────────────────────────────────────
    def _build_thumbnail_rail(self) -> QWidget:
        """Scrollable column of page thumbnails.

        Each thumbnail is a QPushButton showing a small render of the page
        plus its 1-based page number. Clicking switches the canvas page.
        """
        self._thumbs_outer = QScrollArea(self)
        self._thumbs_outer.setFixedWidth(220)
        self._thumbs_outer.setWidgetResizable(True)
        self._thumbs_outer.setStyleSheet(f"background: {tokens.PAPER};")

        self._thumbs_inner = QWidget()
        self._thumbs_layout = QVBoxLayout(self._thumbs_inner)
        self._thumbs_layout.setContentsMargins(8, 8, 8, 8)
        self._thumbs_layout.setSpacing(6)
        # Trailing stretch keeps thumbnails packed at the top instead of
        # spreading vertically. _populate_thumbnails inserts buttons before it.
        self._thumbs_layout.addStretch(1)

        self._thumbs_outer.setWidget(self._thumbs_inner)
        return self._thumbs_outer

    def _populate_thumbnails(self) -> None:
        """Build one button per page using a low-DPI fitz render.

        Renders at matrix=0.25 (~25% of screen DPI), which is plenty for a
        220-px-wide rail and keeps the open-PDF latency low even on long
        documents.
        """
        # Tear down any existing buttons before rebuilding (e.g. on reopen).
        for b in self._thumb_buttons:
            b.deleteLater()
        self._thumb_buttons = []
        # Drop everything except the trailing stretch (which lives at index
        # count()-1 after every insert below).
        while self._thumbs_layout.count() > 1:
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
                # Cheap render — just enough fidelity for the rail. 0.25x of
                # 72 DPI ≈ 18 DPI, which renders an A4 page to ~150 px wide.
                mat = fitz.Matrix(0.25, 0.25)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                qimg = ImageQt(img)
                pm = QPixmap.fromImage(qimg)

                btn = QPushButton(f"  Page {i + 1}", self._thumbs_inner)
                btn.setIconSize(pm.size())
                btn.setIcon(QIcon(pm))
                # Capture `i` by default arg — Python late-binds loop vars
                # inside lambdas, which would otherwise give every button
                # the final page index.
                btn.clicked.connect(lambda _=False, idx=i: self._switch_page(idx))
                # Insert before the trailing stretch.
                self._thumbs_layout.insertWidget(
                    self._thumbs_layout.count() - 1, btn
                )
                self._thumb_buttons.append(btn)
        finally:
            doc.close()

    def _switch_page(self, idx: int) -> None:
        """Switch the canvas to page `idx` (0-based). No-op if already there."""
        if idx == self._current_page or not (0 <= idx < self._page_count):
            return
        self._current_page = idx
        self._render_current_page()
        self._refresh_page_label()

    # ── Canvas (filled in Task 2.3) ──────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        self._scene = QGraphicsScene(self)
        # Use the _Canvas subclass instead of plain QGraphicsView so we get
        # the canvas_clicked signal (empty-area clicks) and, in Task 4.3,
        # keyboard capture for the selected text box.
        self._view = _Canvas(self._scene, self)
        self._view.canvas_clicked.connect(self._on_canvas_clicked)
        # Light-grey "table" colour around the rendered page. Distinguishes
        # the page bounds from the surrounding workspace.
        self._view.setBackgroundBrush(Qt.GlobalColor.lightGray)
        return self._view

    def _on_canvas_clicked(self, pt: QPointF) -> None:
        """Empty-area click handler. Currently only the Text tool reacts —
        future phases (Pen / Shapes / Image) will start their own gestures
        here, but Phase 4 keeps it text-only."""
        if self._active_tool == "text":
            # Local import to avoid pulling edit_items into module load —
            # also dodges any future import-cycle risk.
            from .edit_items import TextBoxItem

            # 200×40 default rect anchored at the click. Wide enough to type
            # a short phrase without wrapping; the user can resize via the
            # corner handles (Phase 3) if they want a different shape.
            rect = QRectF(pt.x(), pt.y(), 200, 40)
            item = TextBoxItem(rect)
            self._scene.addItem(item)
            # Track the new item in the per-page edit list so future phases
            # (page switch, save) can find it. setdefault keeps the rest of
            # the per-page state intact if other items already live here.
            self._edits.setdefault(self._current_page, []).append(item)
            item.setSelected(True)
            # Move keyboard focus to the view so subsequent typed keys land
            # in our keyPressEvent (added in Task 4.3) rather than the
            # surrounding chrome (toolbar buttons, etc.).
            self._view.setFocus()

    # ── Tool palette ─────────────────────────────────────────────────────────
    def _build_tool_palette(self) -> QWidget:
        """Right rail — 5 exclusive tool toggle buttons + a properties area.

        The buttons are managed by a single QButtonGroup with `exclusive=True`
        so exactly one is checked at any moment. "Select" starts checked
        because that's the default mode (no tool active = drag/select items).

        The Shapes button literally includes "▾" in its label as a hint that
        it'll open a popup menu in Phase 6 — for now it just sets the active
        tool like the others. The empty `_props_panel` widget below the
        buttons is a placeholder; per-tool property panels swap in via later
        phases (text font/size/colour, pen width/colour, etc.).
        """
        self._palette = QWidget(self)
        self._palette.setFixedWidth(280)
        self._palette.setStyleSheet(f"background: {tokens.PAPER};")
        lay = QVBoxLayout(self._palette)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(6)

        # Exclusive button group ensures the checked-state radio behaviour
        # without us having to manually uncheck siblings.
        self._tool_group = QButtonGroup(self._palette)
        self._tool_group.setExclusive(True)

        # (id, label) pairs in display order. The "▾" on Shapes is part of
        # the label intentionally — Phase 6 turns it into a real menu.
        tools = [
            ("select", "Select"),
            ("text", "Text"),
            ("pen", "Pen"),
            ("shapes", "Shapes ▾"),
            ("image", "Image"),
        ]
        for tool_id, label in tools:
            btn = QPushButton(label, self._palette)
            btn.setCheckable(True)
            # Default-arg trick captures `tool_id` per iteration — without it,
            # every lambda would close over the final loop value.
            btn.clicked.connect(
                lambda _checked=False, t=tool_id: self._on_tool_changed(t)
            )
            self._tool_group.addButton(btn)
            lay.addWidget(btn)
            if tool_id == "select":
                btn.setChecked(True)

        # Properties area placeholder. Later phases swap content in here
        # depending on the active tool / selected item — for now it's just
        # an empty filler with stretch=1 so the buttons stay packed at the
        # top of the rail.
        self._props_panel = QWidget(self._palette)
        lay.addWidget(self._props_panel, 1)

        return self._palette

    def _on_tool_changed(self, tool_id: str) -> None:
        """Update the active tool. Per-tool wiring lands in Phases 4–7.

        Kept as its own method (rather than a lambda assigning to
        `self._active_tool` directly) so the later phases have an obvious
        hook point for swapping in a property panel, attaching scene event
        filters, etc.
        """
        self._active_tool = tool_id

    # ── Selection → properties panel swap ────────────────────────────────────
    def _on_selection_changed(self) -> None:
        """Swap the right-rail props area based on the current selection.

        Single TextBoxItem selected → install a `_TextPropertiesPanel` for it.
        Anything else (zero, multi, or non-text selection) → install a fresh
        empty QWidget placeholder so the rail keeps its layout.

        We always do exactly one widget swap per call: figure out the new
        widget, remove + delete the old one, insert the new one. The plan's
        original snippet did the swap twice in the text-selected branch
        (creating an empty placeholder and then immediately replacing it
        with the panel), which is harmless but leaks two QWidgets per
        selection change. This version replaces once.
        """
        # Local import keeps edit_items lazy (avoids any future circulars).
        from .edit_items import TextBoxItem

        sel = self._scene.selectedItems()
        # Decide what should occupy the slot. None of the predicate checks
        # mention the active tool — the design says the panel shows whenever
        # a TextBoxItem is the sole selection, regardless of which tool is
        # checked. (Selecting a text box from the Pen tool, for instance,
        # still shows its props.)
        if len(sel) == 1 and isinstance(sel[0], TextBoxItem):
            new_panel: QWidget = _TextPropertiesPanel(sel[0], self._palette)
        else:
            new_panel = QWidget(self._palette)

        # Single, clean swap. layout.replaceWidget would also work, but
        # remove + delete + add is unambiguous about widget lifetimes.
        layout = self._palette.layout()
        old = self._props_panel
        if old is not None:
            layout.removeWidget(old)
            old.deleteLater()
        self._props_panel = new_panel
        layout.addWidget(new_panel, 1)

    # ── Open handler ─────────────────────────────────────────────────────────
    def _on_open_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open PDF", "", "PDF files (*.pdf)"
        )
        if not path:
            return
        self._open_pdf(path)

    def _open_pdf(self, path: str) -> None:
        """Open `path`, validate it via fitz, then render page 0.

        Errors (corrupt file, encrypted, not a PDF, …) surface as an error toast
        instead of crashing — fitz raises a generic Exception so we catch broadly.
        """
        try:
            doc = fitz.open(path)
            self._page_count = len(doc)
            doc.close()
        except Exception as exc:  # fitz raises plain Exception subclasses
            show_toast(self, f"Could not open PDF: {exc}", kind="error")
            return

        self._source_path = path
        self._current_page = 0
        # Save will eventually be wired in Phase 10; enabling the button here
        # signals to the user that a document is loaded and ready to be saved.
        self._save_btn.setEnabled(True)
        self._populate_thumbnails()
        self._render_current_page()
        self._refresh_page_label()

    def _refresh_page_label(self) -> None:
        if self._page_count == 0:
            self._page_label.setText("— / —")
        else:
            # 1-based for humans; internal state stays 0-based.
            self._page_label.setText(f"{self._current_page + 1} / {self._page_count}")

    def _render_current_page(self) -> None:
        """Render the current page via fitz at SCENE_DPI and install as
        the scene's background pixmap (zValue -1000 so future edit items
        always paint on top)."""
        if self._source_path is None:
            return

        doc = fitz.open(self._source_path)
        try:
            page = doc[self._current_page]
            # SCENE_DPI / 72 because fitz's default coordinate space is points
            # (72 DPI). Matching the backend constant keeps later edit-coords
            # in lock-step with what apply_edits() expects.
            mat = fitz.Matrix(SCENE_DPI / 72, SCENE_DPI / 72)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        finally:
            doc.close()

        # ImageQt yields a QImage backed by the PIL buffer — wrap it in a
        # QPixmap to detach from PIL's lifetime before adding to the scene.
        qimg = ImageQt(img)
        pm = QPixmap.fromImage(qimg)

        self._scene.clear()
        bg = self._scene.addPixmap(pm)
        bg.setZValue(-1000)  # always behind any future edit items
        self._scene.setSceneRect(0, 0, pm.width(), pm.height())
        self._view.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
