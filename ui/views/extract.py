"""
Extract Pages view — the main canvas for picking pages out of a PDF.

Port of `design_handoff_pdf_editor/src/view-extract.jsx` into PySide6.

Layout (vertical):
    ┌──────────── Header (eyebrow, title, subtitle) ───────────┐
    ├────────────────────────────┬─────────────────────────────┤
    │  Source-file card          │  RAIL (fixed 320 px):       │
    │  Section toolbar           │    - Selection pattern      │
    │  Page grid (flow, 14 gap)  │    - Summary stats          │
    │                            │    - Save as (filename/dir) │
    │                            │    - Cancel / Extract bar   │
    └────────────────────────────┴─────────────────────────────┘

This module is UI-only — no QFileDialog, no actual PDF I/O. Mock data lives in
`ExtractView.__init__`. The single backend dependency is
`backend.pdf_ops.parse_page_range` for translating the user's typed pattern
into a selection set.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetItem,
)

from PIL.ImageQt import ImageQt
from pypdf import PdfReader

from backend.pdf_ops import extract_pages, parse_page_range, render_page_pil

from .. import tokens
from ..icons import icon as mk_icon, icon_pixmap
from ..primitives import (
    Button,
    Chip,
    Input,
    Label,
    PdfBadge,
    PdfThumb,
    apply_shadow,
    mono_font,
    serif_font,
    ui_font,
)
from ..hover_preview import HoverPreview, HoverPreviewJob, HoverPreviewSignals
from ..toast import show_toast


# ═════════════════════════════════════════════════════════════════════════════
# FlowGridLayout  —  QLayout that emulates CSS grid `repeat(auto-fill, minmax(min_w, 1fr))`.
#
# Children are laid out in equal-width columns. Column count is recomputed on
# every setGeometry() based on the available width and the configured minimum
# column width. All columns expand to equal share of the remaining space (the
# `1fr` part). Row height is derived from the configured aspect ratio so cells
# stay PAGE_CARD_ASPECT (width / height).
# ═════════════════════════════════════════════════════════════════════════════

class _FlowGridLayout(QLayout):
    """Mimics `grid-template-columns: repeat(auto-fill, minmax(min_w, 1fr))`."""

    def __init__(
        self,
        min_col_w: int = tokens.PAGE_CARD_MIN_EXTRACT,
        gap: int = 14,
        aspect: float = tokens.PAGE_CARD_ASPECT,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._items: list[QWidgetItem] = []
        self._min_col_w = min_col_w
        self._gap = gap
        self._aspect = aspect  # width / height  (<1 means taller than wide)
        self.setContentsMargins(0, 0, 0, 0)

    # ── QLayout boilerplate ──────────────────────────────────────────────────
    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations(Qt.Orientation.Vertical)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        w = self._min_col_w
        h = int(w / max(self._aspect, 0.01))
        return QSize(w, h)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 (Qt camelCase)
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    # ── Core layout math ─────────────────────────────────────────────────────
    def _do_layout(self, rect: QRect, apply: bool) -> int:
        """
        Position children in a grid. Returns total height consumed.

        Columns = floor((W + gap) / (min_col_w + gap)), clamped to >=1.
        Each column's width = (W - gap*(cols-1)) / cols, ≥ min_col_w.
        """
        if not self._items:
            return 0

        W = rect.width()
        if W <= 0:
            return 0

        # auto-fill count
        cols = max(1, (W + self._gap) // (self._min_col_w + self._gap))
        cell_w = (W - self._gap * (cols - 1)) // cols
        cell_h = int(cell_w / max(self._aspect, 0.01))

        x0 = rect.x()
        y0 = rect.y()

        for i, item in enumerate(self._items):
            col = i % cols
            row = i // cols
            x = x0 + col * (cell_w + self._gap)
            y = y0 + row * (cell_h + self._gap)
            if apply:
                item.setGeometry(QRect(x, y, cell_w, cell_h))

        rows = (len(self._items) + cols - 1) // cols
        total_h = rows * cell_h + max(0, rows - 1) * self._gap
        return total_h


# ═════════════════════════════════════════════════════════════════════════════
# PageMiniContent  —  the actual painted page preview (inner widget).
#
# Qt allows only one QGraphicsEffect per widget. Because we paint the page
# ourselves, the shadow has to live on a WRAPPER widget (`PageMini` below), and
# the painted content sits as a child inside that wrapper. The wrapper handles
# the hover translateY(-1px) trick by moving this child widget up 1px.
# ═════════════════════════════════════════════════════════════════════════════

# Colors pulled from the JSX spec — kept here to avoid polluting tokens.py.
_LINE_COL_UNSEL = QColor(tokens.oklch_hex(0.82, 0.005, 80))
_LINE_COL_SEL   = QColor(tokens.oklch_hex(0.70, 0.08,  30))
_HEAD_COL_UNSEL = QColor(tokens.oklch_hex(0.94, 0.005, 80))
_HEAD_COL_SEL   = QColor(tokens.oklch_hex(0.90, 0.05,  30))

# Fake text line widths (0..1 of content width)
_LINES_TOP = [0.70, 0.92, 0.85, 0.60, 0.90, 0.75, 0.88, 0.50]
_LINES_BOT = [0.80, 0.70, 0.90]


class _PageMiniContent(QWidget):
    """The painted face of a page preview card. Child of PageMini."""

    clicked = Signal(int, Qt.KeyboardModifiers)  # (page index 0-based, modifiers)

    def __init__(self, page_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._page_index = page_index
        self._selected = False
        # Real page thumbnail, set asynchronously by the render worker. When
        # None (initial state), we fall back to the placeholder line-drawing.
        self._thumb: QPixmap | None = None
        # A tight cursor hint so users see this is clickable.
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # We want our own background drawing.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.update()

    def set_thumbnail(self, pix: QPixmap) -> None:
        """Attach a rendered page thumbnail — painted instead of placeholder lines."""
        self._thumb = pix
        self.update()

    # ── Mouse handling ───────────────────────────────────────────────────────
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            # Emit with modifiers so parent can distinguish Shift-click.
            self.clicked.emit(self._page_index, e.modifiers())
        super().mousePressEvent(e)

    # ── Paint ────────────────────────────────────────────────────────────────
    def paintEvent(self, _event: QPaintEvent) -> None:
        w = self.width()
        h = self.height()
        if w <= 2 or h <= 2:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1) Rounded card background (white).
        radius = tokens.RADIUS_PAGE  # 4
        card_path = QPainterPath()
        card_path.addRoundedRect(0.0, 0.0, float(w), float(h), radius, radius)
        p.fillPath(card_path, QColor("#FFFFFF"))

        # 2) Accent border when selected (2 px). Unselected: transparent 2 px
        #    (we just don't draw anything — the card sits cleanly on the shadow).
        if self._selected:
            pen = p.pen()
            pen.setColor(QColor(tokens.ACCENT))
            pen.setWidth(2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            # drawRoundedRect insets by half-pen — use 1px inset to keep inside.
            p.drawRoundedRect(1, 1, w - 2, h - 2, radius, radius)
            p.setPen(Qt.PenStyle.NoPen)

        # 3) Upper content area (flex:1, padding 10% 8% 6%).
        pad_top = int(h * 0.10)
        pad_side = int(w * 0.08)
        pad_bot = int(h * 0.06)
        footer_h = max(14, int(h * 0.11))   # bottom footer strip (page number row)
        content_x = pad_side
        content_y = pad_top
        content_w = w - pad_side * 2
        content_h = h - footer_h - pad_top - pad_bot

        if self._thumb is not None and not self._thumb.isNull():
            # Real page preview. Scale preserving aspect ratio, centre within
            # the content rect, then lay a faint accent tint over it when
            # selected.
            pix = self._thumb.scaled(
                content_w, content_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = content_x + (content_w - pix.width()) // 2
            py = content_y + (content_h - pix.height()) // 2
            p.drawPixmap(px, py, pix)

            if self._selected:
                # Terracotta overlay at ~18% alpha over the thumbnail rect.
                r, g, b = tokens.oklch_rgb(0.58, 0.17, 30)
                tint = QColor(r, g, b)
                tint.setAlphaF(0.18)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                p.fillRect(px, py, pix.width(), pix.height(), tint)
        else:
            # Placeholder content — 8 top lines, header block, 3 bottom lines.
            line_h = 2
            gap = 3
            header_block_h = max(4, int(content_h * 0.14))

            line_col = _LINE_COL_SEL if self._selected else _LINE_COL_UNSEL
            head_col = _HEAD_COL_SEL if self._selected else _HEAD_COL_UNSEL

            y = content_y
            # Top 8 fake lines.
            for ratio in _LINES_TOP:
                if y + line_h > content_y + content_h:
                    break
                bar_w = max(1, int(content_w * ratio))
                p.fillRect(content_x, y, bar_w, line_h, line_col)
                y += line_h + gap

            # Header block (4 px margin-top from spec → approximated by the normal
            # gap + a tiny 1 px extra nudge).
            y += 1
            if y + header_block_h <= content_y + content_h:
                header_rect = QRect(content_x, y, content_w, header_block_h)
                # Rounded 2 px.
                hpath = QPainterPath()
                hpath.addRoundedRect(float(header_rect.x()), float(header_rect.y()),
                                     float(header_rect.width()), float(header_rect.height()),
                                     2, 2)
                p.fillPath(hpath, head_col)
                y += header_block_h + gap

            # Bottom 3 lines.
            for ratio in _LINES_BOT:
                if y + line_h > content_y + content_h:
                    break
                bar_w = max(1, int(content_w * ratio))
                p.fillRect(content_x, y, bar_w, line_h, line_col)
                y += line_h + gap

        # 4) Footer strip.
        footer_y = h - footer_h
        # Background — paper default, accent-tinted when selected.
        if self._selected:
            footer_bg = QColor(tokens.oklch_rgba_str(0.58, 0.17, 30, 0.04))
            # oklch_rgba_str returns "rgba(r,g,b,a)" which QColor doesn't parse;
            # build directly from rgb+alpha.
            r, g, b = tokens.oklch_rgb(0.58, 0.17, 30)
            footer_bg = QColor(r, g, b)
            footer_bg.setAlphaF(0.04)
        else:
            footer_bg = QColor(tokens.PAPER)
        # Rect fill (not rounded — the card is already clipped by the rounded path above,
        # but drawing into that clip isn't currently set; footer is small enough that
        # the 4 px radius only touches the very corners, which is fine here).
        p.fillRect(0, footer_y, w, footer_h, footer_bg)
        # 1 px top border (paper-3).
        p.fillRect(0, footer_y, w, 1, QColor(tokens.PAPER_3))

        # Footer text: page number on the left, check on the right when selected.
        p.setPen(QColor(tokens.INK_4))
        footer_font = mono_font(10)
        p.setFont(footer_font)
        label = str(self._page_index + 1).zfill(2)
        pad_x = 6
        text_rect = QRect(pad_x, footer_y, w - pad_x * 2, footer_h)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

        if self._selected:
            # Draw a small accent check glyph on the right. We bake a pixmap from
            # the icon renderer so antialiasing matches the rest of the UI.
            check_px = 10
            check_pix = icon_pixmap("check", tokens.ACCENT, size=check_px, stroke=2.0)
            pix_y = footer_y + (footer_h - check_px) // 2
            pix_x = w - check_px - pad_x
            p.drawPixmap(pix_x, pix_y, check_pix)

        p.end()


# ─── PageMini wrapper (owns the shadow + handles hover lift) ──────────────────

class PageMini(QFrame):
    """
    Wrapper that positions a `_PageMiniContent` child and carries the shadow.

    Two shadow presets:
        * default — soft, ink-tinted, small blur.
        * selected — slightly larger blur tinted with accent.

    Hover (unselected only) nudges the content child up by 1 px — cheaper and
    crisper than animating geometry.
    """

    # Re-emit the child's click signal for the parent view.
    clicked = Signal(int, Qt.KeyboardModifiers)

    def __init__(self, page_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._page_index = page_index
        self._selected = False
        self._hover = False

        # Transparent frame — we don't draw, the child does.
        self.setStyleSheet("background: transparent; border: none;")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

        self._content = _PageMiniContent(page_index, self)
        self._content.clicked.connect(self._on_child_clicked)

        # Initial shadow (unselected).
        self._apply_shadow(False)

    # ── Shadow (one-per-widget rule) ─────────────────────────────────────────
    def _apply_shadow(self, selected: bool) -> None:
        if selected:
            # Larger, accent-tinted shadow.
            shadow = tokens.Shadow(blur=14, dx=0, dy=4, color_alpha=0.30)
            eff = apply_shadow(self, shadow)
            # Override colour to accent (apply_shadow seeds it from INK).
            r, g, b = tokens.oklch_rgb(0.58, 0.17, 30)
            col = QColor(r, g, b)
            col.setAlphaF(0.30)
            eff.setColor(col)
        else:
            apply_shadow(self, tokens.Shadow(blur=8, dx=0, dy=2, color_alpha=0.08))

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self._apply_shadow(selected)
        self._content.set_selected(selected)
        self._reposition_content()

    def set_thumbnail(self, pix: QPixmap) -> None:
        """Forward the rendered thumbnail to the painted child widget."""
        self._content.set_thumbnail(pix)

    # ── Child positioning / hover lift ───────────────────────────────────────
    def resizeEvent(self, _event) -> None:  # noqa: N802
        self._reposition_content()

    def _reposition_content(self) -> None:
        # Hover lift: move child up by 1 px when hovered and not selected.
        dy = -1 if (self._hover and not self._selected) else 0
        self._content.setGeometry(0, dy, self.width(), self.height())

    def enterEvent(self, e: QEvent) -> None:
        self._hover = True
        self._reposition_content()
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:
        self._hover = False
        self._reposition_content()
        super().leaveEvent(e)

    def _on_child_clicked(self, idx: int, mods: Qt.KeyboardModifiers) -> None:
        self.clicked.emit(idx, mods)


# ═════════════════════════════════════════════════════════════════════════════
# _FolderInput  —  Input-like field with a readonly QLineEdit and a Browse
# button glued to the right, separated by a 1 px left border rule.
#
# We don't extend `Input` from primitives — too risky to touch shared code —
# so this is a standalone widget that mirrors Input's visual spec. Marked
# private (`_`) because it's an implementation detail of this view.
# ═════════════════════════════════════════════════════════════════════════════

class _FolderInput(QFrame):
    """Read-only folder field with a Browse suffix button."""

    browse_clicked = Signal()

    def __init__(
        self,
        value: str = "",
        prefix_icon: str = "folder",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("focused", False)

        # Same visual spec as primitives.Input, with an additional suffix slot.
        self.setStyleSheet(
            f"""
            _FolderInput {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 8px;
            }}
            _FolderInput[focused="true"] {{
                border-color: {tokens.INK_3};
            }}
            _FolderInput QLineEdit {{
                border: none;
                background: transparent;
                padding: 8px 12px;
                font-size: {tokens.FS_BUTTON}px;
                color: {tokens.INK};
            }}
            _FolderInput QPushButton#browse {{
                border: none;
                border-left: 1px solid {tokens.RULE};
                background: transparent;
                color: {tokens.INK_3};
                padding: 6px 10px;
                font-size: 12px;
            }}
            _FolderInput QPushButton#browse:hover {{
                color: {tokens.INK};
            }}
            """
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # Prefix icon (optional).
        self._prefix_label = QLabel(self)
        self._prefix_label.setPixmap(icon_pixmap(prefix_icon, tokens.INK_4, size=14))
        self._prefix_label.setContentsMargins(10, 0, 0, 0)
        row.addWidget(self._prefix_label)

        # Readonly line edit.
        self.line_edit = QLineEdit(value, self)
        self.line_edit.setReadOnly(True)
        self.line_edit.setFont(ui_font(tokens.FS_BUTTON))
        row.addWidget(self.line_edit, 1)

        # Browse button glued to the right edge.
        self.browse_btn = QPushButton("Browse", self)
        self.browse_btn.setObjectName("browse")
        self.browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_btn.clicked.connect(self.browse_clicked.emit)
        row.addWidget(self.browse_btn)

    def text(self) -> str:
        return self.line_edit.text()

    def set_text(self, v: str) -> None:
        self.line_edit.setText(v)


# ═════════════════════════════════════════════════════════════════════════════
# Worker plumbing — background thumbnail rendering + extract jobs.
#
# QRunnable can't emit Qt signals on its own, so we route progress through a
# QObject hub (`_RenderSignals` / `_ExtractSignals`) that lives on the UI
# thread. AutoConnection turns those emissions into queued invocations on the
# UI thread automatically.
# ═════════════════════════════════════════════════════════════════════════════

class _RenderSignals(QObject):
    """Signals emitted by a thumbnail render job from a worker thread."""
    # (page_idx_0based, pixmap)
    page_ready = Signal(int, QPixmap)
    # emitted once when the job finishes (successful or cancelled)
    finished = Signal()


class _RenderJob(QRunnable):
    """
    Walks every page in `pdf_path`, renders a thumbnail, and emits it via
    `signals.page_ready`. Cancellable via `cancel()` — the flag is checked
    between pages.
    """

    def __init__(self, pdf_path: str, total: int, signals: _RenderSignals) -> None:
        super().__init__()
        self._pdf_path = pdf_path
        self._total = total
        self._signals = signals
        # Plain bool — single-writer (UI) / single-reader (worker) pattern;
        # Python assignments are atomic so no lock is needed.
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401 — Qt override
        try:
            for i in range(self._total):
                if self._cancel:
                    break
                try:
                    img = render_page_pil(self._pdf_path, i, target_w=240)
                except Exception:
                    # Individual page failure — skip silently; other pages may
                    # still be renderable and the view is still usable.
                    continue
                # ImageQt → QImage → QPixmap. We copy() the QImage so it owns
                # its buffer (the PIL source is a transient proxy).
                qimg = QImage(ImageQt(img)).copy()
                pix = QPixmap.fromImage(qimg)
                if self._cancel:
                    break
                self._signals.page_ready.emit(i, pix)
        finally:
            self._signals.finished.emit()


class _ExtractSignals(QObject):
    """Signals for the extract worker — either success (path) or failure (msg)."""
    succeeded = Signal(str)
    failed = Signal(str)


class _ExtractJob(QRunnable):
    """Runs `extract_pages` on a worker thread and reports result via signals."""

    def __init__(
        self,
        source: str,
        pages_1based: list[int],
        dest: str,
        signals: _ExtractSignals,
    ) -> None:
        super().__init__()
        self._source = source
        self._pages = pages_1based
        self._dest = dest
        self._signals = signals

    def run(self) -> None:  # noqa: D401 — Qt override
        try:
            extract_pages(self._source, self._pages, self._dest)
        except Exception as exc:
            self._signals.failed.emit(str(exc))
            return
        self._signals.succeeded.emit(self._dest)


def _format_size(n_bytes: int) -> str:
    """Human-readable file size: KB for <1 MB, otherwise MB rounded to 1 dp."""
    mb = n_bytes / (1024 * 1024)
    if mb >= 1.0:
        return f"{mb:.1f} MB"
    kb = n_bytes / 1024
    return f"{kb:.0f} KB"


# ═════════════════════════════════════════════════════════════════════════════
# ExtractView
# ═════════════════════════════════════════════════════════════════════════════

class ExtractView(QWidget):
    """
    The Extract Pages tool view.

    Pipeline:
        - Replace button → `QFileDialog` → `_load_pdf(path)` → rebuild grid
          with fresh `PageMini`s and kick off a background `_RenderJob` that
          paints real page thumbnails as they become available.
        - Extract button → `QFileDialog` (save) → `_ExtractJob` on the thread
          pool → toast on completion.

    All backend I/O (rendering + extraction) runs on the shared `QThreadPool`;
    signal hubs (`_RenderSignals` / `_ExtractSignals`) live on the UI thread so
    AutoConnection delivers their emissions back here via the Qt event loop.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # Live state — all empty until the user picks a file via Replace.
        self._source_path: str = ""
        self._source_name = "No file selected"
        self._source_size = "—"
        self._total: int = 0
        self._filename = "Extracted-Pages.pdf"
        self._output_dir: str = str(Path.home() / "Documents")
        self._selected: set[int] = set()
        self._last_clicked: int = 0

        # Async plumbing. One thread pool shared app-wide is fine; QThreadPool
        # globalInstance has enough workers for both jobs concurrently.
        self._pool = QThreadPool.globalInstance()
        # Render job + its signal hub (parented to the view so it's UI-thread).
        self._render_signals = _RenderSignals(self)
        self._render_signals.page_ready.connect(self._on_thumbnail_ready)
        self._current_render_job: _RenderJob | None = None
        # Extract job + signals.
        self._extract_signals = _ExtractSignals(self)
        self._extract_signals.succeeded.connect(self._on_extract_succeeded)
        self._extract_signals.failed.connect(self._on_extract_failed)
        self._current_extract_job: _ExtractJob | None = None

        # Hover-preview machinery — arm a 700 ms timer on enter, fire a
        # high-res render, pop up a floating preview near the cursor.
        self._hover_preview: HoverPreview | None = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._on_hover_timer_fired)
        self._hover_card: PageMini | None = None
        self._hover_anchor_pos: QPoint | None = None
        self._hover_signals = HoverPreviewSignals(self)
        self._hover_signals.ready.connect(self._on_preview_render_ready)
        self._hover_signals.failed.connect(self._on_preview_render_failed)
        self._hover_request_token = 0
        self._hover_current_job: HoverPreviewJob | None = None

        # Canvas background sits on paper-2.
        self.setStyleSheet(f"ExtractView {{ background: {tokens.PAPER_2}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # ── Root vertical: header + body row ─────────────────────────────────
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QWidget(self)
        body_row = QHBoxLayout(body)
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        # Keep the canvas reference — the toast anchors to it rather than the
        # right rail.
        self._canvas_widget = self._build_canvas()
        body_row.addWidget(self._canvas_widget, 1)
        body_row.addWidget(self._build_rail(), 0)
        root.addWidget(body, 1)

        # Now that the UI exists, push initial (empty) state into it.
        self._sync_ui_to_selection()

    # ────────────────────────────────────────────────────────────────────────
    # Header
    # ────────────────────────────────────────────────────────────────────────
    def _build_header(self) -> QWidget:
        """Eyebrow + title + subtitle, bottom 1 px rule."""
        bar = QWidget(self)
        bar.setStyleSheet(
            f"""
            QWidget#ExtractHeader {{
                background: {tokens.PAPER_2};
                border-bottom: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setObjectName("ExtractHeader")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(bar)
        row.setContentsMargins(40, 24, 40, 22)
        row.setSpacing(20)

        # Left block: eyebrow / title / subtitle stacked.
        left = QWidget(bar)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        eyebrow = Label("Tool")
        # Tiny 6px gap below the eyebrow — the JSX uses marginBottom: 6.
        eyebrow.setContentsMargins(0, 0, 0, 6)
        col.addWidget(eyebrow)

        title = QLabel("Extract Pages", left)
        f = ui_font(tokens.FS_TITLE, QFont.Weight.DemiBold)
        # LS_TITLE_EM is -0.02em — already applied by ui_font for TITLE? No;
        # ui_font uses LS_BODY_EM. Override here for the display heading.
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tokens.LS_TITLE_EM * 100)
        title.setFont(f)
        title.setStyleSheet(f"color: {tokens.INK};")
        col.addWidget(title)

        subtitle = QLabel(
            "Pull specific pages from a PDF and save them as a new file.", left
        )
        subtitle.setFont(ui_font(13))
        subtitle.setStyleSheet(f"color: {tokens.INK_3};")
        # Deliberately NOT setting setWordWrap(True): when wordWrap is on, the
        # label's sizeHint drops to the longest single word, so the layout
        # gives it a narrow width and it wraps prematurely. The string is a
        # fixed-length subtitle (<480 px at 13 px) and should always fit on
        # one line; let Qt render it unwrapped at its natural width.
        subtitle.setContentsMargins(0, 4, 0, 0)
        col.addWidget(subtitle)

        row.addWidget(left)
        row.addStretch(1)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Main canvas (left of body): source card + toolbar + page grid (scrolls).
    # ────────────────────────────────────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"QScrollArea {{ background: {tokens.PAPER_2}; }}")

        inner = QWidget()
        inner.setStyleSheet(f"background: {tokens.PAPER_2};")
        col = QVBoxLayout(inner)
        # Canvas padding per spec: 0 top (header already bottom-rules), 40 sides,
        # 28 bottom. The header rule sits flush against the top of the canvas,
        # but the source card needs top breathing room → add 22 top padding.
        col.setContentsMargins(40, 22, 40, 28)
        col.setSpacing(0)

        col.addWidget(self._build_source_card())

        # Section toolbar (serif title + select-all/clear).
        col.addSpacing(22 - 0)  # 22 px top margin before the toolbar
        col.addWidget(self._build_section_toolbar())

        # 14 px gap below the toolbar (marginBottom on the toolbar in JSX).
        col.addSpacing(0)

        # Page grid.
        col.addWidget(self._build_page_grid(), 1)

        col.addStretch(0)
        scroll.setWidget(inner)
        return scroll

    # ── Source-file card ─────────────────────────────────────────────────────
    def _build_source_card(self) -> QWidget:
        card = QFrame(self)
        card.setObjectName("SourceCard")
        card.setStyleSheet(
            f"""
            QFrame#SourceCard {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: {tokens.RADIUS_CARD}px;
            }}
            """
        )
        apply_shadow(card, tokens.SHADOW_SM)

        row = QHBoxLayout(card)
        row.setContentsMargins(14, 14, 14, 14)
        row.setSpacing(14)

        row.addWidget(PdfThumb(tone="warm", size=42), 0, Qt.AlignmentFlag.AlignVCenter)

        # Middle block: badge + filename on row 1; meta on row 2.
        middle = QWidget(card)
        middle_col = QVBoxLayout(middle)
        middle_col.setContentsMargins(0, 0, 0, 0)
        middle_col.setSpacing(2)  # marginBottom: 2 between the two rows

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)
        name_row.addWidget(PdfBadge(), 0, Qt.AlignmentFlag.AlignVCenter)
        # Store the label so _load_pdf can refresh it.
        self._source_name_label = QLabel(self._source_name, middle)
        fname_font = ui_font(14, QFont.Weight.Medium)
        # 550 isn't a Qt weight — Medium (500) is closest. Letter-spacing -0.01em.
        fname_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 - 1.0)
        self._source_name_label.setFont(fname_font)
        self._source_name_label.setStyleSheet(f"color: {tokens.INK};")
        name_row.addWidget(self._source_name_label, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        middle_col.addLayout(name_row)

        # Meta row — mono 11px; rebuilt whenever the source changes.
        self._source_meta_label = QLabel(self._format_meta_text(), middle)
        self._source_meta_label.setFont(mono_font(11))
        self._source_meta_label.setStyleSheet(f"color: {tokens.INK_4};")
        middle_col.addWidget(self._source_meta_label)

        row.addWidget(middle, 1)

        # Right: Replace ghost button — triggers the file picker.
        replace_btn = Button(text="Replace", variant="ghost", size="sm", icon_name="upload")
        replace_btn.clicked.connect(self._on_replace_clicked)
        row.addWidget(replace_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        return card

    def _format_meta_text(self) -> str:
        """Meta line under the filename — "N pages · size" (or just a hint when empty)."""
        if self._total == 0:
            return "Choose a PDF to get started"
        return f"{self._total} pages  ·  {self._source_size}"

    # ── Section toolbar ──────────────────────────────────────────────────────
    def _build_section_toolbar(self) -> QWidget:
        bar = QWidget(self)
        # 22 px above (handled by the parent addSpacing), 14 px below (using
        # bottom content-margin here to keep the spacing near the widget).
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 22, 0, 14)
        row.setSpacing(8)

        # Left stack: serif title + hint.
        left = QWidget(bar)
        lcol = QVBoxLayout(left)
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(2)

        title = QLabel("Select the pages to keep", left)
        title.setFont(serif_font(24, italic=True))
        title.setStyleSheet(f"color: {tokens.INK};")
        lcol.addWidget(title)

        hint = QLabel(
            "Click to toggle · Shift-click for a range · or type a pattern on the right.",
            left,
        )
        hint.setFont(ui_font(12))  # 12.5 isn't integer — 12 is close enough in Qt
        hint.setStyleSheet(f"color: {tokens.INK_3};")
        lcol.addWidget(hint)

        row.addWidget(left, 1, Qt.AlignmentFlag.AlignBottom)

        # Right: Select all / Clear ghost buttons.
        right = QWidget(bar)
        rrow = QHBoxLayout(right)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.setSpacing(4)

        self._select_all_btn = Button("Select all", variant="ghost", size="sm")
        self._clear_btn = Button("Clear", variant="ghost", size="sm")
        self._select_all_btn.clicked.connect(self._on_select_all)
        self._clear_btn.clicked.connect(self._on_clear)
        rrow.addWidget(self._select_all_btn)
        rrow.addWidget(self._clear_btn)

        row.addWidget(right, 0, Qt.AlignmentFlag.AlignBottom)
        return bar

    # ── Page grid ────────────────────────────────────────────────────────────
    def _build_page_grid(self) -> QWidget:
        self._grid_container = QWidget(self)
        self._grid = _FlowGridLayout(
            min_col_w=tokens.PAGE_CARD_MIN_EXTRACT,
            gap=14,
            aspect=tokens.PAGE_CARD_ASPECT,
            parent=self._grid_container,
        )
        self._grid_container.setLayout(self._grid)

        # Page minis are (re)built by `_rebuild_page_grid`, which runs both at
        # startup (with _total=0, so no-op) and after every successful load.
        self._page_widgets: list[PageMini] = []
        self._rebuild_page_grid()
        return self._grid_container

    def _rebuild_page_grid(self) -> None:
        """Tear down existing minis and build fresh ones for the current _total."""
        # Remove old PageMini widgets from the layout and delete them.
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    # Hide first — setParent(None) on a still-visible widget
                    # briefly promotes it to a top-level window before
                    # deleteLater destroys it, which causes tiny blank windows
                    # to flash during bulk rebuilds.
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
        self._page_widgets = []

        # Build fresh widgets.
        for i in range(self._total):
            mini = PageMini(i, self._grid_container)
            mini.clicked.connect(self._on_page_clicked)
            # Watch events on the painted child so we can arm/cancel the
            # hover-preview timer. The child is where enter/leave/mouse-move
            # are generated; the wrapper PageMini covers only a tiny frame.
            mini._content.installEventFilter(self)
            self._grid.addWidget(mini)
            self._page_widgets.append(mini)
        # Force layout math to run on the new children.
        self._grid.invalidate()

    # ────────────────────────────────────────────────────────────────────────
    # Right rail
    # ────────────────────────────────────────────────────────────────────────
    def _build_rail(self) -> QWidget:
        rail = QWidget(self)
        rail.setFixedWidth(tokens.RAIL_W_EXTRACT)
        rail.setObjectName("ExtractRail")
        rail.setStyleSheet(
            f"""
            QWidget#ExtractRail {{
                background: {tokens.PAPER};
                border-left: 1px solid {tokens.RULE};
            }}
            """
        )
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        col = QVBoxLayout(rail)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        col.addWidget(self._build_pattern_block())
        col.addWidget(self._build_summary_block())
        col.addWidget(self._build_saveas_block(), 1)  # flex:1 → stretches
        col.addWidget(self._build_action_bar())
        return rail

    # ── Pattern block ────────────────────────────────────────────────────────
    def _build_pattern_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("PatternBlock")
        block.setStyleSheet(
            f"""
            QFrame#PatternBlock {{
                border-bottom: 1px solid {tokens.RULE};
                background: transparent;
            }}
            """
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Selection pattern"))
        col.addSpacing(8)

        self._pattern_input = Input(placeholder="e.g. 1, 3, 5-8")
        self._pattern_input.line_edit.textEdited.connect(self._on_pattern_edited)
        col.addWidget(self._pattern_input)

        col.addSpacing(8)
        helper = QLabel(
            "Separate with commas. Use a hyphen for ranges.", block
        )
        helper.setFont(ui_font(11))
        helper.setStyleSheet(f"color: {tokens.INK_4};")
        helper.setWordWrap(True)
        col.addWidget(helper)

        # Preset chips row.
        col.addSpacing(6)
        chip_row = QHBoxLayout()
        chip_row.setContentsMargins(0, 0, 0, 0)
        chip_row.setSpacing(4)
        for preset in ("1, 3, 5", "2-10", "1, 4-6, 12"):
            c = Chip(preset, role="preset", checkable=False)
            # Capture the preset string in a default arg to dodge late-binding.
            c.clicked.connect(lambda _checked=False, p=preset: self._apply_pattern_text(p))
            chip_row.addWidget(c)
        chip_row.addStretch(1)
        col.addLayout(chip_row)
        return block

    # ── Summary block ────────────────────────────────────────────────────────
    def _build_summary_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("SummaryBlock")
        block.setStyleSheet(
            f"""
            QFrame#SummaryBlock {{
                border-bottom: 1px solid {tokens.RULE};
                background: transparent;
            }}
            """
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Summary"))
        col.addSpacing(12)

        # Build three stat rows; keep handles to the value labels for live update.
        self._stat_selected = _StatRow("Pages selected", "0", total=self._total)
        self._stat_size     = _StatRow("Est. output size", "0.0 MB")
        self._stat_proc     = _StatRow("Est. processing", "< 1s")
        col.addWidget(self._stat_selected)
        col.addSpacing(10)
        col.addWidget(self._stat_size)
        col.addSpacing(10)
        col.addWidget(self._stat_proc)
        return block

    # ── Save-as block ────────────────────────────────────────────────────────
    def _build_saveas_block(self) -> QWidget:
        block = QFrame(self)
        block.setStyleSheet("background: transparent;")
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Save as"))
        col.addSpacing(8)

        # Filename input with a "file" prefix icon.
        self._filename_input = Input(prefix_icon="file")
        self._filename_input.set_text(self._filename)
        col.addWidget(self._filename_input)

        col.addSpacing(8)
        # Folder input (readonly + Browse button). Custom widget since primitives.Input
        # doesn't support a suffix slot.
        self._folder_input = _FolderInput(value=self._output_dir, prefix_icon="folder")
        self._folder_input.browse_clicked.connect(self._on_browse_clicked)
        col.addWidget(self._folder_input)

        col.addStretch(1)
        return block

    # ── Action bar ───────────────────────────────────────────────────────────
    def _build_action_bar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("ActionBar")
        bar.setStyleSheet(
            f"""
            QFrame#ActionBar {{
                background: {tokens.PAPER_2};
                border-top: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 20, 20, 20)
        row.setSpacing(8)

        self._cancel_btn = Button("Cancel", variant="ghost", size="md")
        self._cancel_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        row.addWidget(self._cancel_btn, 1)

        self._extract_btn = Button("Extract 0 pages", variant="accent", size="md", icon_name="extract")
        self._extract_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._extract_btn.clicked.connect(self._on_extract_clicked)
        row.addWidget(self._extract_btn, 2)
        return bar

    # ════════════════════════════════════════════════════════════════════════
    # Interaction handlers
    # ════════════════════════════════════════════════════════════════════════

    def _on_page_clicked(self, idx: int, mods: Qt.KeyboardModifiers) -> None:
        """Click → toggle page; Shift-click → additive range from _last_clicked."""
        if mods & Qt.KeyboardModifier.ShiftModifier:
            a, b = sorted([self._last_clicked, idx])
            for k in range(a, b + 1):
                self._selected.add(k)
        else:
            if idx in self._selected:
                self._selected.discard(idx)
            else:
                self._selected.add(idx)
            self._last_clicked = idx
        self._sync_ui_to_selection()

    def _on_select_all(self) -> None:
        self._selected = set(range(self._total))
        self._sync_ui_to_selection()

    def _on_clear(self) -> None:
        self._selected.clear()
        self._sync_ui_to_selection()

    def _apply_pattern_text(self, pattern: str) -> None:
        """Programmatically set the pattern Input (used by preset chips)."""
        self._pattern_input.set_text(pattern)
        # setText triggers textChanged but not textEdited; parse manually.
        self._parse_pattern_into_selection(pattern)
        self._sync_ui_to_selection(update_pattern_text=False)

    def _on_pattern_edited(self, text: str) -> None:
        """User typed in the pattern Input — parse forgivingly."""
        self._parse_pattern_into_selection(text)
        # Don't overwrite the user's in-flight text with our canonical form.
        self._sync_ui_to_selection(update_pattern_text=False)

    def _parse_pattern_into_selection(self, text: str) -> None:
        """Convert a 1-based pattern into the 0-based _selected set."""
        try:
            ones = parse_page_range(text, self._total)
            self._selected = {p - 1 for p in ones}
        except Exception:
            # Invalid intermediate state ("1, ", empty, etc.) — leave selection
            # alone but silently keep typing functional.
            pass

    # ════════════════════════════════════════════════════════════════════════
    # State → UI
    # ════════════════════════════════════════════════════════════════════════

    def _sync_ui_to_selection(self, update_pattern_text: bool = True) -> None:
        """Refresh every piece of UI that depends on `_selected`."""
        # 1) Page minis — selected flag.
        for i, mini in enumerate(self._page_widgets):
            mini.set_selected(i in self._selected)

        # 2) Pattern Input — canonicalised string (unless the user is mid-type).
        if update_pattern_text:
            # Only reset when we triggered the change ourselves (clicks, presets,
            # select-all, clear). Prevents cursor jumps during typing.
            self._pattern_input.line_edit.blockSignals(True)
            self._pattern_input.set_text(self._selection_to_range_str())
            self._pattern_input.line_edit.blockSignals(False)

        # 3) Summary — count + estimated size.
        n = len(self._selected)
        self._stat_selected.set_value(str(n), total=self._total)
        self._stat_size.set_value(f"{n * 0.13:.1f} MB")

        # 4) Extract button label + enabled state.
        self._update_action_bar()

    def _update_action_bar(self) -> None:
        """Sync extract button label + enabled state against the current selection."""
        n = len(self._selected)
        self._extract_btn.setText(f"Extract {n} page{'' if n == 1 else 's'}")
        # Disable when nothing selected OR while an extract job is running.
        busy = self._current_extract_job is not None
        self._extract_btn.setEnabled(n > 0 and not busy)
        self._cancel_btn.setEnabled(not busy)

    # ════════════════════════════════════════════════════════════════════════
    # File loading + thumbnail rendering
    # ════════════════════════════════════════════════════════════════════════

    def _on_replace_clicked(self) -> None:
        """Replace button → file picker → load PDF."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open PDF", "", "PDF files (*.pdf)"
        )
        if not path:
            return  # user cancelled
        self._load_pdf(path)

    def _load_pdf(self, path: str) -> None:
        """
        Read the PDF's page count + size, rebuild the grid, and kick off
        background thumbnail rendering.

        Surfaces errors via a toast — no exceptions bubble to the caller.
        """
        try:
            # Fast metadata read — PdfReader lazily parses the xref.
            reader = PdfReader(path)
            total = len(reader.pages)
            size_bytes = os.path.getsize(path)
        except Exception as exc:
            show_toast(self._canvas_widget, f"Couldn't open PDF: {exc}", kind="error")
            return

        # Cancel any in-flight render before we swap state out from under it.
        self._cancel_current_render()

        # Commit new state.
        self._source_path = path
        self._source_name = os.path.basename(path)
        self._source_size = _format_size(size_bytes)
        self._total = total
        self._selected = set()
        self._last_clicked = 0

        # Update the source-card labels and rebuild the grid.
        self._source_name_label.setText(self._source_name)
        self._source_meta_label.setText(self._format_meta_text())
        self._rebuild_page_grid()
        # Push selection (empty) into the UI — also refreshes button label.
        self._sync_ui_to_selection()

        # Kick off background thumbnail rendering.
        if total > 0:
            job = _RenderJob(path, total, self._render_signals)
            self._current_render_job = job
            self._pool.start(job)

    def _cancel_current_render(self) -> None:
        if self._current_render_job is not None:
            self._current_render_job.cancel()
            self._current_render_job = None

    def _on_thumbnail_ready(self, page_idx: int, pix: QPixmap) -> None:
        """Signal handler — called on the UI thread when a page finishes rendering."""
        # Guard against a late emit after a replace: the new grid is shorter.
        if 0 <= page_idx < len(self._page_widgets):
            self._page_widgets[page_idx].set_thumbnail(pix)

    # ════════════════════════════════════════════════════════════════════════
    # Extract job
    # ════════════════════════════════════════════════════════════════════════

    def _on_extract_clicked(self) -> None:
        """Extract button → save-as dialog → run _ExtractJob."""
        if not self._selected:
            return  # nothing to do — button should be disabled anyway
        if not self._source_path:
            show_toast(self._canvas_widget, "Open a PDF first.", kind="error")
            return

        pages_1based = sorted(i + 1 for i in self._selected)

        # Prefill the save dialog with the rail's filename, inside the chosen folder.
        self._filename = self._filename_input.text() or self._filename
        default_path = os.path.join(self._folder_input.text(), self._filename)
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save extracted PDF", default_path, "PDF files (*.pdf)"
        )
        if not dest:
            return

        # Dispatch the job and disable action-bar buttons until done.
        job = _ExtractJob(self._source_path, pages_1based, dest,
                         self._extract_signals)
        self._current_extract_job = job
        self._extract_btn.setText("Extracting…")
        self._extract_btn.setEnabled(False)
        self._cancel_btn.setEnabled(False)
        self._pool.start(job)

    def _on_extract_succeeded(self, dest: str) -> None:
        self._current_extract_job = None
        show_toast(self._canvas_widget, f"Saved {os.path.basename(dest)}",
                   kind="success")
        self._update_action_bar()

    def _on_extract_failed(self, message: str) -> None:
        self._current_extract_job = None
        show_toast(self._canvas_widget, f"Extract failed: {message}",
                   kind="error")
        self._update_action_bar()

    # ════════════════════════════════════════════════════════════════════════
    # Misc handlers
    # ════════════════════════════════════════════════════════════════════════

    def _on_browse_clicked(self) -> None:
        """Open a folder picker and update the output-dir Input."""
        current = self._folder_input.text() or self._output_dir
        folder = QFileDialog.getExistingDirectory(
            self, "Choose output folder", current
        )
        if not folder:
            return
        self._output_dir = folder
        self._folder_input.set_text(folder)

    def _on_cancel_clicked(self) -> None:
        """Cancel — clear the selection. (Doesn't abort a running extract.)"""
        self._selected.clear()
        self._sync_ui_to_selection()

    # ════════════════════════════════════════════════════════════════════════
    # Lifecycle
    # ════════════════════════════════════════════════════════════════════════

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt camelCase override)
        """Cancel in-flight jobs before the view goes away."""
        self._cancel_current_render()
        self._cancel_hover_preview()
        if self._hover_preview is not None:
            self._hover_preview.deleteLater()
            self._hover_preview = None
        super().closeEvent(event)

    # ════════════════════════════════════════════════════════════════════════
    # Hover-preview (event filter + timer + render job)
    # ════════════════════════════════════════════════════════════════════════

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        # Only PageMini content widgets get event-filtered (installed in the
        # grid rebuild). If the event is anything else, pass through.
        if not isinstance(obj, _PageMiniContent):
            return super().eventFilter(obj, event)

        card = self._mini_for_content(obj)
        if card is None:
            return super().eventFilter(obj, event)

        et = event.type()
        if et == QEvent.Type.Enter:
            self._begin_hover(card)
        elif et == QEvent.Type.Leave:
            self._cancel_hover_preview()
        elif et == QEvent.Type.MouseMove:
            self._on_hover_move()
        elif et == QEvent.Type.MouseButtonPress:
            self._cancel_hover_preview()
        return super().eventFilter(obj, event)

    def _mini_for_content(self, content: "_PageMiniContent") -> "PageMini | None":
        """Find the PageMini wrapping this _PageMiniContent (linear; list is small)."""
        for mini in self._page_widgets:
            if mini._content is content:
                return mini
        return None

    def _begin_hover(self, card: "PageMini") -> None:
        """Enter — arm the 700 ms timer from the current cursor position."""
        if self._hover_card is not card:
            self._cancel_hover_preview()
        self._hover_card = card
        self._hover_anchor_pos = QCursor.pos()
        self._hover_timer.start(700)

    def _on_hover_move(self) -> None:
        """MouseMove while hovering — restart the timer if cursor drifted."""
        if self._hover_preview is not None and self._hover_preview.isVisible():
            return  # already shown; leave it alone
        if self._hover_anchor_pos is None:
            return
        p = QCursor.pos()
        dx = p.x() - self._hover_anchor_pos.x()
        dy = p.y() - self._hover_anchor_pos.y()
        if (dx * dx + dy * dy) > (12 * 12):
            self._hover_anchor_pos = p
            self._hover_timer.start(700)

    def _on_hover_timer_fired(self) -> None:
        """Timer elapsed — kick off a high-res render for the hovered page."""
        card = self._hover_card
        if card is None or not self._source_path:
            return
        page_idx = card._page_index

        if self._hover_preview is None:
            self._hover_preview = HoverPreview(self)

        self._hover_request_token += 1
        token = self._hover_request_token

        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None

        job = HoverPreviewJob(
            self._source_path, page_idx, rotation=0,
            signals=self._hover_signals, target_w=420,
        )
        job._token = token  # type: ignore[attr-defined]
        self._hover_current_job = job
        self._pool.start(job)

    def _on_preview_render_ready(
        self, src: str, page_idx: int, rotation: int, pix: QPixmap,
    ) -> None:
        """Worker → UI: show the preview if still applicable."""
        if self._hover_card is None or self._hover_preview is None:
            return
        job = self._hover_current_job
        token = getattr(job, "_token", None) if job is not None else None
        if token is not None and token != self._hover_request_token:
            return  # stale
        if src != self._source_path or page_idx != self._hover_card._page_index:
            return
        self._hover_preview.set_pixmap(pix)
        self._hover_preview.show_near(QCursor.pos())
        self._hover_current_job = None

    def _on_preview_render_failed(self, message: str) -> None:
        """Preview render errored — silently drop; no toast for hover failures."""
        self._hover_current_job = None

    def _cancel_hover_preview(self) -> None:
        """Cancel any pending or visible hover preview."""
        self._hover_timer.stop()
        self._hover_card = None
        self._hover_anchor_pos = None
        self._hover_request_token += 1
        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None
        if self._hover_preview is not None:
            self._hover_preview.hide()

    def _selection_to_range_str(self) -> str:
        """Collapse 0-based selection into a 1-based range string like `1, 3, 5-8`."""
        if not self._selected:
            return ""
        sorted_pages = sorted(p + 1 for p in self._selected)  # back to 1-based
        parts: list[str] = []
        start = prev = sorted_pages[0]
        for p in sorted_pages[1:]:
            if p == prev + 1:
                prev = p
                continue
            parts.append(str(start) if start == prev else f"{start}-{prev}")
            start = prev = p
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        return ", ".join(parts)


