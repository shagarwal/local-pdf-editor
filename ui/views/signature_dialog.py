"""
Insert-signature dialog for the Edit PDF tool.

Two capture modes, presented as tabs:

- **Draw** — a signature pad the user signs with the mouse (or a pen/touch
  digitiser, which Qt delivers as mouse events). Strokes are captured as
  polylines and rendered to a tight-cropped transparent PNG.
- **Type** — the user types their name and picks one of the script/cursive
  fonts installed on the system (Segoe Script, Ink Free, … — availability is
  probed at dialog-open time). The styled text is rendered to a transparent
  PNG.

Both modes hand the EditView a PNG (`png_bytes()` after `exec()` returns
Accepted); the view places it as a regular ImageItem so signatures inherit
the existing move / resize / rotate / undo / serialise / save machinery. PNGs
are rendered at 2× the on-screen size so the placed item stays crisp after
the usual small down-scale.

Kept in its own module (rather than growing edit.py further) because the pad
widget + font probing are self-contained and only needed when the user
actually opens the dialog. Imports from `.edit` happen at call time — by
then `ui.views.edit` is fully loaded, so there's no circular-import risk.
"""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import tokens
from ..fonts import SERIF_FAMILY
from ..primitives import Button, ui_font


# Script/cursive families commonly present on Windows installs (Segoe Script
# and Ink Free ship with Windows 10/11; the rest arrive with Office or other
# common software). Probed against QFontDatabase at dialog construction —
# only the ones actually installed are offered, so a picked font is always
# renderable. Order = display order, roughly "most signature-like" first.
_SIGNATURE_FONT_CANDIDATES = [
    "Segoe Script",
    "Lucida Handwriting",
    "Edwardian Script ITC",
    "Freestyle Script",
    "Brush Script MT",
    "Monotype Corsiva",
    "Ink Free",
    "Mistral",
]

# Render scale for the produced PNGs. 2× the logical size keeps the placed
# signature crisp on screen and in the saved PDF after the EditView's
# fit-into-360×140 down-scale.
_RENDER_SCALE = 2.0


def _png_bytes(img: QImage) -> bytes:
    """Encode a QImage as PNG bytes (in-memory, no temp file)."""
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _available_signature_fonts() -> tuple[list[str], bool]:
    """Return (families, is_fallback).

    `families` is the subset of `_SIGNATURE_FONT_CANDIDATES` installed on
    this machine. If none are installed (e.g. a stripped-down system), fall
    back to the bundled serif rendered in italic — not a true script face,
    but an elegant approximation that never fails. `is_fallback` tells the
    renderer to apply the italic.
    """
    installed = set(QFontDatabase.families())
    found = [f for f in _SIGNATURE_FONT_CANDIDATES if f in installed]
    if found:
        return found, False
    return [SERIF_FAMILY], True


