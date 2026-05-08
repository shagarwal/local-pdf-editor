"""
Convert to PDF view — drop files of several input kinds (images, Word, XPS,
EPUB, SVG, etc.) and convert them into a single combined PDF.

Port of `design_handoff_pdf_editor/src/view-convert.jsx` into PySide6. Mirrors
the structure of `ui/views/extract.py` — same header/canvas/rail split, same
worker + signal-hub pattern for the background conversion job, toast-based
feedback.

Layout (vertical):
    ┌────────── Header (eyebrow / title / subtitle) ──────────┐
    ├───────────────────────────┬──────────────────────────────┤
    │  Drop zone (larger)       │  RAIL (fixed 320 px):        │
    │  Queue header + meta      │    - Page size (3×2 chips)   │
    │  Card grid (flow, 180 min)│    - Orientation (2 chips)   │
    │   … + dashed Add-file cell│    - Margins (2×2 chips)     │
    │                           │    - Options toggles         │
    │                           │    - Save as (filename/dir)  │
    │                           │    - Cancel / Convert bar    │
    └───────────────────────────┴──────────────────────────────┘

The view accepts files via native Qt drag-and-drop or the Browse / Add-file
buttons, filters them against `backend.pdf_ops.ALL_CONVERT_EXTS`, and lists
them as `ConvertCard` widgets in a flow grid. Clicking Convert dispatches a
`_ConvertJob` onto the shared QThreadPool; progress feedback is via
`show_toast`.

TODO: The page-size / orientation / margin / options controls currently don't
feed into `backend.pdf_ops.convert_to_pdf` — the backend signature only
accepts (paths, output_path). Plumbing those settings through would require a
backend change and is deliberately out of scope for this pass.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEvent,
    QObject,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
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

from PIL import Image

from backend.pdf_ops import (
    ALL_CONVERT_EXTS,
    FITZ_EXTS,
    IMAGE_EXTS,
    WORD_EXTS,
    convert_to_pdf,
)

from .. import tokens
from ..icons import icon as mk_icon, icon_pixmap
from ..primitives import (
    Button,
    Chip,
    IconButton,
    Input,
    Label,
    Toggle,
    apply_shadow,
    mono_font,
    serif_font,
    ui_font,
)
from ..toast import show_toast


# ═════════════════════════════════════════════════════════════════════════════
# FlowGridLayout — mimics CSS `grid-template-columns: repeat(auto-fill, minmax(min_w, 1fr))`
# with a 1:1 aspect ratio on each cell (matching the JSX ConvertCard + the
# dashed "Add file" placeholder). Each row's height is pinned to the cell
# width so every card is square-ish.
# ═════════════════════════════════════════════════════════════════════════════

class _ConvertFlowGrid(QLayout):
    """Auto-fill flow grid with a fixed aspect-ratio (width / height)."""

    def __init__(
        self,
        min_col_w: int = tokens.CONVERT_CARD_MIN,
        gap: int = 14,
        aspect: float = 1.0,  # square cells — the card's outer box (image + footer)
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

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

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
        if not self._items:
            return 0
        W = rect.width()
        if W <= 0:
            return 0

        cols = max(1, (W + self._gap) // (self._min_col_w + self._gap))
        cell_w = (W - self._gap * (cols - 1)) // cols
        # Row height: each cell is sized to `aspect`. Convert cards are a bit
        # taller than wide because of the text footer, but we keep the outer
        # box square by baking the footer into the aspect ratio.
        cell_h = int(cell_w / max(self._aspect, 0.01))

        x0, y0 = rect.x(), rect.y()
        for i, item in enumerate(self._items):
            col = i % cols
            row = i // cols
            x = x0 + col * (cell_w + self._gap)
            y = y0 + row * (cell_h + self._gap)
            if apply:
                item.setGeometry(QRect(x, y, cell_w, cell_h))

        rows = (len(self._items) + cols - 1) // cols
        return rows * cell_h + max(0, rows - 1) * self._gap


# ═════════════════════════════════════════════════════════════════════════════
# ConvertCard — single tile in the queue grid. Split in two horizontally:
#   * Upper image half — tone-coloured bg at 0.6 alpha + an inset rounded
#     "sheet" with the per-kind icon. Carries the index chip (top-left) and
#     the fade-in close button (top-right).
#   * Lower footer — filename (elided middle) + mono metadata line.
# ═════════════════════════════════════════════════════════════════════════════

# Tone per kind — mirrors ConvertCard's `toneColor` in the JSX. Index 2 slots
# (other/fitz/svg) cycles moss/plum so adjacent "other" files aren't identical.
_TONE_BY_KIND = {
    "image": tokens.TONE_WARM,
    "word":  tokens.TONE_COOL,
}
# Kept separate so we can cycle for "other".
_TONE_OTHER_CYCLE = (tokens.TONE_MOSS, tokens.TONE_PLUM)


def _tone_for(kind: str, index: int) -> str:
    if kind in _TONE_BY_KIND:
        return _TONE_BY_KIND[kind]
    return _TONE_OTHER_CYCLE[index % len(_TONE_OTHER_CYCLE)]


def _icon_for(kind: str) -> str:
    if kind == "image":
        return "image"
    if kind == "word":
        return "word"
    return "file"


class _ConvertCardImage(QWidget):
    """
    Upper half of a ConvertCard — the tone-tinted preview area with the inset
    sheet + centred icon. Paints its own background; QGraphicsEffect is NOT
    attached here (the parent card owns the shadow).
    """

    def __init__(
        self,
        kind: str,
        grid_index: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._kind = kind
        self._grid_index = grid_index
        self._tone = _tone_for(kind, grid_index)
        self._icon_name = _icon_for(kind)
        # Let the parent know when the mouse enters/leaves us so the close
        # button can fade; handled via eventFilter on the parent card instead.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1) Tone-coloured bg at 0.6 alpha, clipped to the card's top corners
        #    (10 px top, 0 px bottom — the footer sits flush below).
        tone_col = QColor(self._tone)
        tone_col.setAlphaF(0.6)
        path = QPainterPath()
        radius = 10
        # Build a path with top-left/top-right rounded, bottom-left/bottom-right flat.
        path.moveTo(0, radius)
        path.quadTo(0, 0, radius, 0)
        path.lineTo(w - radius, 0)
        path.quadTo(w, 0, w, radius)
        path.lineTo(w, h)
        path.lineTo(0, h)
        path.closeSubpath()
        p.fillPath(path, tone_col)

        # 2) Inset sheet — 14 px on every side, 6 px radius, 85% white. Drawn
        #    with a hairline 1-px ink border for definition.
        inset = 14
        sheet_x = inset
        sheet_y = inset
        sheet_w = max(0, w - 2 * inset)
        sheet_h = max(0, h - 2 * inset)
        if sheet_w > 0 and sheet_h > 0:
            sheet_col = QColor(tokens.oklch_hex(0.98, 0.004, 80))
            sheet_col.setAlphaF(0.85)
            sheet_path = QPainterPath()
            sheet_path.addRoundedRect(sheet_x, sheet_y, sheet_w, sheet_h, 6, 6)
            p.fillPath(sheet_path, sheet_col)

            # Hairline border on the sheet (ink at very low alpha).
            border = QColor(tokens.INK)
            border.setAlphaF(0.08)
            pen = QPen(border)
            pen.setWidth(1)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(sheet_x, sheet_y, sheet_w, sheet_h, 6, 6)
            p.setPen(Qt.PenStyle.NoPen)

            # 3) Centred type icon (28 px, INK_3).
            icon_px = 28
            pix = icon_pixmap(self._icon_name, tokens.INK_3, size=icon_px)
            ix = sheet_x + (sheet_w - icon_px) // 2
            iy = sheet_y + (sheet_h - icon_px) // 2
            p.drawPixmap(ix, iy, pix)

        p.end()


class ConvertCard(QFrame):
    """
    A single queue tile. Parent handles click-to-remove via `remove_clicked`
    signal. Hover fades in the remove button; otherwise purely visual.
    """

    remove_clicked = Signal(str)  # emits the item id

    def __init__(
        self,
        item: dict,
        grid_index: int,  # 0-based position in the queue, used for index chip + tone cycling
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._item = item
        self._grid_index = grid_index

        # 10 px radius paper card with a hairline rule border + sm shadow.
        self.setObjectName("ConvertCard")
        self.setStyleSheet(
            f"""
            QFrame#ConvertCard {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 10px;
            }}
            """
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Follow the grid's assigned rect — don't grow past it based on children's
        # preferred sizes (the image area's expanding policy would otherwise make
        # the card taller than its grid cell).
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        apply_shadow(self, tokens.SHADOW_SM)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Upper tone area + overlays ───────────────────────────────────────
        # We use a container QWidget so we can overlay the index chip and the
        # close button with absolute positioning (manual `move()` calls).
        self._image_area = QWidget(self)
        self._image_area.setMinimumHeight(80)
        self._image_area.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # The painted tone/sheet/icon lives inside the area as a painter child.
        self._paint_child = _ConvertCardImage(
            item["kind"], grid_index, self._image_area
        )

        # Index chip (top-left, 10 px inset). Dark ink pill with paper text.
        idx_text = str(grid_index + 1).zfill(2)
        self._index_chip = QLabel(idx_text, self._image_area)
        self._index_chip.setFont(mono_font(10, QFont.Weight.Medium))
        self._index_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._index_chip.setStyleSheet(
            f"""
            QLabel {{
                background: {tokens.INK};
                color: {tokens.PAPER};
                border-radius: 3px;
                padding: 2px 6px;
            }}
            """
        )
        self._index_chip.adjustSize()

        # Close (x) button — top-right, 22×22, fades in on hover.
        self._close_btn = QPushButton(self._image_area)
        self._close_btn.setFixedSize(22, 22)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setIcon(mk_icon("x", tokens.INK_2, size=12))
        self._close_btn.setIconSize(QSize(12, 12))
        self._close_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 4px;
            }}
            QPushButton:hover {{ background: {tokens.PAPER_2}; }}
            """
        )
        self._close_btn.clicked.connect(self._on_remove)
        self._close_btn.setWindowOpacity(0.0)  # not honoured on QPushButton
        # Hide it until the card is hovered.
        self._close_btn.hide()

        root.addWidget(self._image_area, 1)

        # ── Footer: filename + metadata ──────────────────────────────────────
        footer = QFrame(self)
        footer.setObjectName("ConvertCardFooter")
        footer.setStyleSheet(
            f"""
            QFrame#ConvertCardFooter {{
                background: {tokens.PAPER};
                border-top: 1px solid {tokens.RULE};
            }}
            """
        )
        footer_col = QVBoxLayout(footer)
        footer_col.setContentsMargins(12, 10, 12, 12)
        footer_col.setSpacing(2)

        # Filename — elided middle to handle long names gracefully.
        self._name_label = QLabel(item["name"], footer)
        self._name_label.setFont(ui_font(13, QFont.Weight.Medium))
        self._name_label.setStyleSheet(f"color: {tokens.INK};")
        footer_col.addWidget(self._name_label)

        # Meta line — mono 11 px, INK_4.
        self._meta_label = QLabel(self._format_meta(), footer)
        self._meta_label.setFont(mono_font(11))
        self._meta_label.setStyleSheet(f"color: {tokens.INK_4};")
        footer_col.addWidget(self._meta_label)

        root.addWidget(footer, 0)

    # ── Formatting helpers ───────────────────────────────────────────────────
    def _format_meta(self) -> str:
        """Meta footer text: `"<size> · <dim>"`."""
        size_txt = _format_size(self._item.get("size_bytes", 0))
        dim_txt = self._item.get("dim", "—") or "—"
        return f"{size_txt}  ·  {dim_txt}"

    # ── Layout / geometry ────────────────────────────────────────────────────
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Paint child fills the image area.
        self._paint_child.setGeometry(0, 0, self._image_area.width(),
                                      self._image_area.height())
        # Re-elide the filename to fit current footer width (minus padding).
        avail = max(0, self.width() - 24)  # 12 px padding per side
        fm = QFontMetrics(self._name_label.font())
        elided = fm.elidedText(
            self._item["name"], Qt.TextElideMode.ElideMiddle, avail
        )
        self._name_label.setText(elided)
        # Overlay positions — 10 px inset from the image area edges.
        self._index_chip.adjustSize()
        self._index_chip.move(10, 10)
        self._close_btn.move(self._image_area.width() - 22 - 10, 10)

    # ── Hover → fade close button ────────────────────────────────────────────
    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._close_btn.show()
        self._close_btn.raise_()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._close_btn.hide()
        super().leaveEvent(event)

    def _on_remove(self) -> None:
        self.remove_clicked.emit(self._item["id"])


