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
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# Import SCENE_DPI from the backend so the canvas DPI matches the constant the
# backend uses to interpret edit coordinates when saving (Phase 10). Hard-coding
# 144 in two places would be a recipe for silent miscalibration.
from backend.pdf_edit import SCENE_DPI

from .. import tokens
from ..toast import show_toast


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
        self._view = QGraphicsView(self._scene, self)
        # Light-grey "table" colour around the rendered page. Distinguishes
        # the page bounds from the surrounding workspace.
        self._view.setBackgroundBrush(Qt.GlobalColor.lightGray)
        return self._view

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
