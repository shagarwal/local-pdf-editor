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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import tokens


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

    # ── Thumbnail rail (filled in Task 2.4) ──────────────────────────────────
    def _build_thumbnail_rail(self) -> QWidget:
        self._thumbs = QWidget(self)
        self._thumbs.setFixedWidth(220)
        self._thumbs.setStyleSheet(f"background: {tokens.PAPER};")
        return self._thumbs

    # ── Canvas (filled in Task 2.3) ──────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        self._scene = QGraphicsScene(self)
        self._view = QGraphicsView(self._scene, self)
        # Light-grey "table" colour around the rendered page. Distinguishes
        # the page bounds from the surrounding workspace.
        self._view.setBackgroundBrush(Qt.GlobalColor.lightGray)
        return self._view

    # ── Tool palette (filled by Phase 3+) ────────────────────────────────────
    def _build_tool_palette(self) -> QWidget:
        self._palette = QWidget(self)
        self._palette.setFixedWidth(280)
        self._palette.setStyleSheet(f"background: {tokens.PAPER};")
        return self._palette

    # ── Open handler ─────────────────────────────────────────────────────────
    def _on_open_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open PDF", "", "PDF files (*.pdf)"
        )
        if not path:
            return
        self._open_pdf(path)

    def _open_pdf(self, path: str) -> None:
        """Stub — Task 2.3 wires up rendering."""
        self._source_path = path