class _SignaturePad(QWidget):
    """Mouse-drawn signature capture surface.

    Fixed-size white card. Each press-drag-release becomes one polyline in
    `self._strokes`; paintEvent replays them all plus the in-progress one.
    `render_png()` crops to the inked bounding box and returns a transparent
    PNG, or None if the pad is blank.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(460, 180)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._strokes: list[list[QPointF]] = []
        self._current: list[QPointF] | None = None

    def clear(self) -> None:
        self._strokes = []
        self._current = None
        self.update()

    def has_ink(self) -> bool:
        return bool(self._strokes) or bool(self._current)

    # ── Mouse capture ────────────────────────────────────────────────────────
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._current = [QPointF(e.position())]
            self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._current is not None:
            self._current.append(QPointF(e.position()))
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._current is not None:
            # Keep even single-point "dots" — the dot over an i is part of
            # plenty of signatures.
            self._strokes.append(self._current)
            self._current = None
            self.update()

    # ── Painting ─────────────────────────────────────────────────────────────
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # White card with the standard hairline rule border.
        p.setPen(QPen(QColor(tokens.RULE), 1))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)

        # Faint baseline ~72% down the card — the visual cue every signature
        # field uses to say "sign here, on this line".
        p.setPen(QPen(QColor(tokens.RULE), 1, Qt.PenStyle.DashLine))
        y = int(self.height() * 0.72)
        p.drawLine(24, y, self.width() - 24, y)

        if not self.has_ink():
            p.setPen(QColor(tokens.INK_3))
            p.setFont(ui_font(13))
            p.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "Sign here with your mouse"
            )

        pen = QPen(QColor("#000000"))
        pen.setWidthF(2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        strokes = self._strokes + ([self._current] if self._current else [])
        for stroke in strokes:
            self._draw_stroke(p, stroke)

    @staticmethod
    def _draw_stroke(p: QPainter, stroke: list[QPointF]) -> None:
        if len(stroke) == 1:
            # A click without drag — render as a dot (zero-length lines
            # don't paint with every raster backend).
            p.drawPoint(stroke[0])
            return
        path = QPainterPath(stroke[0])
        for pt in stroke[1:]:
            path.lineTo(pt)
        p.drawPath(path)

    # ── PNG export ───────────────────────────────────────────────────────────
    def render_png(self) -> bytes | None:
        """Render the strokes to a tight-cropped transparent PNG at 2×."""
        if not self._strokes:
            return None
        xs = [pt.x() for s in self._strokes for pt in s]
        ys = [pt.y() for s in self._strokes for pt in s]
        # Padding covers the stroke width (2.5) plus antialiasing fringe.
        pad = 4.0
        x0, y0 = min(xs) - pad, min(ys) - pad
        w = (max(xs) - min(xs)) + 2 * pad
        h = (max(ys) - min(ys)) + 2 * pad

        img = QImage(
            max(1, round(w * _RENDER_SCALE)),
            max(1, round(h * _RENDER_SCALE)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(_RENDER_SCALE, _RENDER_SCALE)
        p.translate(-x0, -y0)
        pen = QPen(QColor("#000000"))
        pen.setWidthF(2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for stroke in self._strokes:
            self._draw_stroke(p, stroke)
        p.end()
        return _png_bytes(img)


class SignatureDialog(QDialog):
    """Modal draw-or-type signature capture.

    Usage: construct with `mode` ("draw" | "type") to pick the initial tab,
    `exec()`, and on Accepted read `png_bytes()` — a transparent PNG of the
    signature, or None if somehow empty (the Insert button no-ops rather
    than accepting when there's nothing to insert, so Accepted implies a
    real image in practice).
    """

    def __init__(self, parent: QWidget | None = None, mode: str = "draw") -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert signature")
        self.setModal(True)
        self.setStyleSheet(f"background: {tokens.PAPER};")
        self._png: bytes | None = None
        self._families, self._font_fallback = _available_signature_fonts()

        # Deferred import — edit.py is fully loaded by the time this dialog
        # is constructed (it's only ever opened from the EditView), so this
        # dodges the module-level circular import.
        from .edit import _ToolToggleButton, _form_label, _style_combo

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # ── Mode tabs (Draw / Type) ──────────────────────────────────────────
        # Reuses the palette's checkable toggle styling instead of a QTabWidget
        # so the dialog chrome matches the rest of Folio.
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._draw_tab_btn = _ToolToggleButton("Draw", self)
        self._type_tab_btn = _ToolToggleButton("Type", self)
        for i, btn in enumerate((self._draw_tab_btn, self._type_tab_btn)):
            self._tab_group.addButton(btn)
            btn.clicked.connect(lambda _=False, idx=i: self._pages.setCurrentIndex(idx))
            tab_row.addWidget(btn)
        tab_row.addStretch(1)
        root.addLayout(tab_row)

        # ── Stacked pages ────────────────────────────────────────────────────
        self._pages = QStackedWidget(self)

        # Page 0 — draw.
        draw_page = QWidget(self)
        draw_lay = QVBoxLayout(draw_page)
        draw_lay.setContentsMargins(0, 0, 0, 0)
        draw_lay.setSpacing(6)
        self._pad = _SignaturePad(draw_page)
        draw_lay.addWidget(self._pad)
        clear_row = QHBoxLayout()
        clear_btn = Button("Clear", variant="ghost", size="sm", parent=draw_page)
        clear_btn.clicked.connect(self._pad.clear)
        clear_row.addWidget(clear_btn)
        clear_row.addStretch(1)
        draw_lay.addLayout(clear_row)
        self._pages.addWidget(draw_page)

        # Page 1 — type.
        type_page = QWidget(self)
        type_lay = QVBoxLayout(type_page)
        type_lay.setContentsMargins(0, 0, 0, 0)
        type_lay.setSpacing(6)

        type_lay.addWidget(_form_label("Name", type_page))
        self._name_edit = QLineEdit(type_page)
        self._name_edit.setPlaceholderText("Your name")
        self._name_edit.setFont(ui_font(14))
        self._name_edit.setStyleSheet(
            f"""
            QLineEdit {{
                background: #ffffff;
                color: {tokens.INK};
                border: 1px solid {tokens.RULE};
                border-radius: 6px;
                padding: 6px 8px;
            }}
            QLineEdit:focus {{ border-color: {tokens.RULE_2}; }}
            """
        )
        self._name_edit.textChanged.connect(self._refresh_preview)
        type_lay.addWidget(self._name_edit)

        type_lay.addWidget(_form_label("Style", type_page))
        self._font_combo = QComboBox(type_page)
        _style_combo(self._font_combo)
        for fam in self._families:
            self._font_combo.addItem(fam)
            # Show each entry in its own face so the dropdown doubles as a
            # live specimen sheet.
            f = QFont(fam, 12)
            f.setItalic(self._font_fallback)
            self._font_combo.setItemData(
                self._font_combo.count() - 1, f, Qt.ItemDataRole.FontRole
            )
        self._font_combo.currentTextChanged.connect(self._refresh_preview)
        type_lay.addWidget(self._font_combo)

        # Live preview — white card matching the draw pad's look, rendered
        # in the currently chosen face at signature-ish size.
        self._preview = QLabel(type_page)
        self._preview.setFixedSize(460, 96)
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setStyleSheet(
            f"background: #ffffff; border: 1px solid {tokens.RULE};"
            f" border-radius: 8px; color: {tokens.INK};"
        )
        type_lay.addWidget(self._preview)
        type_lay.addStretch(1)
        self._pages.addWidget(type_page)

        root.addWidget(self._pages)

        # ── Bottom actions ───────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = Button("Cancel", variant="ghost", size="md", parent=self)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        insert_btn = Button("Insert", variant="primary", size="md", parent=self)
        insert_btn.clicked.connect(self._on_insert)
        btn_row.addWidget(insert_btn)
        root.addLayout(btn_row)

        # Initial tab per the caller's entry point.
        start = 1 if mode == "type" else 0
        (self._type_tab_btn if start else self._draw_tab_btn).setChecked(True)
        self._pages.setCurrentIndex(start)
        self._refresh_preview()

    # ── Type-tab preview ─────────────────────────────────────────────────────
    def _refresh_preview(self) -> None:
        text = self._name_edit.text().strip() or "Signature"
        f = QFont(self._font_combo.currentText())
        f.setPointSizeF(30)
        f.setItalic(self._font_fallback)
        self._preview.setFont(f)
        self._preview.setText(text)

    # ── Result plumbing ──────────────────────────────────────────────────────
    def png_bytes(self) -> bytes | None:
        return self._png

    def _on_insert(self) -> None:
        """Render the active tab's content; no-op (dialog stays open) if empty."""
        if self._pages.currentIndex() == 0:
            data = self._pad.render_png()
        else:
            data = self._render_typed_png()
        if data is None:
            return
        self._png = data
        self.accept()

    def _render_typed_png(self) -> bytes | None:
        """Render the typed name in the chosen face to a transparent PNG."""
        text = self._name_edit.text().strip()
        if not text:
            return None
        f = QFont(self._font_combo.currentText())
        # 56pt logical (×2 render scale) gives plenty of resolution for the
        # placed item's typical on-page width.
        f.setPointSizeF(56)
        f.setItalic(self._font_fallback)
        fm = QFontMetricsF(f)
        pad = 8.0
        # horizontalAdvance underestimates swashy script faces whose glyphs
        # overhang their advance widths, so take the max with the actual
        # painted bounding rect.
        w = max(fm.horizontalAdvance(text), fm.boundingRect(text).width()) + 2 * pad
        h = fm.height() + 2 * pad

        img = QImage(
            max(1, round(w * _RENDER_SCALE)),
            max(1, round(h * _RENDER_SCALE)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.scale(_RENDER_SCALE, _RENDER_SCALE)
        p.setFont(f)
        p.setPen(QColor("#000000"))
        p.drawText(QPointF(pad, pad + fm.ascent()), text)
        p.end()
        return _png_bytes(img)
