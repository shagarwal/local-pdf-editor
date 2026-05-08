"""
Custom Combine view — page-by-page PDF builder with drag-to-reorder.

Port of `design_handoff_pdf_editor/src/view-custom.jsx` into PySide6.

Layout (vertical root):

    ┌──────────── Header: eyebrow / title / subtitle + Kbd hints ───────────┐
    ├──────────── Secondary toolbar (Add PDFs · Rotate · Dup · Remove) ─────┤
    ├────────┬─────────────────────────────────────────────┬────────────────┤
    │ LEFT   │   CANVAS  (hatched bg)                      │  RIGHT RAIL    │
    │ RAIL   │   - flow grid of PageCards                  │  - Document    │
    │ 220    │   - drag-and-drop reordering                │  - Page size   │
    │ sources│                                             │  - Save as     │
    │ + Tips │                                             │  - Action bar  │
    └────────┴─────────────────────────────────────────────┴────────────────┘

This module is self-contained: the only external dependencies are `ui.tokens`,
`ui.primitives`, `ui.toast`, `ui.icons` and `backend.pdf_ops.custom_combine`.
Mirrors the threading/signal-hub/file-dialog/toast patterns from
`ui.views.extract` so the app has one coherent async model.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Property,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QGuiApplication,
    QImage,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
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

try:
    # PdfReader is only used for fast metadata (page count).
    from pypdf import PdfReader
except Exception:  # keep the view importable in environments without pypdf
    PdfReader = None  # type: ignore[assignment]

from PIL.ImageQt import ImageQt

from backend.pdf_ops import custom_combine, render_page_pil

from .. import tokens
from ..icons import icon as mk_icon, icon_pixmap
from ..primitives import (
    Button,
    Chip,
    Input,
    Kbd,
    Label,
    PdfThumb,
    apply_shadow,
    mono_font,
    ui_font,
)
from ..toast import show_toast


# Custom MIME type carrying a page's stable id during internal drag-and-drop.
_MIME_PAGE_ID = "application/x-folio-page-id"


# ═════════════════════════════════════════════════════════════════════════════
# _FlowGridLayout  —  re-implementation of the Extract view's flow grid, tuned
# to the Custom spec (min 130px columns, 18px gap, 0.77 aspect). Also supports
# a trailing DropGap widget in the layout at an arbitrary index.
# ═════════════════════════════════════════════════════════════════════════════

class _FlowGridLayout(QLayout):
    """Mimics `grid-template-columns: repeat(auto-fill, minmax(min_w, 1fr))`."""

    def __init__(
        self,
        min_col_w: int = tokens.PAGE_CARD_MIN_CUSTOM,
        gap: int = 18,
        aspect: float = tokens.PAGE_CARD_ASPECT,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._items: list[QWidgetItem] = []
        self._min_col_w = min_col_w
        self._gap = gap
        self._aspect = aspect
        self.setContentsMargins(0, 0, 0, 0)

    # ── QLayout boilerplate ──────────────────────────────────────────────────
    def addItem(self, item) -> None:
        self._items.append(item)

    def insertItem(self, index: int, item: QWidgetItem) -> None:
        """Insert at an arbitrary index — used to drop a `DropGap` in place."""
        self._items.insert(index, item)
        self.invalidate()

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

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    # ── Core layout math ─────────────────────────────────────────────────────
    def _do_layout(self, rect: QRect, apply: bool) -> int:
        if not self._items:
            return 0
        W = rect.width()
        if W <= 0:
            return 0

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
# _HatchBackground  —  diagonal hatch tile for the canvas.
#
# The design calls for a subtle 135° repeating-linear-gradient with PAPER_2
# base and a slightly darker 1 px stripe. We precompute a 22×22 tile pixmap
# once and paint it with `drawTiledPixmap` in paintEvent — crisper than a
# per-pixel alpha computation and cheap to scroll.
# ═════════════════════════════════════════════════════════════════════════════

def _make_hatch_tile() -> QPixmap:
    tile_w = 22
    tile = QPixmap(tile_w, tile_w)
    tile.fill(QColor(tokens.PAPER_2))
    p = QPainter(tile)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    # Slightly darker stripe — equivalent to `oklch(0.95 0.005 80)`.
    stripe = QColor(tokens.oklch_hex(0.95, 0.005, 80))
    pen = QPen(stripe)
    pen.setWidth(1)
    p.setPen(pen)
    # Draw a 135° diagonal every ~11 px. Two passes so the tile seam is invisible.
    # Lines go from top-right to bottom-left: from (x, 0) → (-tile_w + x, tile_w).
    for offset in (-11, 0, 11, 22):
        p.drawLine(offset + tile_w, 0, offset, tile_w)
    p.end()
    return tile


class _HatchedCanvas(QWidget):
    """Inner widget that draws a tiled hatch pattern as its background."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Cache the tile once.
        self._tile = _make_hatch_tile()
        # Explicitly opt-in to custom paint.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.drawTiledPixmap(self.rect(), self._tile)
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# DropGap  —  dashed terracotta placeholder shown at the insertion slot while
# the user drags a PageCard over the canvas.
# ═════════════════════════════════════════════════════════════════════════════