# ═════════════════════════════════════════════════════════════════════════════
# _StatRow — label + mono value (with optional "/ total") row. Private helper
# used inside the summary block.
# ═════════════════════════════════════════════════════════════════════════════

class _StatRow(QWidget):
    def __init__(
        self,
        label: str,
        value: str,
        total: Optional[int] = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._label = QLabel(label, self)
        self._label.setFont(ui_font(12))
        self._label.setStyleSheet(f"color: {tokens.INK_3};")
        row.addWidget(self._label, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)

        # Value + optional "/ total" suffix live in a tight HBox so we can
        # colour them independently (value=INK, suffix=INK_4).
        self._value = QLabel(value, self)
        self._value.setFont(mono_font(12, QFont.Weight.Medium))
        self._value.setStyleSheet(f"color: {tokens.INK};")
        row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBottom)

        self._total_label = QLabel("", self)
        self._total_label.setFont(mono_font(12, QFont.Weight.Medium))
        self._total_label.setStyleSheet(f"color: {tokens.INK_4};")
        row.addWidget(self._total_label, 0, Qt.AlignmentFlag.AlignBottom)

        if total is not None:
            self._total_label.setText(f" / {total}")

    def set_value(self, value: str, total: Optional[int] = None) -> None:
        self._value.setText(value)
        if total is not None:
            self._total_label.setText(f" / {total}")