# ═════════════════════════════════════════════════════════════════════════════
# AddFileCell — dashed-border "Add file" placeholder cell. Sized the same as a
# ConvertCard so the grid doesn't jump when empty. Always the final grid child.
# ═════════════════════════════════════════════════════════════════════════════

class _AddFileCell(QPushButton):
    """Dashed placeholder tile that opens the file picker when clicked."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # No native chrome — we paint the dashed border ourselves.
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        # Let the grid dictate our size so we match the cards beside us.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        # Track hover for the accent-ring look.
        self._hover = False

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Dashed border + optional accent tint on hover.
        border_col = QColor(tokens.ACCENT if self._hover else tokens.RULE_2)
        pen = QPen(border_col)
        pen.setWidth(2)  # slightly heavier than 1.5 so dashes read crisply
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([4, 3])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)

        if self._hover:
            # Accent drop-tint bg.
            tint = QColor(tokens.ACCENT)
            tint.setAlphaF(0.04)
            bg_path = QPainterPath()
            bg_path.addRoundedRect(1, 1, w - 2, h - 2, 12, 12)
            p.fillPath(bg_path, tint)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(1, 1, w - 2, h - 2, 12, 12)

        # Centre stack: plus icon + "Add file" label.
        icon_px = 18
        pix = icon_pixmap("plus",
                          tokens.ACCENT if self._hover else tokens.INK_3,
                          size=icon_px)
        label_font = ui_font(12)
        fm = QFontMetrics(label_font)
        label_h = fm.height()
        gap = 6
        total_h = icon_px + gap + label_h
        start_y = (h - total_h) // 2

        ix = (w - icon_px) // 2
        p.drawPixmap(ix, start_y, pix)

        p.setFont(label_font)
        p.setPen(QColor(tokens.ACCENT if self._hover else tokens.INK_3))
        text_rect = QRect(0, start_y + icon_px + gap, w, label_h)
        p.drawText(text_rect,
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   "Add file")
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# Drop zone — the large dashed area at the top of the canvas. Accepts native
# drag-and-drop URLs; emits `files_dropped` with a list of absolute paths.
# ═════════════════════════════════════════════════════════════════════════════

class _DropZone(QFrame):
    """Top-of-canvas drop target + "browse"-affordance banner."""

    files_dropped = Signal(list)  # list[str]
    browse_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self._drag_over = False
        self.setAcceptDrops(True)
        self._apply_style()

        row = QHBoxLayout(self)
        # 1.5 px dashed border + 12 px radius drawn via stylesheet; 40/32 pad.
        row.setContentsMargins(32, 40, 32, 40)
        row.setSpacing(20)

        # Left: 56 px paper-2 icon block.
        icon_block = QFrame(self)
        icon_block.setFixedSize(56, 56)
        icon_block.setStyleSheet(
            f"""
            QFrame {{
                background: {tokens.PAPER_2};
                border: 1px solid {tokens.RULE};
                border-radius: 12px;
            }}
            """
        )
        icon_block_lay = QVBoxLayout(icon_block)
        icon_block_lay.setContentsMargins(0, 0, 0, 0)
        icon_lbl = QLabel(icon_block)
        icon_lbl.setPixmap(icon_pixmap("upload", tokens.INK_3, size=24))
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_block_lay.addWidget(icon_lbl)
        row.addWidget(icon_block, 0, Qt.AlignmentFlag.AlignVCenter)

        # Middle stack: title + subtitle.
        middle = QWidget(self)
        mcol = QVBoxLayout(middle)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.setSpacing(3)

        title = QLabel(middle)
        # Use rich text so the word "browse" can be linked & underlined in accent.
        title.setText(
            f'<span style="color:{tokens.INK};">Drop files here, or </span>'
            f'<a href="#browse" style="color:{tokens.ACCENT}; '
            f'text-decoration:underline;">browse</a>'
        )
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setFont(ui_font(15, QFont.Weight.Medium))
        title.setOpenExternalLinks(False)
        title.linkActivated.connect(lambda _: self.browse_clicked.emit())
        title.setCursor(Qt.CursorShape.PointingHandCursor)
        mcol.addWidget(title)

        subtitle = QLabel(
            "Images (PNG, JPG, TIFF…)  ·  Word (DOC, DOCX)  ·  XPS  ·  EPUB  ·  SVG",
            middle,
        )
        subtitle.setFont(ui_font(12))
        subtitle.setStyleSheet(f"color: {tokens.INK_4};")
        # Deliberately NOT wrapping — the string is short and should stay on one line.
        mcol.addWidget(subtitle)

        row.addWidget(middle, 1, Qt.AlignmentFlag.AlignVCenter)

        # Right: "Add files" secondary button.
        self._add_btn = Button("Add files", variant="secondary",
                               icon_name="plus", size="md")
        self._add_btn.clicked.connect(self.browse_clicked.emit)
        row.addWidget(self._add_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    def _apply_style(self) -> None:
        """Re-apply QSS based on current drag-over state."""
        border_col = tokens.ACCENT if self._drag_over else tokens.RULE_2
        bg = tokens.ACCENT_A_DROP if self._drag_over else tokens.PAPER
        self.setStyleSheet(
            f"""
            QFrame#DropZone {{
                background: {bg};
                border: 1.5px dashed {border_col};
                border-radius: 12px;
            }}
            """
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    # ── Drag-and-drop plumbing ───────────────────────────────────────────────
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._drag_over = True
            self._apply_style()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802
        self._drag_over = False
        self._apply_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths: list[str] = []
        for url in event.mimeData().urls():
            p = url.toLocalFile()
            if p:
                paths.append(p)
        self._drag_over = False
        self._apply_style()
        event.acceptProposedAction()
        if paths:
            self.files_dropped.emit(paths)


# ═════════════════════════════════════════════════════════════════════════════
# _FolderInput — reused pattern from Extract view (kept private to this file
# because we're told not to touch the shared primitives module).
# ═════════════════════════════════════════════════════════════════════════════

class _FolderInput(QFrame):
    """Read-only folder line + Browse suffix button."""

    browse_clicked = Signal()

    def __init__(
        self,
        value: str = "",
        prefix_icon: str = "folder",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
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
# Orientation chip — Chip subclass that paints a tiny portrait/landscape
# rectangle glyph before the text inside the button. Drawn in paintEvent so we
# don't have to re-implement the Chip's hover/checked styling.
# ═════════════════════════════════════════════════════════════════════════════

class _OrientationChip(Chip):
    """Chip with a leading 12×16 (portrait) / 16×12 (landscape) rect glyph."""

    def __init__(
        self,
        label: str,
        landscape: bool,
        parent: QWidget | None = None,
    ) -> None:
        # We render the glyph ourselves in paintEvent(); leave extra left
        # padding on the Chip so the glyph has room without overlapping text.
        super().__init__(label, role="picker", checkable=True, parent=parent)
        self._landscape = landscape
        # Wider left padding (26) to accommodate the 16/12 px glyph + 8 px gap.
        # We rebuild the stylesheet rather than tweak the existing one.
        self.setStyleSheet(
            f"""
            QPushButton {{
                background: {tokens.PAPER};
                color: {tokens.INK_2};
                border: 1px solid {tokens.RULE};
                border-radius: {tokens.RADIUS_SM}px;
                padding: 6px 10px 6px 32px;
                text-align: left;
            }}
            QPushButton:hover {{
                background: {tokens.PAPER_2};
                border-color: {tokens.RULE_2};
            }}
            QPushButton:checked {{
                background: {tokens.PAPER_2};
                color: {tokens.INK};
                border-color: {tokens.INK_2};
            }}
            """
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        # Paint the tiny rect glyph on top of the button's chrome.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(tokens.INK_2 if self.isChecked() else tokens.INK_3))
        pen.setWidthF(1.2)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        gw, gh = (16, 12) if self._landscape else (12, 16)
        gx = 10  # left-align the glyph inside our left padding
        gy = (self.height() - gh) // 2
        p.drawRect(gx, gy, gw, gh)
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# Worker plumbing — background convert job (one PDF output, many inputs).
# ═════════════════════════════════════════════════════════════════════════════

class _ConvertSignals(QObject):
    """UI-thread signal hub. Emitted from `_ConvertJob.run`."""
    progress = Signal(int, int, str)  # (current_idx, total, current_filename)
    succeeded = Signal(str)           # dest path
    failed = Signal(str)              # error message


class _ConvertJob(QRunnable):
    """Runs `convert_to_pdf(paths, dest)` off the UI thread with progress callbacks."""

    def __init__(
        self,
        paths: list[str],
        dest: str,
        signals: _ConvertSignals,
    ) -> None:
        super().__init__()
        self._paths = paths
        self._dest = dest
        self._signals = signals

    def run(self) -> None:
        def _on_progress(i: int, total: int, name: str) -> None:
            # Emitted from the worker thread; AutoConnection queues delivery
            # onto the UI thread because the signals hub is UI-thread-owned.
            self._signals.progress.emit(i, total, name)
        try:
            convert_to_pdf(self._paths, self._dest, on_progress=_on_progress)
        except Exception as exc:
            self._signals.failed.emit(str(exc))
            return
        self._signals.succeeded.emit(self._dest)


# ═════════════════════════════════════════════════════════════════════════════
# Small helpers
# ═════════════════════════════════════════════════════════════════════════════

def _format_size(n_bytes: int) -> str:
    """Human-readable file size. <1 MB → KB, otherwise MB with 1 decimal."""
    if n_bytes <= 0:
        return "0 KB"
    mb = n_bytes / (1024 * 1024)
    if mb >= 1.0:
        return f"{mb:.1f} MB"
    kb = n_bytes / 1024
    return f"{kb:.0f} KB"


def _classify_ext(ext: str) -> str:
    """Map a lower-case extension (e.g. ".png") to a kind bucket."""
    if ext in IMAGE_EXTS:
        return "image"
    if ext in WORD_EXTS:
        return "word"
    return "other"


def _read_dim(path: str, kind: str, ext: str) -> str:
    """
    Compute the metadata "dim" string shown in a card's footer.

    For images we try to read width/height via PIL; if that fails we fall back
    to a dash. For Word files we show "WORD DOC", otherwise the uppercase ext
    stripped of its leading dot.
    """
    if kind == "image":
        try:
            with Image.open(path) as im:
                w, h = im.size
            return f"{w} × {h}"  # U+00D7 MULTIPLICATION SIGN
        except Exception:
            return "—"  # em dash
    if kind == "word":
        return "WORD DOC"
    # Fall back to upper-case extension (e.g. ".svg" → "SVG").
    return ext.lstrip(".").upper() or "—"


# ═════════════════════════════════════════════════════════════════════════════
# ConvertView
# ═════════════════════════════════════════════════════════════════════════════

class ConvertView(QWidget):
    """
    The Convert-to-PDF tool view.

    Owns a mutable queue of `_items` dicts, a flow-grid of `ConvertCard`
    widgets reflecting that queue, and a right rail of chip/toggle controls.
    Convert action kicks off a `_ConvertJob` on the shared QThreadPool and
    reports progress via `show_toast`.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # ── Live state ───────────────────────────────────────────────────────
        self._items: list[dict] = []
        self._page_size: str = "A4"
        self._orientation: str = "portrait"
        self._margin: str = "normal"
        self._opt_fit_to_page: bool = True
        self._opt_ocr: bool = False
        self._opt_compress: bool = True
        self._filename = "Converted.pdf"
        self._output_dir = str(Path.home() / "Documents")

        # Async worker plumbing — same pattern as ExtractView.
        self._pool = QThreadPool.globalInstance()
        self._convert_signals = _ConvertSignals(self)
        self._convert_signals.progress.connect(self._on_convert_progress)
        self._convert_signals.succeeded.connect(self._on_convert_succeeded)
        self._convert_signals.failed.connect(self._on_convert_failed)
        self._current_job: _ConvertJob | None = None
        # Last reported progress tuple (i, total, name); None when idle.
        self._progress: tuple[int, int, str] | None = None

        # ── Canvas background ───────────────────────────────────────────────
        self.setStyleSheet(f"ConvertView {{ background: {tokens.PAPER_2}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # ── Root layout: header + body row (canvas | rail) ───────────────────
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QWidget(self)
        body_row = QHBoxLayout(body)
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        self._canvas_widget = self._build_canvas()
        body_row.addWidget(self._canvas_widget, 1)
        body_row.addWidget(self._build_rail(), 0)
        root.addWidget(body, 1)

        # Push initial state into the UI.
        self._sync_queue_ui()
        self._update_action_bar()

    # ────────────────────────────────────────────────────────────────────────
    # Header
    # ────────────────────────────────────────────────────────────────────────
    def _build_header(self) -> QWidget:
        """Eyebrow / title / subtitle with a 1 px bottom rule."""
        bar = QWidget(self)
        bar.setObjectName("ConvertHeader")
        bar.setStyleSheet(
            f"""
            QWidget#ConvertHeader {{
                background: {tokens.PAPER_2};
                border-bottom: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(bar)
        row.setContentsMargins(40, 24, 40, 22)
        row.setSpacing(20)

        left = QWidget(bar)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        eyebrow = Label("Tool")
        eyebrow.setContentsMargins(0, 0, 0, 6)
        col.addWidget(eyebrow)

        title = QLabel("Convert to PDF", left)
        f = ui_font(tokens.FS_TITLE, QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing,
                           100 + tokens.LS_TITLE_EM * 100)
        title.setFont(f)
        title.setStyleSheet(f"color: {tokens.INK};")
        col.addWidget(title)

        subtitle = QLabel(
            "Turn images, Word documents, and other files into a single PDF.",
            left,
        )
        subtitle.setFont(ui_font(13))
        subtitle.setStyleSheet(f"color: {tokens.INK_3};")
        # Deliberately NOT calling setWordWrap(True) — same bug-avoidance as
        # ExtractView: a wrapped QLabel's sizeHint collapses to the longest
        # single word, which makes the layout give it too little width and it
        # wraps prematurely. The string always fits in one line at this width.
        subtitle.setContentsMargins(0, 4, 0, 0)
        col.addWidget(subtitle)

        row.addWidget(left)
        row.addStretch(1)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Canvas: drop zone + queue header + card grid (scrollable)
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
        # Canvas padding per spec: 40 top, 40 sides, 28 bottom. The JSX uses
        # "24px 40px 28px" — the 22-24 top breathing room below the header rule
        # matches Extract's 22 top; we split the difference at 22 to mirror it.
        col.setContentsMargins(40, 22, 40, 28)
        col.setSpacing(0)

        # 1) Drop zone at the top.
        self._drop_zone = _DropZone(inner)
        self._drop_zone.files_dropped.connect(self._on_files_dropped)
        self._drop_zone.browse_clicked.connect(self._on_browse_files_clicked)
        col.addWidget(self._drop_zone)

        # 2) Queue header (title + meta) — 28 px above, 14 px below.
        col.addSpacing(28)
        col.addWidget(self._build_queue_header())

        # 3) Card grid (flow layout).
        col.addWidget(self._build_card_grid(), 1)

        col.addStretch(0)
        scroll.setWidget(inner)
        return scroll

    def _build_queue_header(self) -> QWidget:
        bar = QWidget(self)
        col = QVBoxLayout(bar)
        col.setContentsMargins(0, 0, 0, 14)
        col.setSpacing(2)

        # Row 1: italic serif title + right-aligned mono meta.
        top = QWidget(bar)
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        title = QLabel("Queue", top)
        title.setFont(serif_font(22, italic=True))
        title.setStyleSheet(f"color: {tokens.INK};")
        top_row.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)

        top_row.addStretch(1)

        self._queue_meta = QLabel("0 files in queue", top)
        self._queue_meta.setFont(mono_font(12))
        self._queue_meta.setStyleSheet(f"color: {tokens.INK_3};")
        top_row.addWidget(self._queue_meta, 0, Qt.AlignmentFlag.AlignVCenter)

        col.addWidget(top)

        # Row 2: plain-language description of what Convert actually does.
        # This disambiguates "queue" — users are not converting file-by-file
        # into N separate PDFs; all files are combined into ONE PDF.
        desc = QLabel(
            "All files will be combined into a single PDF in the order shown.",
            bar,
        )
        desc.setFont(ui_font(12))
        desc.setStyleSheet(f"color: {tokens.INK_3};")
        col.addWidget(desc)

        return bar

    def _build_card_grid(self) -> QWidget:
        """Flow grid that holds ConvertCards + a trailing AddFile cell."""
        container = QWidget(self)
        # Cell aspect: the image area is 1.1 (width / height) and the footer
        # adds ~60 px. For a 180-wide card that's ~164 + 60 = ~224 px tall,
        # giving an outer aspect of roughly 0.80. We use that uniformly so the
        # AddFile placeholder matches card dimensions.
        self._grid = _ConvertFlowGrid(
            min_col_w=tokens.CONVERT_CARD_MIN,
            gap=14,
            aspect=0.80,
            parent=container,
        )
        container.setLayout(self._grid)
        self._grid_container = container
        # Always-present AddFile placeholder; cards are inserted before it.
        self._add_cell = _AddFileCell(container)
        self._add_cell.clicked.connect(self._on_browse_files_clicked)
        self._grid.addWidget(self._add_cell)
        return container

    # ────────────────────────────────────────────────────────────────────────
    # Right rail — page size / orientation / margins / options / save-as /
    # action bar. Each section lives in its own QFrame with a bottom-rule.
    # ────────────────────────────────────────────────────────────────────────
    def _build_rail(self) -> QWidget:
        rail = QWidget(self)
        rail.setFixedWidth(tokens.RAIL_W_EXTRACT)
        rail.setObjectName("ConvertRail")
        rail.setStyleSheet(
            f"""
            QWidget#ConvertRail {{
                background: {tokens.PAPER};
                border-left: 1px solid {tokens.RULE};
            }}
            """
        )
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # Scroll so tall screens + short window heights still fit.
        scroll = QScrollArea(rail)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            f"QScrollArea {{ background: {tokens.PAPER}; border: none; }}"
        )

        inner = QWidget()
        inner.setStyleSheet(f"background: {tokens.PAPER};")
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        col.addWidget(self._build_pagesize_block())
        col.addWidget(self._build_orientation_block())
        col.addWidget(self._build_margins_block())
        col.addWidget(self._build_options_block())
        col.addWidget(self._build_saveas_block(), 1)  # stretches to fill
        col.addWidget(self._build_action_bar())
        scroll.setWidget(inner)

        # Wrap the scroll in the rail's layout.
        outer = QVBoxLayout(rail)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll)
        return rail

    # ── Page size block (6 chips, 3×2) ───────────────────────────────────────
    def _build_pagesize_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("PageSizeBlock")
        block.setStyleSheet(
            f"QFrame#PageSizeBlock {{ border-bottom: 1px solid {tokens.RULE}; "
            f"background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(10)
        col.addWidget(Label("Page size"))

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        self._pagesize_group = QButtonGroup(self)
        self._pagesize_group.setExclusive(True)
        sizes = ("Letter", "A4", "A3", "Legal", "A5", "Custom")
        for i, sz in enumerate(sizes):
            c = Chip(sz, role="picker", checkable=True)
            c.setChecked(sz == self._page_size)
            c.clicked.connect(lambda _=False, s=sz: self._set_page_size(s))
            self._pagesize_group.addButton(c)
            grid.addWidget(c, i // 3, i % 3)

        col.addLayout(grid)
        return block

    # ── Orientation block (2 chips with glyph) ───────────────────────────────
    def _build_orientation_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("OrientBlock")
        block.setStyleSheet(
            f"QFrame#OrientBlock {{ border-bottom: 1px solid {tokens.RULE}; "
            f"background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(10)
        col.addWidget(Label("Orientation"))

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._orient_group = QButtonGroup(self)
        self._orient_group.setExclusive(True)
        for key, label, land in (("portrait", "Portrait", False),
                                  ("landscape", "Landscape", True)):
            c = _OrientationChip(label, landscape=land)
            c.setChecked(key == self._orientation)
            c.clicked.connect(lambda _=False, k=key: self._set_orientation(k))
            self._orient_group.addButton(c)
            row.addWidget(c, 1)

        col.addLayout(row)
        return block

    # ── Margins block (4 chips, 2×2) ─────────────────────────────────────────
    def _build_margins_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("MarginsBlock")
        block.setStyleSheet(
            f"QFrame#MarginsBlock {{ border-bottom: 1px solid {tokens.RULE}; "
            f"background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(10)
        col.addWidget(Label("Margins"))

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        self._margin_group = QButtonGroup(self)
        self._margin_group.setExclusive(True)
        opts = ("None", "Narrow", "Normal", "Wide")
        for i, opt in enumerate(opts):
            c = Chip(opt, role="picker", checkable=True)
            c.setChecked(opt.lower() == self._margin)
            c.clicked.connect(lambda _=False, o=opt: self._set_margin(o.lower()))
            self._margin_group.addButton(c)
            grid.addWidget(c, i // 2, i % 2)

        col.addLayout(grid)
        return block

    # ── Options block (toggles) ──────────────────────────────────────────────
    def _build_options_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("OptionsBlock")
        block.setStyleSheet(
            f"QFrame#OptionsBlock {{ border-bottom: 1px solid {tokens.RULE}; "
            f"background: transparent; }}"
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(10)
        col.addWidget(Label("Options"))

        # Rows: each row is clickable and flips its Toggle.
        for text, attr in (
            ("Fit image to page", "_opt_fit_to_page"),
            ("OCR scanned images", "_opt_ocr"),
            ("Compress output",   "_opt_compress"),
        ):
            col.addWidget(self._make_option_row(text, attr))
        return block

    def _make_option_row(self, text: str, attr: str) -> QWidget:
        """Build one toggle row. Clicking anywhere in the row flips the toggle."""
        row_w = QWidget(self)
        row = QHBoxLayout(row_w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        toggle = Toggle(checked=getattr(self, attr))

        lbl = QLabel(text, row_w)
        lbl.setFont(ui_font(13))
        lbl.setStyleSheet(f"color: {tokens.INK_2};")

        row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(0)

        # Update state when the Toggle fires.
        toggle.toggled_value.connect(
            lambda on, a=attr: setattr(self, a, bool(on))
        )

        # Whole-row click → flip toggle. We install an event filter on the
        # row widget rather than the label so the click target covers the
        # entire horizontal strip.
        def _flip(_e: QEvent) -> bool:
            toggle.setChecked(not toggle.isChecked())
            return True

        row_w.mousePressEvent = lambda e: (_flip(e), None)[1]  # type: ignore[assignment]
        row_w.setCursor(Qt.CursorShape.PointingHandCursor)
        return row_w

    # ── Save-as block ────────────────────────────────────────────────────────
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
        self._folder_input = _FolderInput(value=self._output_dir,
                                          prefix_icon="folder")
        self._folder_input.browse_clicked.connect(self._on_browse_folder)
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
        self._cancel_btn.setSizePolicy(QSizePolicy.Policy.Expanding,
                                       QSizePolicy.Policy.Preferred)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        row.addWidget(self._cancel_btn, 1)

        self._convert_btn = Button("Convert 0 files", variant="accent",
                                    size="md", icon_name="convert")
        self._convert_btn.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Preferred)
        self._convert_btn.clicked.connect(self._on_convert_clicked)
        row.addWidget(self._convert_btn, 2)
        return bar

    # ════════════════════════════════════════════════════════════════════════
    # Queue mutations
    # ════════════════════════════════════════════════════════════════════════

    def _add_paths(self, paths: list[str]) -> None:
        """
        Add the given paths to the queue, filtering out unsupported types.
        Shows an error-kind toast when any files were rejected.
        """
        accepted: list[dict] = []
        rejected = 0
        for p in paths:
            ext = Path(p).suffix.lower()
            if ext not in ALL_CONVERT_EXTS:
                rejected += 1
                continue
            if not os.path.isfile(p):
                rejected += 1
                continue
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            kind = _classify_ext(ext)
            accepted.append({
                "id": uuid.uuid4().hex,
                "path": p,
                "name": os.path.basename(p),
                "ext": ext,
                "size_bytes": size,
                "dim": _read_dim(p, kind, ext),
                "kind": kind,
            })

        if accepted:
            self._items.extend(accepted)
            self._sync_queue_ui()
            self._update_action_bar()
        if rejected:
            show_toast(self._canvas_widget,
                       f"Skipped {rejected} unsupported file(s).",
                       kind="error")

    def _remove_item(self, item_id: str) -> None:
        self._items = [it for it in self._items if it["id"] != item_id]
        self._sync_queue_ui()
        self._update_action_bar()

    # ────────────────────────────────────────────────────────────────────────
    # Queue UI sync — rebuild ConvertCards to match `_items`. Kept simple
    # (full rebuild) because the queue is small (dozens of items max).
    # ────────────────────────────────────────────────────────────────────────

    def _sync_queue_ui(self) -> None:
        """Rebuild ConvertCards + re-append the AddFile cell at the end."""
        # Strip every widget except the AddFile cell (which we reuse).
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is self._add_cell:
                # Just detach — we'll re-add it last.
                continue
            if w is not None:
                # Hide first — setParent(None) on a still-visible widget
                # briefly promotes it to a top-level window before deleteLater
                # destroys it, which causes tiny blank windows to flash during
                # bulk rebuilds.
                w.hide()
                w.setParent(None)
                w.deleteLater()

        # Insert fresh cards.
        for i, it in enumerate(self._items):
            card = ConvertCard(it, grid_index=i, parent=self._grid_container)
            card.remove_clicked.connect(self._remove_item)
            self._grid.addWidget(card)

        # Final cell: the dashed Add-file placeholder (always present).
        self._grid.addWidget(self._add_cell)
        self._grid.invalidate()

        # Queue meta text.
        n = len(self._items)
        self._queue_meta.setText(f"{n} file{'' if n == 1 else 's'} in queue")

    def _update_action_bar(self) -> None:
        """Sync the accent button label/enabled state against `_items`."""
        n = len(self._items)
        busy = self._current_job is not None
        if busy:
            # During a run, prefer the live progress tuple if we have one —
            # otherwise show a generic "Converting…" until the first file's
            # progress callback fires.
            if self._progress is not None:
                i, total, name = self._progress
                if total == 0:
                    label = "Converting…"
                elif i >= total:
                    label = "Finishing…"
                else:
                    display = name if len(name) <= 24 else name[:22] + "…"
                    label = f"Converting {i + 1} of {total} — {display}"
            else:
                label = "Converting…"
            self._convert_btn.setText(label)
        else:
            self._convert_btn.setText(f"Convert {n} file{'' if n == 1 else 's'}")
        self._convert_btn.setEnabled(n > 0 and not busy)
        self._cancel_btn.setEnabled(not busy)

    # ════════════════════════════════════════════════════════════════════════
    # Interaction handlers
    # ════════════════════════════════════════════════════════════════════════

    def _on_files_dropped(self, paths: list[str]) -> None:
        """Drop zone → add dropped paths."""
        self._add_paths(paths)

    def _on_browse_files_clicked(self) -> None:
        """Browse / Add files / Add-file cell → native multi-file picker."""
        # Build a user-friendly filter string from ALL_CONVERT_EXTS.
        # We separate image / word / other groups so the picker is clear.
        img = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        word = " ".join(f"*{e}" for e in sorted(WORD_EXTS))
        other = " ".join(f"*{e}" for e in sorted(FITZ_EXTS))
        all_ = " ".join(f"*{e}" for e in sorted(ALL_CONVERT_EXTS))
        flt = (
            f"All supported ({all_});;"
            f"Images ({img});;"
            f"Word ({word});;"
            f"Other ({other})"
        )
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add files to convert", "", flt
        )
        if paths:
            self._add_paths(paths)

    def _on_browse_folder(self) -> None:
        current = self._folder_input.text() or self._output_dir
        folder = QFileDialog.getExistingDirectory(
            self, "Choose output folder", current
        )
        if not folder:
            return
        self._output_dir = folder
        self._folder_input.set_text(folder)

    def _set_page_size(self, value: str) -> None:
        self._page_size = value
        # TODO: backend doesn't consume this yet — keeping in state only.

    def _set_orientation(self, value: str) -> None:
        self._orientation = value
        # TODO: backend doesn't consume this yet.

    def _set_margin(self, value: str) -> None:
        self._margin = value
        # TODO: backend doesn't consume this yet.

    def _on_cancel_clicked(self) -> None:
        """Cancel — empty the queue. (Doesn't abort a running conversion.)"""
        self._items.clear()
        self._sync_queue_ui()
        self._update_action_bar()

    # ════════════════════════════════════════════════════════════════════════
    # Convert action
    # ════════════════════════════════════════════════════════════════════════

    def _on_convert_clicked(self) -> None:
        """Convert button → run directly using the Save-as pane's values."""
        if not self._items:
            return
        if self._current_job is not None:
            return  # already running — button should be disabled anyway

        # Snapshot the rail's Save-as values — these are the user's explicit
        # choice, so we don't pop a second dialog asking for the same info.
        self._filename = (self._filename_input.text().strip() or self._filename)
        if not self._filename.lower().endswith(".pdf"):
            self._filename = self._filename + ".pdf"
        folder = self._folder_input.text().strip() or self._output_dir
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            show_toast(self._canvas_widget,
                       f"Can't write to folder: {exc}",
                       kind="error")
            return
        dest = os.path.join(folder, self._filename)

        paths = [it["path"] for it in self._items]
        job = _ConvertJob(paths, dest, self._convert_signals)
        self._current_job = job
        self._progress = (0, len(paths), "")
        self._update_action_bar()
        self._pool.start(job)

    def _on_convert_progress(self, i: int, total: int, name: str) -> None:
        """Worker emitted per-file progress — refresh the button's label."""
        if self._current_job is None:
            return
        self._progress = (i, total, name)
        self._update_action_bar()

    def _on_convert_succeeded(self, dest: str) -> None:
        """Conversion finished — show a success toast with an Open action."""
        self._current_job = None
        self._progress = None

        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        folder_url = QUrl.fromLocalFile(os.path.dirname(os.path.abspath(dest)))
        file_url   = QUrl.fromLocalFile(os.path.abspath(dest))

        def _open_file() -> None:
            # Open the PDF in the OS's default viewer.
            QDesktopServices.openUrl(file_url)

        show_toast(
            self._canvas_widget,
            f"Saved {os.path.basename(dest)}",
            kind="success",
            duration_ms=6000,
            action=("Open", _open_file),
        )
        self._update_action_bar()

    def _on_convert_failed(self, message: str) -> None:
        self._current_job = None
        self._progress = None
        show_toast(self._canvas_widget,
                   f"Convert failed: {message}",
                   kind="error")
        self._update_action_bar()

    # ════════════════════════════════════════════════════════════════════════
    # Programmatic helpers — exposed for headless verification.
    # ════════════════════════════════════════════════════════════════════════

    def add_files(self, paths: list[str]) -> None:
        """
        Public helper used by verification harnesses (and any embedder that
        wants to prepopulate the queue). Mirrors the drop-path codepath.
        """
        self._add_paths(paths)