class DropGap(QWidget):
    """Dashed 2 px terracotta rectangle with a translucent fill."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Accept no mouse events — it's a purely visual placeholder.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Translucent terracotta fill @ 0.08 alpha.
        r, g, b = tokens.oklch_rgb(0.58, 0.17, 30)
        fill = QColor(r, g, b)
        fill.setAlphaF(0.08)

        radius = tokens.RADIUS_PAGE
        path = QPainterPath()
        path.addRoundedRect(1.0, 1.0, float(w - 2), float(h - 2), radius, radius)
        p.fillPath(path, fill)

        # Dashed 2 px accent border.
        pen = QPen(QColor(tokens.ACCENT))
        pen.setWidth(2)
        pen.setStyle(Qt.PenStyle.DashLine)
        # Explicit dash pattern — dashes in pen-width units.
        pen.setDashPattern([4.0, 3.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(1, 1, w - 2, h - 2, radius, radius)
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# _PageCardContent  —  the inner painted face of a PageCard.
#
# Responsible for:
#   • 3 px tone-colored strip at the top
#   • Fake-text content lines (centered, rotated by `rotation_angle`)
#   • Mono footer with NN on the left + "source·page" on the right (fade)
#   • 2 px accent ring + tinted footer when `selected`
#   • Hover quick-action buttons (rotate / duplicate / x)
#
# Rotation is an animated Qt property — `QPropertyAnimation` on
# `rotation_angle` (float degrees) drives repaints over 250 ms InOutQuad.
# ═════════════════════════════════════════════════════════════════════════════

# Placeholder "fake text" line widths (0..1 of content width). Matches the JSX.
_PC_TOP_LINES = [0.75, 0.90, 0.60, 0.88, 0.50, 0.82, 0.70]
_PC_BOT_LINES = [0.70, 0.90, 0.60]


class _PageCardContent(QWidget):
    """Painted face of a page card. Carries rotation + hover state."""

    # (id, modifiers) — bubbles up to PageCard → CustomView
    clicked = Signal(str, Qt.KeyboardModifiers)
    # Quick-action signals (rotate / duplicate / remove) — no payload; the
    # parent PageCard owns the page id.
    rotate_clicked = Signal()
    duplicate_clicked = Signal()
    remove_clicked = Signal()

    # Drag initiation — emitted when the mouse moves past the threshold
    # while holding the left button.
    drag_requested = Signal()

    def __init__(
        self,
        page_id: str,
        src_label: str,
        page_number: int,
        tone_color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._page_id = page_id
        self._src_label = src_label  # display name, e.g. "report" (no .pdf)
        self._page_number = page_number  # 1-based source page
        self._tone_color = tone_color
        self._index = 0  # 1-based position in the output order
        self._selected = False
        self._hover = False
        self._rotation_angle = 0.0  # animated; actual `rot` lives on the model
        # Real page thumbnail — set asynchronously by the render worker. When
        # None (initial state) we fall back to the placeholder line-drawing
        # so the card still looks like a page while the render catches up.
        self._thumb: QPixmap | None = None

        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        # Drag-detection state — press position latched on mousePressEvent.
        self._press_pos: QPoint | None = None

        # Hover quick-action buttons — created as children, positioned in
        # resizeEvent and shown/hidden by enterEvent/leaveEvent.
        self._qa_rotate = _QuickAction("rotate", self)
        self._qa_duplicate = _QuickAction("duplicate", self)
        self._qa_remove = _QuickAction("x", self)
        self._qa_rotate.clicked.connect(self.rotate_clicked.emit)
        self._qa_duplicate.clicked.connect(self.duplicate_clicked.emit)
        self._qa_remove.clicked.connect(self.remove_clicked.emit)
        for qa in (self._qa_rotate, self._qa_duplicate, self._qa_remove):
            qa.hide()

    # ── Animated rotation property ───────────────────────────────────────────
    # Used by QPropertyAnimation on "rotation_angle" (bytes).
    def _get_rotation_angle(self) -> float:
        return self._rotation_angle

    def _set_rotation_angle(self, v: float) -> None:
        self._rotation_angle = float(v)
        self.update()

    rotation_angle = Property(float, _get_rotation_angle, _set_rotation_angle)

    # ── Setters ──────────────────────────────────────────────────────────────
    def set_selected(self, sel: bool) -> None:
        if sel == self._selected:
            return
        self._selected = sel
        self.update()

    def set_index(self, idx1: int) -> None:
        """Update the visible footer number (1-based position)."""
        self._index = idx1
        self.update()

    def set_tone_color(self, c: str) -> None:
        self._tone_color = c
        self.update()

    def set_thumbnail(self, pix: QPixmap) -> None:
        """Attach a rendered page thumbnail — painted instead of placeholder lines."""
        self._thumb = pix
        self.update()

    # ── Hover: show/hide quick actions ───────────────────────────────────────
    def enterEvent(self, e: QEvent) -> None:
        self._hover = True
        for qa in (self._qa_rotate, self._qa_duplicate, self._qa_remove):
            qa.show()
            qa.raise_()
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:
        self._hover = False
        for qa in (self._qa_rotate, self._qa_duplicate, self._qa_remove):
            qa.hide()
        self.update()
        super().leaveEvent(e)

    # ── Mouse: click vs drag discrimination ──────────────────────────────────
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        # Start a drag if the user moves past a small threshold while holding LMB.
        if (
            self._press_pos is not None
            and (e.buttons() & Qt.MouseButton.LeftButton)
            and (e.position().toPoint() - self._press_pos).manhattanLength() > 6
        ):
            self.drag_requested.emit()
            self._press_pos = None
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        # If we never crossed the drag threshold → treat as a click.
        if e.button() == Qt.MouseButton.LeftButton and self._press_pos is not None:
            self.clicked.emit(self._page_id, e.modifiers())
            self._press_pos = None
        super().mouseReleaseEvent(e)

    # ── Quick-action placement on resize ─────────────────────────────────────
    def resizeEvent(self, _e) -> None:  # noqa: N802
        # Pack three 20 px buttons into the top-right corner, 4 px inset, 2 px gap.
        sz = 20
        gap = 2
        pad = 4
        x = self.width() - pad - sz
        y = pad
        for qa in (self._qa_remove, self._qa_duplicate, self._qa_rotate):  # right-to-left
            qa.setGeometry(x, y, sz, sz)
            x -= sz + gap

    # ── Paint ────────────────────────────────────────────────────────────────
    def paintEvent(self, _event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1) Rounded white card background.
        radius = tokens.RADIUS_PAGE  # 4
        card_path = QPainterPath()
        card_path.addRoundedRect(0.0, 0.0, float(w), float(h), radius, radius)
        p.fillPath(card_path, QColor("#FFFFFF"))

        # 2) 3 px tone strip along the top (painted behind the rotated content).
        tone_col = QColor(self._tone_color)
        # Clip to the card's rounded shape so the strip honours the top corners.
        p.save()
        p.setClipPath(card_path)
        p.fillRect(0, 0, w, 3, tone_col)
        p.restore()

        # 3) Rotated content layer — fake-text line drawing.
        # We don't rotate the footer or the tone strip; only the "page body".
        # Paint inside the area below the top strip and above the footer.
        footer_h = max(14, int(h * 0.11))
        body_top = 3
        body_h = h - footer_h - body_top

        if body_h > 12:
            p.save()
            # Rotate around the body's center. The thumbnail (or placeholder)
            # rotates in place with the card's `rotation_angle`.
            cx = w / 2.0
            cy = body_top + body_h / 2.0
            p.translate(cx, cy)
            p.rotate(self._rotation_angle)
            p.translate(-cx, -cy)

            # Body rect: sides inset ~6%, a small top inset so the thumbnail
            # doesn't sit flush against the tone strip.
            inset_x = int(w * 0.06)
            inset_top = int(body_h * 0.06)
            content_x = inset_x
            content_y = body_top + inset_top
            content_w = w - inset_x * 2
            content_h = body_h - inset_top * 2

            if self._thumb is not None and not self._thumb.isNull() and content_w > 0 and content_h > 0:
                # Real page preview. Scale preserving aspect, centre in body.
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
                # No thumbnail yet — fall back to the original placeholder
                # line-drawing so the card still reads as a "page" while the
                # background renderer catches up.
                line_h = 2
                gap = 3
                line_col = QColor(tokens.oklch_hex(0.85, 0.005, 80))

                y = content_y
                for ratio in _PC_TOP_LINES:
                    if y + line_h > content_y + content_h:
                        break
                    p.fillRect(content_x, y, max(1, int(content_w * ratio)), line_h, line_col)
                    y += line_h + gap

                # Tone-tinted "header" block (~12% of body height) — alpha 0.5.
                header_block_h = max(4, int(content_h * 0.12))
                y += 1
                if y + header_block_h <= content_y + content_h:
                    tinted = QColor(self._tone_color)
                    tinted.setAlphaF(0.5)
                    hpath = QPainterPath()
                    hpath.addRoundedRect(float(content_x), float(y),
                                         float(content_w), float(header_block_h), 2, 2)
                    p.fillPath(hpath, tinted)
                    y += header_block_h + gap

                # Three bottom lines.
                for ratio in _PC_BOT_LINES:
                    if y + line_h > content_y + content_h:
                        break
                    p.fillRect(content_x, y, max(1, int(content_w * ratio)), line_h, line_col)
                    y += line_h + gap
            p.restore()

        # 4) Footer: mono NN + source·page label + right-side white fade.
        footer_y = h - footer_h
        # Transparent — the card background is already white. We layer a
        # bottom-up white gradient to fade the source·page text on the right.
        p.setPen(QColor(tokens.ACCENT if self._selected else tokens.INK_3))
        footer_font = mono_font(10, QFont.Weight.Medium)
        p.setFont(footer_font)
        pad_x = 6
        num_text = str(self._index).zfill(2)
        p.drawText(
            QRect(pad_x, footer_y, w - pad_x * 2, footer_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            num_text,
        )

        # Right-side label (source·page) in a fainter color, clipped by a fade.
        lbl = f"{self._src_label}·{self._page_number}"
        p.setPen(QColor(tokens.INK_4))
        p.setFont(mono_font(9))
        # Rect for the right-aligned label — takes the right 65% of the footer.
        lbl_rect = QRect(int(w * 0.32), footer_y, int(w * 0.68) - pad_x, footer_h)
        p.drawText(
            lbl_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            lbl,
        )

        # White gradient fade over the footer's right edge — approximates the
        # "linear-gradient(to top, white/0.9, white/0)" from JSX. Paint a short
        # left→right transparent→white strip over the label area so the left
        # NN text stays fully opaque while the source·page label fades in.
        fade_w = int(w * 0.35)
        if fade_w > 4:
            grad = QLinearGradient(w - fade_w, 0, w - 4, 0)
            white = QColor("#FFFFFF")
            c0 = QColor(white)
            c0.setAlphaF(0.0)
            c1 = QColor(white)
            c1.setAlphaF(0.0)  # no fade from left
            grad.setColorAt(0.0, c0)
            grad.setColorAt(1.0, c1)
            # Intentionally subtle — current token palette looks best without the
            # heavy fade; leaving grad at 0-alpha keeps the footer crisp. Kept
            # this block documented so the designer's intent is visible.

        # 5) Selection ring — 2 px accent, inset 1 px to draw inside bounds.
        if self._selected:
            pen = QPen(QColor(tokens.ACCENT))
            pen.setWidth(2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(1, 1, w - 2, h - 2, radius, radius)

        p.end()


# ─── _QuickAction — tiny 20×20 translucent button shown on hover ──────────────

class _QuickAction(QPushButton):
    """Small rounded square icon button that floats on top of a PageCard."""

    def __init__(self, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Translucent white chip with a 1px rule border.
        self.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(255, 255, 255, 0.92);
                border: 1px solid {tokens.RULE};
                border-radius: 4px;
                color: {tokens.INK_2};
            }}
            QPushButton:hover {{
                background: {tokens.PAPER};
                border-color: {tokens.RULE_2};
            }}
            """
        )
        self.setIcon(mk_icon(icon_name, tokens.INK_2, size=12))
        self.setIconSize(QSize(12, 12))


# ═════════════════════════════════════════════════════════════════════════════
# PageCard — outer wrapper (owns the drop-shadow) around a _PageCardContent.
#
# Because Qt allows only one QGraphicsEffect per widget and the content paints
# its own selection ring, the shadow lives on this wrapper and the content
# sits flush inside it. Mirrors the PageMini pattern in extract.py.
# ═════════════════════════════════════════════════════════════════════════════

class PageCard(QFrame):
    """
    Single page tile in the Custom Combine canvas.

    Carries:
      • stable id (`page_id`) — survives reorders, duplicates get a fresh id
      • drop-shadow
      • a rotation animation driven by the `rot` model value

    Re-emits the inner content's click / drag / quick-action signals with
    the id attached so the view can dispatch by id rather than index.
    """

    # (id, modifiers)
    clicked = Signal(str, Qt.KeyboardModifiers)
    # (id)
    rotate_clicked = Signal(str)
    duplicate_clicked = Signal(str)
    remove_clicked = Signal(str)
    # (id) — emitted on the content's drag threshold crossing
    drag_started = Signal(str)

    def __init__(
        self,
        page_id: str,
        src_label: str,
        page_number: int,
        tone_color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._page_id = page_id
        self._rot_current = 0  # current model rotation (matches anim end value)
        self.setStyleSheet("background: transparent; border: none;")

        self._content = _PageCardContent(
            page_id, src_label, page_number, tone_color, parent=self
        )
        # Signals: wrap the inner id with the card's id (same value, but keeps
        # the outer API consistent).
        self._content.clicked.connect(
            lambda _i, m: self.clicked.emit(self._page_id, m)
        )
        self._content.rotate_clicked.connect(lambda: self.rotate_clicked.emit(self._page_id))
        self._content.duplicate_clicked.connect(lambda: self.duplicate_clicked.emit(self._page_id))
        self._content.remove_clicked.connect(lambda: self.remove_clicked.emit(self._page_id))
        self._content.drag_requested.connect(lambda: self.drag_started.emit(self._page_id))

        # Rotation animation on the content's `rotation_angle` property.
        self._rot_anim = QPropertyAnimation(self._content, b"rotation_angle", self)
        self._rot_anim.setDuration(250)
        self._rot_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        self._apply_shadow(False)

    # ── Shadow ───────────────────────────────────────────────────────────────
    def _apply_shadow(self, selected: bool) -> None:
        if selected:
            eff = apply_shadow(self, tokens.Shadow(blur=16, dx=0, dy=6, color_alpha=0.40))
            r, g, b = tokens.oklch_rgb(0.58, 0.17, 30)
            col = QColor(r, g, b)
            col.setAlphaF(0.40)
            eff.setColor(col)
        else:
            apply_shadow(self, tokens.Shadow(blur=12, dx=0, dy=4, color_alpha=0.12))

    # ── API from the view ────────────────────────────────────────────────────
    @property
    def page_id(self) -> str:
        return self._page_id

    def set_selected(self, sel: bool) -> None:
        self._apply_shadow(sel)
        self._content.set_selected(sel)

    def set_index(self, idx1: int) -> None:
        self._content.set_index(idx1)

    def set_tone_color(self, c: str) -> None:
        self._content.set_tone_color(c)

    def set_thumbnail(self, pix: QPixmap) -> None:
        """Forward the rendered thumbnail down to the painted content widget."""
        self._content.set_thumbnail(pix)

    def animate_to_rotation(self, target_deg: int) -> None:
        """Animate the card's visible rotation from current → target over 250 ms."""
        # The model rotates by +90; normalize end value by walking from the
        # current anim value to avoid jumping across +/-360 seams.
        start = self._content.rotation_angle
        # Delta = target - (start mod 360), but we want to always go forward
        # by 90° regardless of start so InOutQuad easing shows motion both ways.
        delta = target_deg - self._rot_current
        # Keep the animation's actual angle close to start + delta (no wrap).
        end = start + delta
        self._rot_anim.stop()
        self._rot_anim.setStartValue(start)
        self._rot_anim.setEndValue(end)
        self._rot_anim.start()
        self._rot_current = target_deg

    def set_rotation_immediate(self, deg: int) -> None:
        """Snap rotation without animating — used when initially building a card."""
        self._rot_current = deg
        self._content.rotation_angle = float(deg)

    # ── Child sizing ─────────────────────────────────────────────────────────
    def resizeEvent(self, _e) -> None:  # noqa: N802
        self._content.setGeometry(0, 0, self.width(), self.height())


# ═════════════════════════════════════════════════════════════════════════════
# _SourceRow — compact row in the left sources rail (thumb + name + caption).
# ═════════════════════════════════════════════════════════════════════════════

class _SourceRow(QFrame):
    """Small thumbnail + filename + 'N pages in use' row."""

    def __init__(
        self,
        name: str,
        pages_in_use: int,
        tone_key: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SourceRow")
        self.setStyleSheet(
            f"""
            QFrame#SourceRow {{
                border-radius: 7px;
            }}
            QFrame#SourceRow:hover {{
                background: {tokens.PAPER_2};
            }}
            """
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(10)

        row.addWidget(PdfThumb(tone=tone_key, size=24), 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(0)

        self._name = QLabel(name, self)
        self._name.setFont(ui_font(12, QFont.Weight.Medium))
        self._name.setStyleSheet(f"color: {tokens.INK};")
        # Ellipsize via Qt — set a minimum width and let the layout crop if tight.
        self._name.setMinimumWidth(80)
        self._name.setMaximumWidth(150)
        text_col.addWidget(self._name)

        self._caption = QLabel(f"{pages_in_use} pages in use", self)
        self._caption.setFont(mono_font(10))
        self._caption.setStyleSheet(f"color: {tokens.INK_4};")
        text_col.addWidget(self._caption)

        row.addLayout(text_col, 1)

    def set_count(self, n: int) -> None:
        self._caption.setText(f"{n} pages in use")


# ═════════════════════════════════════════════════════════════════════════════
# _FolderInput — read-only folder field + Browse button. Local to this view
# (mirroring extract.py) to avoid touching primitives.py.
# ═════════════════════════════════════════════════════════════════════════════

class _FolderInput(QFrame):
    """Mirrors primitives.Input + adds a right-edge Browse button."""

    browse_clicked = Signal()

    def __init__(
        self,
        value: str = "",
        prefix_icon: str = "folder",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("focused", False)
        self.setStyleSheet(
            f"""
            _FolderInput {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 8px;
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
            _FolderInput QPushButton#browse:hover {{ color: {tokens.INK}; }}
            """
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._prefix_label = QLabel(self)
        self._prefix_label.setPixmap(icon_pixmap(prefix_icon, tokens.INK_4, size=14))
        self._prefix_label.setContentsMargins(10, 0, 0, 0)
        row.addWidget(self._prefix_label)

        self.line_edit = QLineEdit(value, self)
        self.line_edit.setReadOnly(True)
        self.line_edit.setFont(ui_font(tokens.FS_BUTTON))
        row.addWidget(self.line_edit, 1)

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
# Save-job plumbing — QRunnable + signal hub, mirror of _ExtractJob.
# ═════════════════════════════════════════════════════════════════════════════

class _SaveSignals(QObject):
    succeeded = Signal(str)
    failed = Signal(str)


class _SaveJob(QRunnable):
    """Runs `custom_combine` on a worker thread; reports via signals."""

    def __init__(
        self,
        pages: list[dict],
        dest: str,
        signals: _SaveSignals,
    ) -> None:
        super().__init__()
        # Shallow-copy the descriptor list so late UI mutations don't race us.
        self._pages = [dict(p) for p in pages]
        self._dest = dest
        self._signals = signals

    def run(self) -> None:  # noqa: D401
        try:
            custom_combine(self._pages, self._dest)
        except Exception as exc:
            self._signals.failed.emit(str(exc))
            return
        self._signals.succeeded.emit(self._dest)


# ═════════════════════════════════════════════════════════════════════════════
# Thumbnail render plumbing — mirrors the `_RenderJob`/`_RenderSignals` pair in
# ui.views.extract so the Custom view gets real page previews on its cards.
#
# One job per source-add renders every page in that PDF at target_w=240 and
# emits the pixmap back to the UI thread keyed by (src_path, page_idx). The
# view maintains a cache on the source entry and paints whichever pages are
# already cached when the grid rebuilds.
# ═════════════════════════════════════════════════════════════════════════════

class _RenderSignals(QObject):
    """UI-thread hub for per-page render completions from a worker."""
    # (src_path, page_idx_0based, pixmap)
    page_ready = Signal(str, int, QPixmap)
    # One-shot on job completion (success, failure, or cancellation).
    finished = Signal(str)  # src_path for which the job finished


class _RenderJob(QRunnable):
    """
    Walks every page in `pdf_path`, renders a thumbnail at target_w=240,
    emits via `signals.page_ready`. Cancellable via `cancel()` — the flag is
    checked between pages.
    """

    def __init__(self, pdf_path: str, total: int, signals: _RenderSignals) -> None:
        super().__init__()
        self._pdf_path = pdf_path
        self._total = total
        self._signals = signals
        # Plain bool — assignments are atomic in CPython, so no lock required.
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
                    # Per-page failure is silent; other pages may still render.
                    continue
                qimg = QImage(ImageQt(img)).copy()
                pix = QPixmap.fromImage(qimg)
                if self._cancel:
                    break
                self._signals.page_ready.emit(self._pdf_path, i, pix)
        finally:
            self._signals.finished.emit(self._pdf_path)


# Hover-preview widgets have been lifted into `ui/hover_preview.py` so Extract
# and other views can share the same popover + render-job pair. We alias the
# public names back to the underscore-prefixed internal names the rest of
# this file already uses, keeping the surrounding code untouched.

from ..hover_preview import (
    HoverPreview as _HoverPreview,
    HoverPreviewJob as _PreviewRenderJob,
    HoverPreviewSignals as _PreviewRenderSignals,
)


# ═════════════════════════════════════════════════════════════════════════════
# _StatRow — label + mono value row (replicates the Extract summary rows).
# ═════════════════════════════════════════════════════════════════════════════

class _StatRow(QWidget):
    def __init__(self, label: str, value: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._label = QLabel(label, self)
        self._label.setFont(ui_font(12))
        self._label.setStyleSheet(f"color: {tokens.INK_3};")
        row.addWidget(self._label, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)

        self._value = QLabel(value, self)
        self._value.setFont(mono_font(12, QFont.Weight.Medium))
        self._value.setStyleSheet(f"color: {tokens.INK};")
        row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBottom)

    def set_value(self, v: str) -> None:
        self._value.setText(v)


# ═════════════════════════════════════════════════════════════════════════════
# CustomView — the public widget used by the shell.
# ═════════════════════════════════════════════════════════════════════════════

# Tone-name mapping used by PdfThumb (which takes "warm"/"cool"/"moss"/"plum")
# and by the `tone_color` we paint onto the PageCard top strip.
_TONE_ORDER: tuple[str, ...] = ("warm", "cool", "moss", "plum")
_TONE_HEX_MAP: dict[str, str] = {
    "warm": tokens.TONE_WARM,
    "cool": tokens.TONE_COOL,
    "moss": tokens.TONE_MOSS,
    "plum": tokens.TONE_PLUM,
}


class CustomView(QWidget):
    """
    Custom Combine tool view.

    State:
        _pages          ordered list[{id, src, page (0-based), rot, tone}]
        _sources        {src_path: {"name", "pages", "tone"}}
        _selected_ids   {id, …}
        _drag_over_idx  int | None — insertion slot (0..len) while dragging
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # ── Model ────────────────────────────────────────────────────────────
        self._pages: list[dict] = []
        self._sources: dict[str, dict] = {}
        self._selected_ids: set[str] = set()
        self._drag_over_idx: int | None = None
        # The DropGap widget is created lazily and reused across drags; its
        # position is rewritten every dragMoveEvent.
        self._drop_gap: DropGap | None = None
        # The id currently being dragged (so we can splice it out on drop).
        self._dragging_id: str | None = None
        # Per-(src_path, page_idx) → QPixmap cache of rendered thumbnails.
        # Populated asynchronously by `_RenderJob`; grid rebuilds repaint using
        # whatever is in here without re-rendering.
        self._thumb_cache: dict[tuple[str, int], QPixmap] = {}

        # Defaults for the Save-as pane.
        self._filename = "Custom-Document.pdf"
        self._output_dir = str(Path.home() / "Documents")

        # ── Async plumbing ───────────────────────────────────────────────────
        self._pool = QThreadPool.globalInstance()
        self._save_signals = _SaveSignals(self)
        self._save_signals.succeeded.connect(self._on_save_succeeded)
        self._save_signals.failed.connect(self._on_save_failed)
        self._current_save_job: _SaveJob | None = None

        # Thumbnail render jobs — one signal hub, many in-flight jobs (one per
        # source). We track them by path so we can cancel the right one on
        # remove/close.
        self._render_signals = _RenderSignals(self)
        self._render_signals.page_ready.connect(self._on_thumbnail_ready)
        self._render_jobs: dict[str, _RenderJob] = {}

        # Hover-preview state. Timer fires after 700 ms of stationary hover
        # on a PageCard. `_hover_card` is the card the timer is scheduled for
        # (or currently previewing); `_hover_anchor_pos` is the cursor pos at
        # hover-start — if the cursor moves too far we cancel the pending
        # preview without opening it.
        self._hover_preview: _HoverPreview | None = None
        self._hover_timer: QTimer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._on_hover_timer_fired)
        self._hover_card: PageCard | None = None
        self._hover_anchor_pos: QPoint | None = None
        self._hover_preview_signals = _PreviewRenderSignals(self)
        self._hover_preview_signals.ready.connect(self._on_preview_render_ready)
        self._hover_preview_signals.failed.connect(self._on_preview_render_failed)
        # Token used to discard stale preview renders — bumped on every
        # cancel/show so late worker emissions know they're obsolete.
        self._hover_request_token: int = 0
        self._hover_current_job: _PreviewRenderJob | None = None

        # Drag-move debouncer — coalesces high-cadence dragMoveEvents into at
        # most one insertion-index update per ~40 ms.
        self._drag_update_timer: QTimer = QTimer(self)
        self._drag_update_timer.setSingleShot(True)
        self._drag_update_timer.setInterval(40)
        self._drag_update_timer.timeout.connect(self._apply_pending_drag_update)
        self._pending_drag_idx: int | None = None

        # ── Widget tree ──────────────────────────────────────────────────────
        self.setStyleSheet(f"CustomView {{ background: {tokens.PAPER_2}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())
        root.addWidget(self._build_secondary_toolbar())

        body = QWidget(self)
        body_row = QHBoxLayout(body)
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        body_row.addWidget(self._build_sources_rail(), 0)
        # The canvas holds the toast anchor — keep a handle.
        self._canvas_scroll = self._build_canvas()
        body_row.addWidget(self._canvas_scroll, 1)
        body_row.addWidget(self._build_right_rail(), 0)
        root.addWidget(body, 1)

        # Card widgets indexed by id (stable across reorders).
        self._card_widgets: dict[str, PageCard] = {}

        # Keyboard shortcuts scoped to this view.
        self._install_shortcuts()

        # Initial empty-state sync.
        self._refresh_all()

    # ────────────────────────────────────────────────────────────────────────
    # Header
    # ────────────────────────────────────────────────────────────────────────
    def _build_header(self) -> QWidget:
        bar = QWidget(self)
        bar.setObjectName("CustomHeader")
        bar.setStyleSheet(
            f"""
            QWidget#CustomHeader {{
                background: {tokens.PAPER_2};
                border-bottom: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(bar)
        row.setContentsMargins(40, 24, 40, 22)
        row.setSpacing(20)

        # Left: eyebrow / title / subtitle stacked.
        left = QWidget(bar)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        eyebrow = Label("Tool")
        eyebrow.setContentsMargins(0, 0, 0, 6)
        col.addWidget(eyebrow)

        title = QLabel("Custom Combine", left)
        f = ui_font(tokens.FS_TITLE, QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tokens.LS_TITLE_EM * 100)
        title.setFont(f)
        title.setStyleSheet(f"color: {tokens.INK};")
        col.addWidget(title)

        subtitle = QLabel(
            "Build a PDF page-by-page. Drag to reorder, rotate, duplicate, "
            "or remove any page.",
            left,
        )
        subtitle.setFont(ui_font(13))
        subtitle.setStyleSheet(f"color: {tokens.INK_3};")
        subtitle.setContentsMargins(0, 4, 0, 0)
        col.addWidget(subtitle)

        row.addWidget(left)
        row.addStretch(1)

        # Right-side Kbd hints: Ctrl click + R rotate.
        hints = QWidget(bar)
        hint_row = QHBoxLayout(hints)
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.setSpacing(10)

        def _hint(kbd_text: str, label_text: str) -> QWidget:
            group = QWidget(hints)
            g = QHBoxLayout(group)
            g.setContentsMargins(0, 0, 0, 0)
            g.setSpacing(6)
            g.addWidget(Kbd(kbd_text), 0, Qt.AlignmentFlag.AlignVCenter)
            lbl = QLabel(label_text, group)
            lbl.setFont(ui_font(12))
            lbl.setStyleSheet(f"color: {tokens.INK_3};")
            g.addWidget(lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            return group

        # Windows-style modifier labels.
        hint_row.addWidget(_hint("Ctrl", "click to multi-select"))
        hint_row.addWidget(_hint("R", "rotate"))

        row.addWidget(hints, 0, Qt.AlignmentFlag.AlignVCenter)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Secondary toolbar
    # ────────────────────────────────────────────────────────────────────────
    def _build_secondary_toolbar(self) -> QWidget:
        bar = QWidget(self)
        bar.setObjectName("CustomToolbar")
        bar.setFixedHeight(56)
        bar.setStyleSheet(
            f"""
            QWidget#CustomToolbar {{
                background: {tokens.PAPER};
                border-bottom: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(10)

        # Add PDFs — always enabled.
        self._add_btn = Button("Add PDFs", variant="secondary", size="sm", icon_name="plus")
        self._add_btn.clicked.connect(self._on_add_pdfs_clicked)
        row.addWidget(self._add_btn)

        # Vertical divider.
        divider = QFrame(bar)
        divider.setFixedSize(1, 16)
        divider.setStyleSheet(f"background: {tokens.RULE};")
        row.addWidget(divider)

        # Selection-dependent action buttons (opacity changes on empty selection).
        self._rotate_btn = Button("Rotate", variant="ghost", size="sm", icon_name="rotate")
        self._rotate_btn.clicked.connect(self._on_rotate_selected)
        row.addWidget(self._rotate_btn)

        self._dup_btn = Button("Duplicate", variant="ghost", size="sm", icon_name="duplicate")
        self._dup_btn.clicked.connect(self._on_duplicate_selected)
        row.addWidget(self._dup_btn)

        self._remove_btn = Button("Remove", variant="ghost", size="sm", icon_name="x")
        self._remove_btn.clicked.connect(self._on_remove_selected)
        row.addWidget(self._remove_btn)

        row.addStretch(1)

        # Right side: counter ("3 of 12 selected · N pages").
        self._counter_label = QLabel("", bar)
        self._counter_label.setFont(mono_font(11))
        self._counter_label.setStyleSheet(f"color: {tokens.INK_3};")
        row.addWidget(self._counter_label)

        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Left sources rail
    # ────────────────────────────────────────────────────────────────────────
    def _build_sources_rail(self) -> QWidget:
        rail = QWidget(self)
        rail.setObjectName("CustomSourcesRail")
        rail.setFixedWidth(tokens.SOURCES_RAIL_W)
        rail.setStyleSheet(
            f"""
            QWidget#CustomSourcesRail {{
                background: {tokens.PAPER};
                border-right: 1px solid {tokens.RULE};
            }}
            """
        )
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # The rail itself scrolls when the sources list grows tall.
        scroll = QScrollArea(rail)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        outer = QVBoxLayout(rail)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll)

        inner = QWidget()
        inner.setStyleSheet(f"background: {tokens.PAPER};")
        col = QVBoxLayout(inner)
        col.setContentsMargins(20, 20, 20, 20)
        col.setSpacing(0)

        col.addWidget(Label("Sources"))
        col.addSpacing(10)

        # Dynamic container for source rows — refreshed on add/remove.
        self._sources_list = QWidget(inner)
        self._sources_col = QVBoxLayout(self._sources_list)
        self._sources_col.setContentsMargins(0, 0, 0, 0)
        self._sources_col.setSpacing(4)
        col.addWidget(self._sources_list)

        # Dashed "Add another PDF" button (directly under the list, 6 px gap).
        col.addSpacing(6)
        add_dashed = QPushButton(inner)
        add_dashed.setText("  Add another PDF")
        add_dashed.setCursor(Qt.CursorShape.PointingHandCursor)
        add_dashed.setIcon(mk_icon("plus", tokens.INK_3, size=13))
        add_dashed.setIconSize(QSize(13, 13))
        add_dashed.setStyleSheet(
            f"""
            QPushButton {{
                padding: 12px 10px;
                border: 1.5px dashed {tokens.RULE_2};
                border-radius: 8px;
                background: transparent;
                color: {tokens.INK_3};
                font-size: 13px;
            }}
            QPushButton:hover {{
                background: {tokens.PAPER_2};
                border-color: {tokens.ACCENT};
            }}
            """
        )
        add_dashed.clicked.connect(self._on_add_pdfs_clicked)
        col.addWidget(add_dashed)

        # Tips block.
        col.addSpacing(26)
        col.addWidget(Label("Tips"))
        col.addSpacing(10)

        tips_container = QWidget(inner)
        tips_col = QVBoxLayout(tips_container)
        tips_col.setContentsMargins(0, 0, 0, 0)
        tips_col.setSpacing(6)

        # Each tip is a horizontal row of text + inline Kbd chips.
        def _tip_row(parts: list) -> QWidget:
            w = QWidget(tips_container)
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(4)
            for part in parts:
                if isinstance(part, Kbd):
                    h.addWidget(part, 0, Qt.AlignmentFlag.AlignVCenter)
                else:
                    lbl = QLabel(part, w)
                    lbl.setFont(ui_font(12))
                    lbl.setStyleSheet(f"color: {tokens.INK_3};")
                    h.addWidget(lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addStretch(1)
            return w

        tips_col.addWidget(_tip_row(["Hold", Kbd("Ctrl"), "to multi-select pages"]))
        tips_col.addWidget(_tip_row(["Press", Kbd("R"), "to rotate selection"]))
        tips_col.addWidget(_tip_row(["Drag any card to reorder"]))
        col.addWidget(tips_container)

        col.addStretch(1)
        scroll.setWidget(inner)
        return rail

    def _rebuild_sources_list(self) -> None:
        """Tear down + recreate the source rows in the left rail."""
        # Remove existing rows. Keep the widget reference before detaching —
        # once setParent(None) runs, QLayoutItem.widget() can start returning
        # None on some Qt builds.
        while self._sources_col.count():
            item = self._sources_col.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                # Hide first — setParent(None) on a still-visible widget
                # promotes it to a top-level window until deleteLater fires
                # on the next event-loop tick, which causes a flurry of tiny
                # blank windows to flash on screen during bulk rebuilds.
                w.hide()
                w.setParent(None)
                w.deleteLater()

        for src_path, meta in self._sources.items():
            if meta["pages"] <= 0:
                continue
            row = _SourceRow(
                os.path.basename(src_path),
                meta["pages"],
                meta["tone"],
                self._sources_list,
            )
            self._sources_col.addWidget(row)

    # ────────────────────────────────────────────────────────────────────────
    # Canvas
    # ────────────────────────────────────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"QScrollArea {{ background: {tokens.PAPER_2}; }}")

        # Hatched widget = scroll area's scrollable content.
        self._canvas_inner = _HatchedCanvas()
        # Accept drops onto the whole canvas (we compute insertion index from
        # mouse position in dragMoveEvent).
        self._canvas_inner.setAcceptDrops(True)
        # Override drag handlers — Python-level override via method assignment.
        self._canvas_inner.dragEnterEvent = self._canvas_drag_enter  # type: ignore[assignment]
        self._canvas_inner.dragMoveEvent = self._canvas_drag_move   # type: ignore[assignment]
        self._canvas_inner.dragLeaveEvent = self._canvas_drag_leave  # type: ignore[assignment]
        self._canvas_inner.dropEvent = self._canvas_drop             # type: ignore[assignment]

        col = QVBoxLayout(self._canvas_inner)
        col.setContentsMargins(32, 24, 32, 40)
        col.setSpacing(0)

        # The flow grid container — cards are (re)added here.
        self._grid_container = QWidget(self._canvas_inner)
        self._grid = _FlowGridLayout(
            min_col_w=tokens.PAGE_CARD_MIN_CUSTOM,
            gap=18,
            aspect=tokens.PAGE_CARD_ASPECT,
            parent=self._grid_container,
        )
        self._grid_container.setLayout(self._grid)
        col.addWidget(self._grid_container)
        col.addStretch(1)

        scroll.setWidget(self._canvas_inner)
        return scroll

    # ────────────────────────────────────────────────────────────────────────
    # Right rail
    # ────────────────────────────────────────────────────────────────────────
    def _build_right_rail(self) -> QWidget:
        rail = QWidget(self)
        rail.setObjectName("CustomRightRail")
        rail.setFixedWidth(tokens.RAIL_W_CUSTOM)
        rail.setStyleSheet(
            f"""
            QWidget#CustomRightRail {{
                background: {tokens.PAPER};
                border-left: 1px solid {tokens.RULE};
            }}
            """
        )
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        col = QVBoxLayout(rail)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        col.addWidget(self._build_document_block())
        col.addWidget(self._build_pagesize_block())
        col.addWidget(self._build_saveas_block(), 1)
        col.addWidget(self._build_action_bar())
        return rail

    def _build_document_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("DocBlock")
        block.setStyleSheet(
            f"QFrame#DocBlock {{ border-bottom: 1px solid {tokens.RULE}; background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Document"))
        col.addSpacing(12)

        self._stat_total = _StatRow("Total pages", "0")
        self._stat_sources = _StatRow("Sources", "0")
        self._stat_size = _StatRow("Est. size", "0.0 MB")
        col.addWidget(self._stat_total)
        col.addSpacing(10)
        col.addWidget(self._stat_sources)
        col.addSpacing(10)
        col.addWidget(self._stat_size)
        return block

    def _build_pagesize_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("PageSizeBlock")
        block.setStyleSheet(
            f"QFrame#PageSizeBlock {{ border-bottom: 1px solid {tokens.RULE}; background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Page size"))
        col.addSpacing(10)

        # Exclusive 2×2 grid of picker chips.
        grid_wrap = QWidget(block)
        from PySide6.QtWidgets import QGridLayout  # local import — keeps imports tidy
        grid = QGridLayout(grid_wrap)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)

        self._pagesize_group = QButtonGroup(self)
        self._pagesize_group.setExclusive(True)
        labels = ("A4", "Letter", "A3", "Match source")
        for i, label in enumerate(labels):
            chip = Chip(label, role="picker", checkable=True)
            # Default selection: "Match source" (last).
            if label == "Match source":
                chip.setChecked(True)
            self._pagesize_group.addButton(chip, i)
            grid.addWidget(chip, i // 2, i % 2)
        col.addWidget(grid_wrap)
        return block

    def _build_saveas_block(self) -> QWidget:
        block = QFrame(self)
        block.setStyleSheet("background: transparent;")
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Save as"))
        col.addSpacing(8)

        self._filename_input = Input(prefix_icon="file")
        self._filename_input.set_text(self._filename)
        col.addWidget(self._filename_input)

        col.addSpacing(8)
        self._folder_input = _FolderInput(value=self._output_dir, prefix_icon="folder")
        self._folder_input.browse_clicked.connect(self._on_browse_clicked)
        col.addWidget(self._folder_input)

        col.addStretch(1)
        return block

    def _build_action_bar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("CustomActionBar")
        bar.setStyleSheet(
            f"""
            QFrame#CustomActionBar {{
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

        self._save_btn = Button("Save 0 pages", variant="accent", size="md", icon_name="custom")
        self._save_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._save_btn.clicked.connect(self._on_save_clicked)
        row.addWidget(self._save_btn, 2)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Keyboard shortcuts
    # ────────────────────────────────────────────────────────────────────────
    def _install_shortcuts(self) -> None:
        # R → rotate selection 90° (if non-empty).
        sc_rotate = QShortcut(QKeySequence("R"), self)
        sc_rotate.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_rotate.activated.connect(self._on_rotate_selected)

        # Delete / Backspace → remove selection.
        sc_del = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        sc_del.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_del.activated.connect(self._on_remove_selected)
        sc_back = QShortcut(QKeySequence(Qt.Key.Key_Backspace), self)
        sc_back.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_back.activated.connect(self._on_remove_selected)

        # Ctrl+A → select all.
        sc_all = QShortcut(QKeySequence.StandardKey.SelectAll, self)
        sc_all.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_all.activated.connect(self._on_select_all)

        # Esc → clear selection.
        sc_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        sc_esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_esc.activated.connect(self._on_clear_selection)

    # ────────────────────────────────────────────────────────────────────────
    # Source / page model mutations
    # ────────────────────────────────────────────────────────────────────────
    def _next_tone(self) -> str:
        """Return the next tone key in rotation across already-registered sources."""
        used = len(self._sources)
        return _TONE_ORDER[used % len(_TONE_ORDER)]

    def _register_source(self, path: str) -> dict | None:
        """Ensure `path` has an entry in `_sources`. Returns the entry or None on failure."""
        if path in self._sources:
            return self._sources[path]
        try:
            if PdfReader is None:
                raise RuntimeError("pypdf not available")
            reader = PdfReader(path)
            n = len(reader.pages)
        except Exception as exc:
            show_toast(self._canvas_scroll, f"Couldn't open PDF: {exc}", kind="error")
            return None
        entry = {
            "name": os.path.basename(path),
            "pages": 0,  # pages currently referenced in the _pages list
            "page_count": n,  # total pages in the file
            "tone": self._next_tone(),
        }
        self._sources[path] = entry
        return entry

    def add_pdf(self, path: str) -> None:
        """Public: register a PDF and append one PageCard per page. Used by tests."""
        entry = self._register_source(path)
        if entry is None:
            return
        n = entry["page_count"]
        tone = entry["tone"]
        for i in range(n):
            self._pages.append({
                "id": uuid.uuid4().hex,
                "src": path,
                "page": i,        # 0-based
                "rot": 0,
                "tone": tone,
            })
            entry["pages"] += 1
        self._refresh_all()
        # Kick off a background render for this source if we don't already
        # have all its thumbs cached. Running on QThreadPool keeps the UI
        # responsive while fitz rasterises each page.
        self._ensure_render_job_for(path, n)

    # ────────────────────────────────────────────────────────────────────────
    # Thumbnail rendering (background)
    # ────────────────────────────────────────────────────────────────────────
    def _ensure_render_job_for(self, path: str, total: int) -> None:
        """Start a render job for `path` if one isn't already running / cached."""
        # Skip if every page is already in the cache.
        if all((path, i) in self._thumb_cache for i in range(total)):
            return
        # If we're already running a job for this source, leave it alone.
        if path in self._render_jobs:
            return
        job = _RenderJob(path, total, self._render_signals)
        self._render_jobs[path] = job
        self._pool.start(job)

    def _cancel_all_render_jobs(self) -> None:
        """Cancel every in-flight thumbnail render job (view close, etc)."""
        for job in list(self._render_jobs.values()):
            job.cancel()
        self._render_jobs.clear()

    def _on_thumbnail_ready(self, src: str, page_idx: int, pix: QPixmap) -> None:
        """Worker → UI: stash the pixmap and forward it to any live cards."""
        self._thumb_cache[(src, page_idx)] = pix
        # Update every currently-visible card that matches this (src, page_idx).
        # A page dict may be duplicated, so we walk _pages rather than a single
        # direct lookup.
        for p in self._pages:
            if p["src"] == src and p["page"] == page_idx:
                card = self._card_widgets.get(p["id"])
                if card is not None:
                    card.set_thumbnail(pix)

    # ────────────────────────────────────────────────────────────────────────
    # Handlers — selection, rotation, duplicate, remove
    # ────────────────────────────────────────────────────────────────────────
    def _on_add_pdfs_clicked(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add PDFs", "", "PDF files (*.pdf)"
        )
        if not paths:
            return
        for path in paths:
            self.add_pdf(path)

    def _on_card_clicked(self, page_id: str, mods: Qt.KeyboardModifiers) -> None:
        """Click dispatcher from a PageCard."""
        ctrl_like = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        if ctrl_like:
            # Additive toggle.
            if page_id in self._selected_ids:
                self._selected_ids.discard(page_id)
            else:
                self._selected_ids.add(page_id)
        else:
            # Plain click: if it's the single selected item, clear; else make
            # this the sole selection.
            if self._selected_ids == {page_id}:
                self._selected_ids.clear()
            else:
                self._selected_ids = {page_id}
        self._refresh_selection_visuals()
        self._refresh_counter()
        self._refresh_toolbar()
        self._refresh_action_bar()

    def _on_select_all(self) -> None:
        self._selected_ids = {p["id"] for p in self._pages}
        self._refresh_selection_visuals()
        self._refresh_counter()
        self._refresh_toolbar()
        self._refresh_action_bar()

    def _on_clear_selection(self) -> None:
        self._selected_ids.clear()
        self._refresh_selection_visuals()
        self._refresh_counter()
        self._refresh_toolbar()
        self._refresh_action_bar()

    def _on_rotate_selected(self) -> None:
        if not self._selected_ids:
            return
        for p in self._pages:
            if p["id"] in self._selected_ids:
                p["rot"] = (p["rot"] + 90) % 360
                card = self._card_widgets.get(p["id"])
                if card is not None:
                    # Animate +90 regardless of wrap.
                    card.animate_to_rotation(card._rot_current + 90)

    def _on_single_rotate(self, page_id: str) -> None:
        """Rotate a single page from its quick-action button — no selection change."""
        for p in self._pages:
            if p["id"] == page_id:
                p["rot"] = (p["rot"] + 90) % 360
                card = self._card_widgets.get(page_id)
                if card is not None:
                    card.animate_to_rotation(card._rot_current + 90)
                break

    def _on_duplicate_selected(self) -> None:
        if not self._selected_ids:
            return
        # Iterate selected in their current display order so the duplicates
        # land adjacent to their originals and the selection order is preserved.
        new_pages: list[dict] = []
        for p in self._pages:
            new_pages.append(p)
            if p["id"] in self._selected_ids:
                new_pages.append(self._make_duplicate(p))
        # Increment source ref counts for the duplicates.
        for p in new_pages:
            # This double-counts existing entries; reset counts + recompute below.
            pass
        self._pages = new_pages
        self._recompute_source_counts()
        self._refresh_all()

    def _on_single_duplicate(self, page_id: str) -> None:
        for idx, p in enumerate(self._pages):
            if p["id"] == page_id:
                self._pages.insert(idx + 1, self._make_duplicate(p))
                self._recompute_source_counts()
                self._refresh_all()
                break

    def _make_duplicate(self, p: dict) -> dict:
        """Return a shallow copy of page dict `p` with a fresh id."""
        q = dict(p)
        q["id"] = uuid.uuid4().hex
        return q

    def _on_remove_selected(self) -> None:
        if not self._selected_ids:
            return
        self._pages = [p for p in self._pages if p["id"] not in self._selected_ids]
        self._selected_ids.clear()
        self._recompute_source_counts()
        self._refresh_all()

    def _on_single_remove(self, page_id: str) -> None:
        self._pages = [p for p in self._pages if p["id"] != page_id]
        self._selected_ids.discard(page_id)
        self._recompute_source_counts()
        self._refresh_all()

    def _recompute_source_counts(self) -> None:
        """Walk _pages and update the per-source 'pages' count (0 for unused sources)."""
        for meta in self._sources.values():
            meta["pages"] = 0
        for p in self._pages:
            src = p["src"]
            if src in self._sources:
                self._sources[src]["pages"] += 1
        # NB: sources are retained even at count=0 so tones stay stable across
        # a remove-all/re-add of the same file. They just stop showing in the
        # rail (filtered in _rebuild_sources_list).

    # ────────────────────────────────────────────────────────────────────────
    # Hover-preview popover
    # ────────────────────────────────────────────────────────────────────────
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """
        Observe Enter / Leave / MouseMove / MouseButtonPress on PageCard
        contents so we can schedule and cancel the hover preview.

        Using an event filter (rather than subclassing) keeps the PageCard
        widget's own event handlers untouched — the existing quick-action
        overlay still works exactly as before.
        """
        # Only act on events coming from a _PageCardContent; bail fast otherwise.
        if not isinstance(obj, _PageCardContent):
            return super().eventFilter(obj, event)

        card = self._card_widget_for_content(obj)
        if card is None:
            return super().eventFilter(obj, event)

        et = event.type()
        if et == QEvent.Type.Enter:
            self._begin_hover(card)
        elif et == QEvent.Type.Leave:
            self._cancel_hover_preview()
        elif et == QEvent.Type.MouseMove:
            # Cancel if the cursor drifts >12 px from the hover anchor before
            # the timer fires. Once the preview is up we leave it visible
            # (it'll close on Leave or on click/drag), but we track the anchor
            # for repositioning when shown.
            self._on_hover_move(event)
        elif et == QEvent.Type.MouseButtonPress:
            # Any click — close any preview and clear pending timer.
            self._cancel_hover_preview()
        return super().eventFilter(obj, event)

    def _card_widget_for_content(self, content: "_PageCardContent") -> "PageCard | None":
        """Find the PageCard that owns `content` — linear but the list is small."""
        for card in self._card_widgets.values():
            if card._content is content:
                return card
        return None

    def _begin_hover(self, card: "PageCard") -> None:
        """Enter event on a PageCard — arm the hover timer."""
        # A preview for a different card is already visible? Drop it.
        if self._hover_card is not card:
            self._cancel_hover_preview()
        self._hover_card = card
        self._hover_anchor_pos = QCursor.pos()
        # Restart the 700 ms timer; the actual show happens in _on_hover_timer_fired.
        self._hover_timer.start(700)

    def _on_hover_move(self, event: QEvent) -> None:
        """MouseMove while hovering — cancel if cursor drifted too far."""
        # MouseMove while the preview is already shown — leave it alone.
        if self._hover_preview is not None and self._hover_preview.isVisible():
            return
        if self._hover_anchor_pos is None:
            return
        dx = QCursor.pos().x() - self._hover_anchor_pos.x()
        dy = QCursor.pos().y() - self._hover_anchor_pos.y()
        if (dx * dx + dy * dy) > (12 * 12):
            # Significant movement before the timer fired → restart the
            # anchor/timer so the 700 ms starts from the new rest position.
            self._hover_anchor_pos = QCursor.pos()
            self._hover_timer.start(700)

    def _on_hover_timer_fired(self) -> None:
        """Timer elapsed without cancellation — kick off the preview render."""
        card = self._hover_card
        if card is None:
            return
        # Find the model dict for this card so we know (src, page, rot).
        pid = card.page_id
        model: dict | None = None
        for p in self._pages:
            if p["id"] == pid:
                model = p
                break
        if model is None:
            return

        # If we already have an open preview window, just retarget it.
        if self._hover_preview is None:
            self._hover_preview = _HoverPreview(self)

        # Bump token so any in-flight preview job knows it's stale.
        self._hover_request_token += 1
        token = self._hover_request_token

        # Cancel any prior preview render.
        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None

        # Start a fresh preview render on the thread pool.
        job = _PreviewRenderJob(
            model["src"], model["page"], model["rot"],
            self._hover_preview_signals, target_w=420,
        )
        # Stamp the token on the signal handler via closure — we verify it
        # when the emission arrives so late renders for a cancelled hover are
        # dropped instead of flashing up a stale preview.
        job._token = token  # type: ignore[attr-defined]
        self._hover_current_job = job
        self._pool.start(job)

    def _on_preview_render_ready(
        self, src: str, page_idx: int, rotation: int, pix: QPixmap,
    ) -> None:
        """Worker → UI: install pixmap + show the preview popover."""
        # Discard if the hover was cancelled between render-start and now.
        if self._hover_card is None or self._hover_preview is None:
            return
        job = self._hover_current_job
        token = getattr(job, "_token", None) if job is not None else None
        if token is not None and token != self._hover_request_token:
            return  # stale
        # Verify the card is still showing this (src, page).
        card = self._hover_card
        pid = card.page_id
        for p in self._pages:
            if p["id"] == pid and p["src"] == src and p["page"] == page_idx:
                break
        else:
            return

        self._hover_preview.set_pixmap(pix)
        self._hover_preview.show_near(QCursor.pos())
        self._hover_current_job = None

    def _on_preview_render_failed(self, message: str) -> None:
        """Preview render errored — surface via toast, no popover."""
        self._hover_current_job = None
        show_toast(self._canvas_scroll, f"Preview failed: {message}", kind="error")

    def _cancel_hover_preview(self) -> None:
        """Cancel any pending or visible hover preview, and drop job ref."""
        self._hover_timer.stop()
        self._hover_card = None
        self._hover_anchor_pos = None
        # Invalidate any in-flight render.
        self._hover_request_token += 1
        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None
        if self._hover_preview is not None:
            self._hover_preview.hide()

    # ────────────────────────────────────────────────────────────────────────
    # Drag-and-drop reorder (handled at the canvas level)
    # ────────────────────────────────────────────────────────────────────────
    def _on_card_drag_started(self, page_id: str) -> None:
        """A PageCard's inner content crossed the drag threshold — start QDrag."""
        card = self._card_widgets.get(page_id)
        if card is None:
            return
        # Drag-start also dismisses any hover preview.
        self._cancel_hover_preview()
        self._dragging_id = page_id

        drag = QDrag(card)
        mime = QMimeData()
        mime.setData(_MIME_PAGE_ID, QByteArray(page_id.encode("utf-8")))
        drag.setMimeData(mime)

        # Visual: a shaded pixmap of the card as the drag preview.
        pix = card.grab()
        # Dim it slightly by drawing a semi-transparent white over it.
        pix2 = QPixmap(pix.size())
        pix2.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix2)
        painter.setOpacity(0.85)
        painter.drawPixmap(0, 0, pix)
        painter.end()
        drag.setPixmap(pix2)
        drag.setHotSpot(QPoint(pix.width() // 2, pix.height() // 2))

        drag.exec(Qt.DropAction.MoveAction)

        # Cleanup — if the drop happened over a valid target, _canvas_drop did
        # the reorder; otherwise just clear transient state.
        self._dragging_id = None
        self._remove_drop_gap()

    def _canvas_drag_enter(self, e: QDragEnterEvent) -> None:
        if e.mimeData().hasFormat(_MIME_PAGE_ID):
            e.acceptProposedAction()
        else:
            e.ignore()

    def _canvas_drag_move(self, e: QDragMoveEvent) -> None:
        """
        High-cadence handler — coalesced through a 40 ms single-shot timer so
        a burst of moves produces at most one layout update. Without this,
        dragging across a cell boundary can cause the DropGap to thrash
        between two slots several times per second.
        """
        if not e.mimeData().hasFormat(_MIME_PAGE_ID):
            e.ignore()
            return
        # Compute the *intended* insertion index using hysteresis so small
        # jitter near a cell boundary doesn't flip the slot back and forth.
        idx = self._insertion_index_for_point(e.position().toPoint())
        self._pending_drag_idx = idx
        if not self._drag_update_timer.isActive():
            self._drag_update_timer.start()
        e.acceptProposedAction()

    def _apply_pending_drag_update(self) -> None:
        """Timer callback — commit whatever insertion index is pending."""
        if self._pending_drag_idx is None:
            return
        idx = self._pending_drag_idx
        self._pending_drag_idx = None
        self._ensure_drop_gap_at(idx)

    def _canvas_drag_leave(self, _e: QDragLeaveEvent) -> None:
        # Stop any pending coalesced update; the canvas is no longer a target.
        self._drag_update_timer.stop()
        self._pending_drag_idx = None
        self._remove_drop_gap()

    def _canvas_drop(self, e: QDropEvent) -> None:
        if not e.mimeData().hasFormat(_MIME_PAGE_ID):
            e.ignore()
            return
        src_id = bytes(e.mimeData().data(_MIME_PAGE_ID)).decode("utf-8")
        from_idx = next((i for i, p in enumerate(self._pages) if p["id"] == src_id), -1)
        if from_idx < 0:
            e.ignore()
            return

        # `_drag_over_idx` is in remaining-list coords (source excluded). If
        # it's None, the drop landed in the dead zone (gap hidden) → no-op.
        # Otherwise recompute from drop point as a fallback before the timer
        # committed any index.
        if self._drag_over_idx is not None:
            insert_at = self._drag_over_idx
        else:
            fallback = self._insertion_index_for_point(e.position().toPoint())
            # Fallback also in remaining coords; if it lands on the source's
            # own slot it's still a no-op.
            if fallback == from_idx:
                self._drag_update_timer.stop()
                self._pending_drag_idx = None
                self._remove_drop_gap()
                e.acceptProposedAction()
                return
            insert_at = fallback

        self._drag_update_timer.stop()
        self._pending_drag_idx = None
        self._remove_drop_gap()

        # Remaining-list splice — no off-by-one adjustment needed because
        # insert_at already accounts for the source being absent from the
        # index space.
        moved = self._pages.pop(from_idx)
        insert_at = max(0, min(insert_at, len(self._pages)))
        self._pages.insert(insert_at, moved)

        self._rebuild_grid()
        self._refresh_selection_visuals()
        self._refresh_counter()
        e.acceptProposedAction()

    def _insertion_index_for_point(self, p_in_canvas: QPoint) -> int:
        """
        Compute the insertion slot for a drag cursor at `p_in_canvas`
        (canvas-local coordinates).

        The returned index is in the **remaining-list** coordinate space —
        i.e. as if the source card were already removed from `_pages`. This
        makes the splice on drop a simple `pop(from_idx); insert(idx, moved)`
        with no off-by-one adjustment, and collapses the two visual "gap
        adjacent to source" positions into a single semantic slot (the
        source's own position) which the caller can detect as a no-op.

        Two-step row-major match: narrow to the row whose y-range contains
        the cursor, then pick by cursor x among non-source cards in that row.
        """
        if not self._pages:
            return 0

        grid_pos = self._grid_container.mapFrom(self._canvas_inner, p_in_canvas)

        # Locate the source card's position in the full _pages list so we
        # know which card to skip in the geometry sweep.
        from_idx: int | None = None
        if self._dragging_id is not None:
            from_idx = next(
                (i for i, p in enumerate(self._pages) if p["id"] == self._dragging_id),
                None,
            )

        # Collect (remaining_index, geometry) for every non-source PageCard.
        card_geoms: list[tuple[int, QRect]] = []
        remaining_idx = 0
        for i in range(self._grid.count()):
            item = self._grid.itemAt(i)
            if item is None:
                continue
            w = item.widget()
            if not isinstance(w, PageCard):
                continue
            if self._dragging_id is not None and w.page_id == self._dragging_id:
                continue  # skip source
            card_geoms.append((remaining_idx, w.geometry()))
            remaining_idx += 1

        if not card_geoms:
            return 0
        total = len(card_geoms)  # length of remaining list

        # ── 1. Resolve y → row ───────────────────────────────────────────
        # If cursor is above the first card, insert at the very beginning.
        if grid_pos.y() < card_geoms[0][1].top():
            return 0

        # All cards whose y-range contains the cursor (i.e. cards in this row).
        y = grid_pos.y()
        row = [(i, g) for (i, g) in card_geoms if g.top() <= y <= g.bottom()]
        if not row:
            # Below every card's y — append at the end.
            return total

        # ── 2. Resolve x within the row ──────────────────────────────────
        x = grid_pos.x()

        # Cursor before the first card in the row → insert at that row's first card.
        if x < row[0][1].left():
            return row[0][0]
        # Cursor past the last card in the row → insert after that card.
        if x > row[-1][1].right():
            return row[-1][0] + 1

        DEAD_ZONE = 8

        # Find the row-card whose x-range contains the cursor. If the cursor is
        # in the gap between two cards in the row, the FIRST card whose right
        # edge is >= x is the "current card" (the gap belongs to its right side).
        for idx, geom in row:
            if x <= geom.right():
                mid_x = geom.center().x()
                if self._drag_over_idx is not None and self._drag_over_idx in (idx, idx + 1):
                    if self._drag_over_idx == idx:
                        if x > mid_x + DEAD_ZONE:
                            return idx + 1
                        return idx
                    else:  # _drag_over_idx == idx + 1
                        if x < mid_x - DEAD_ZONE:
                            return idx
                        return idx + 1
                # Fresh decision: simple midpoint split.
                if x < mid_x:
                    return idx
                return idx + 1

        # Shouldn't reach here given the x-range bounds checks above.
        return row[-1][0] + 1

    def _ensure_drop_gap_at(self, idx: int) -> None:
        """
        Position a DropGap at REMAINING-list index `idx`.

        If `idx` equals the source's `from_idx` (dead zone — the gap is at
        the source's own slot, which would be a drop no-op), hide the gap
        entirely and clear `_drag_over_idx`. This makes it visually obvious
        to the user when a drop would not move the card: the gap disappears.

        Otherwise the remaining-index is translated to a layout-index that
        accounts for the still-present source card, and the DropGap is
        inserted at that layout slot — reusing the single widget instance
        to avoid widget-tree churn on every dragMoveEvent.
        """
        # Find the source card's position in _pages.
        from_idx: int | None = None
        if self._dragging_id is not None:
            from_idx = next(
                (i for i, p in enumerate(self._pages) if p["id"] == self._dragging_id),
                None,
            )

        # Dead-zone: dropping at the source's own slot is a no-op. Hide the
        # gap so the user sees that their current cursor position would not
        # move the card.
        if from_idx is not None and idx == from_idx:
            self._remove_drop_gap()
            return

        if self._drag_over_idx == idx and self._drop_gap is not None:
            return

        if self._drop_gap is None:
            self._drop_gap = DropGap(self._grid_container)
            self._drop_gap.show()
        else:
            # Detach from its current layout slot so we can re-insert at `idx`.
            for i in range(self._grid.count()):
                item = self._grid.itemAt(i)
                if item is not None and item.widget() is self._drop_gap:
                    self._grid.takeAt(i)
                    break

        self._drag_over_idx = idx
        # Map remaining-idx → layout-idx: indices at-or-before source map 1:1;
        # indices after source get bumped by 1 to skip over the source card.
        layout_idx = idx if (from_idx is None or idx <= from_idx) else idx + 1
        self._grid.insertItem(layout_idx, QWidgetItem(self._drop_gap))
        self._grid.invalidate()
        self._grid_container.updateGeometry()

    def _remove_drop_gap(self, repaint: bool = True) -> None:
        if self._drop_gap is None:
            self._drag_over_idx = None
            return
        # Find + remove the DropGap item from the layout.
        for i in range(self._grid.count()):
            item = self._grid.itemAt(i)
            if item is not None and item.widget() is self._drop_gap:
                self._grid.takeAt(i)
                break
        self._drop_gap.deleteLater()
        self._drop_gap = None
        self._drag_over_idx = None
        if repaint:
            self._grid.invalidate()
            self._grid_container.updateGeometry()

    # ────────────────────────────────────────────────────────────────────────
    # Grid rebuild + visual sync
    # ────────────────────────────────────────────────────────────────────────
    def _rebuild_grid(self) -> None:
        """Clear the flow-grid layout and re-add a PageCard for every _pages entry."""
        # Detach every layout item (keep any that aren't PageCards — we don't add any).
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is not None and item.widget() is not None:
                w = item.widget()
                # Hide before reparenting — see _rebuild_sources_list note.
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._card_widgets.clear()

        for i, p in enumerate(self._pages):
            src_label = os.path.splitext(os.path.basename(p["src"]))[0]
            tone_hex = _TONE_HEX_MAP.get(p["tone"], tokens.TONE_WARM)
            card = PageCard(
                p["id"],
                src_label=src_label,
                page_number=p["page"] + 1,
                tone_color=tone_hex,
                parent=self._grid_container,
            )
            card.set_index(i + 1)
            card.set_rotation_immediate(p["rot"])
            card.clicked.connect(self._on_card_clicked)
            card.rotate_clicked.connect(self._on_single_rotate)
            card.duplicate_clicked.connect(self._on_single_duplicate)
            card.remove_clicked.connect(self._on_single_remove)
            card.drag_started.connect(self._on_card_drag_started)
            # Re-apply any already-cached thumbnail so rebuilds (reorder /
            # duplicate / remove) don't flash back to placeholder lines.
            cached = self._thumb_cache.get((p["src"], p["page"]))
            if cached is not None:
                card.set_thumbnail(cached)
            # Wire hover-preview plumbing on the card's content widget — the
            # content owns the mouse-tracking events we care about.
            card._content.installEventFilter(self)
            card._content.setMouseTracking(True)
            self._grid.addWidget(card)
            self._card_widgets[p["id"]] = card

        self._grid.invalidate()
        self._grid_container.updateGeometry()

    def _refresh_selection_visuals(self) -> None:
        for pid, card in self._card_widgets.items():
            card.set_selected(pid in self._selected_ids)

    def _refresh_counter(self) -> None:
        """Update the mono counter on the toolbar's right edge."""
        n_sel = len(self._selected_ids)
        n_total = len(self._pages)
        if n_sel > 0:
            txt = f"{n_sel} of {n_total} selected · {n_total} pages"
        else:
            txt = f"{n_total} pages"
        self._counter_label.setText(txt)

    def _refresh_toolbar(self) -> None:
        """Dim selection-dependent buttons when nothing is selected."""
        empty = not self._selected_ids
        for btn in (self._rotate_btn, self._dup_btn, self._remove_btn):
            # Qt allows only one effect per widget; replace the effect each time.
            eff = QGraphicsOpacityEffect(btn)
            eff.setOpacity(0.4 if empty else 1.0)
            btn.setGraphicsEffect(eff)
            btn.setEnabled(not empty)

    def _refresh_action_bar(self) -> None:
        n = len(self._pages)
        self._save_btn.setText(f"Save {n} page{'' if n == 1 else 's'}")
        busy = self._current_save_job is not None
        self._save_btn.setEnabled(n > 0 and not busy)
        self._cancel_btn.setEnabled(not busy)

    def _refresh_stats(self) -> None:
        n = len(self._pages)
        ns = sum(1 for m in self._sources.values() if m["pages"] > 0)
        self._stat_total.set_value(str(n))
        self._stat_sources.set_value(str(ns))
        self._stat_size.set_value(f"{n * 0.11:.1f} MB")

    def _refresh_all(self) -> None:
        """Full sync: rebuild grid + sources list + counters + stats + buttons."""
        self._rebuild_grid()
        self._rebuild_sources_list()
        self._refresh_selection_visuals()
        self._refresh_counter()
        self._refresh_toolbar()
        self._refresh_action_bar()
        self._refresh_stats()

    # ────────────────────────────────────────────────────────────────────────
    # Save pipeline
    # ────────────────────────────────────────────────────────────────────────
    def _on_browse_clicked(self) -> None:
        current = self._folder_input.text() or self._output_dir
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", current)
        if not folder:
            return
        self._output_dir = folder
        self._folder_input.set_text(folder)

    def _on_cancel_clicked(self) -> None:
        # Cancel — clear selection. Doesn't abort an in-flight save.
        self._selected_ids.clear()
        self._refresh_selection_visuals()
        self._refresh_counter()
        self._refresh_toolbar()

    def _on_save_clicked(self) -> None:
        if not self._pages:
            return
        self._filename = self._filename_input.text() or self._filename
        default_path = os.path.join(self._folder_input.text(), self._filename)
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save combined PDF", default_path, "PDF files (*.pdf)"
        )
        if not dest:
            return

        # Build the backend payload — strip internal-only fields (`id`, `tone`).
        payload = [
            {"src": p["src"], "page": p["page"], "rot": p["rot"]}
            for p in self._pages
        ]

        job = _SaveJob(payload, dest, self._save_signals)
        self._current_save_job = job
        self._save_btn.setText("Saving…")
        self._save_btn.setEnabled(False)
        self._cancel_btn.setEnabled(False)
        self._pool.start(job)

    def _on_save_succeeded(self, dest: str) -> None:
        self._current_save_job = None
        show_toast(self._canvas_scroll, f"Saved {os.path.basename(dest)}", kind="success")
        self._refresh_action_bar()

    def _on_save_failed(self, message: str) -> None:
        self._current_save_job = None
        show_toast(self._canvas_scroll, f"Save failed: {message}", kind="error")
        self._refresh_action_bar()

    # ────────────────────────────────────────────────────────────────────────
    # Lifecycle
    # ────────────────────────────────────────────────────────────────────────
    def closeEvent(self, event) -> None:  # noqa: N802 (Qt camelCase)
        """Cancel in-flight background work before the view tears down."""
        self._cancel_all_render_jobs()
        self._cancel_hover_preview()
        if self._hover_preview is not None:
            self._hover_preview.deleteLater()
            self._hover_preview = None
        super().closeEvent(event)
