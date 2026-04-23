"""
Shared Qt widget primitives.

Direct port of `design_handoff_pdf_editor/src/primitives.jsx` into PySide6.
Every color, radius, and font binds to `ui.tokens` / `ui.fonts`.

Public widgets:
    Button        — primary / accent / secondary / ghost / danger, sm/md/lg
    IconButton    — 28×28 icon-only button with active state
    Kbd           — keyboard-cap style inline hint
    Label         — uppercase 11px section/field label
    Input         — bordered container wrapping a QLineEdit, with prefix icon slot
    PdfBadge      — small "PDF" label in accent tint
    PdfThumb      — miniature page-representation with tone colour
    Toggle        — 28×16 pill switch, animated knob
    Chip          — small selectable rounded button (presets, pickers)

Helpers:
    mono_font(size)   — QFont in the mono family
    ui_font(size, w)  — QFont in the UI family
    serif_font(...)   — QFont in the italic-serif display family
    apply_shadow()    — attach a QGraphicsDropShadowEffect from a token spec
"""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    Qt,
    Property,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import fonts, tokens
from .icons import icon as mk_icon, icon_pixmap


# ─── Font helpers ─────────────────────────────────────────────────────────────

# Sizes in the design spec are CSS pixels. Qt's QFont(family, size) constructor
# interprets size as *points* (~1.33× px at 96 DPI), which would render
# everything ~33% too large. Always use setPixelSize() so token sizes match the
# design 1:1. Inter + Instrument Serif look best with hinting off (both are
# designed for screens without pixel snapping); JetBrains Mono tolerates either.

def ui_font(size: int = tokens.FS_BODY, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(fonts.UI_FAMILY)
    f.setPixelSize(size)
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tokens.LS_BODY_EM * 100)
    return f


def mono_font(size: int = tokens.FS_META, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(fonts.MONO_FAMILY)
    f.setPixelSize(size)
    f.setWeight(weight)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def serif_font(size: int = tokens.FS_SERIF, italic: bool = True) -> QFont:
    f = QFont(fonts.SERIF_FAMILY)
    f.setPixelSize(size)
    f.setItalic(italic)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tokens.LS_TITLE_EM * 100)
    return f


# ─── Shadow helper ────────────────────────────────────────────────────────────

def apply_shadow(widget: QWidget, shadow: tokens.Shadow) -> QGraphicsDropShadowEffect:
    """Attach a drop-shadow effect to `widget` per the token spec. Returns it."""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(shadow.blur)
    eff.setOffset(shadow.dx, shadow.dy)
    c = QColor(tokens.INK)
    c.setAlphaF(shadow.color_alpha)
    eff.setColor(c)
    widget.setGraphicsEffect(eff)
    return eff


# ─── Button ───────────────────────────────────────────────────────────────────

Variant = Literal["primary", "secondary", "ghost", "accent", "danger"]
Size = Literal["sm", "md", "lg"]


# Accent edge & hover tint are derived slightly darker/lighter than the base
# accent for the border and pressed states. Matches the JSX spec.
_ACCENT_EDGE    = tokens.oklch_hex(0.50, 0.17, 30)
_ACCENT_HOVER   = tokens.oklch_hex(0.62, 0.17, 30)
_ACCENT_PRESSED = tokens.oklch_hex(0.54, 0.17, 30)
_DANGER         = tokens.oklch_hex(0.55, 0.18, 25)
_DANGER_TINT_8  = tokens.oklch_rgba_str(0.55, 0.18, 25, 0.08)
_INK_TINT_6     = tokens.oklch_rgba_str(0.18, 0.012, 60, 0.06)
_INK_TINT_10    = tokens.oklch_rgba_str(0.18, 0.012, 60, 0.10)


_BTN_SIZE_MAP: dict[Size, tuple[int, int, int, int]] = {
    # (pad_v, pad_h, border_radius, font_size_px)
    "sm": (4, 8, tokens.RADIUS_SM, 12),
    "md": (7, 12, 8, tokens.FS_BUTTON),
    "lg": (10, 16, 8, tokens.FS_BODY),
}


def _button_qss(variant: Variant) -> str:
    if variant == "primary":
        return f"""
            QPushButton {{
                background: {tokens.INK};
                color: {tokens.PAPER};
                border: 1px solid {tokens.INK};
            }}
            QPushButton:hover {{ background: {tokens.INK_2}; }}
            QPushButton:pressed {{ background: {tokens.INK}; }}
            QPushButton:disabled {{
                background: {tokens.INK_3}; color: {tokens.PAPER_2};
                border-color: {tokens.INK_3};
            }}
        """
    if variant == "accent":
        return f"""
            QPushButton {{
                background: {tokens.ACCENT};
                color: {tokens.ACCENT_INK};
                border: 1px solid {_ACCENT_EDGE};
            }}
            QPushButton:hover {{ background: {_ACCENT_HOVER}; }}
            QPushButton:pressed {{ background: {_ACCENT_PRESSED}; }}
            QPushButton:disabled {{
                background: {tokens.oklch_hex(0.80, 0.05, 30)};
                color: {tokens.PAPER};
                border-color: transparent;
            }}
        """
    if variant == "secondary":
        return f"""
            QPushButton {{
                background: {tokens.PAPER};
                color: {tokens.INK_2};
                border: 1px solid {tokens.RULE};
            }}
            QPushButton:hover {{
                background: {tokens.PAPER_2};
                border-color: {tokens.RULE_2};
            }}
            QPushButton:pressed {{ background: {tokens.PAPER_3}; }}
            QPushButton:disabled {{ color: {tokens.INK_4}; }}
        """
    if variant == "ghost":
        return f"""
            QPushButton {{
                background: transparent;
                color: {tokens.INK_2};
                border: 1px solid transparent;
            }}
            QPushButton:hover {{ background: {_INK_TINT_6}; }}
            QPushButton:pressed {{ background: {_INK_TINT_10}; }}
            QPushButton:disabled {{ color: {tokens.INK_4}; }}
        """
    # danger
    return f"""
        QPushButton {{
            background: transparent;
            color: {_DANGER};
            border: 1px solid transparent;
        }}
        QPushButton:hover {{ background: {_DANGER_TINT_8}; }}
    """


_ICON_COLOR_BY_VARIANT: dict[Variant, str] = {
    "primary":   tokens.PAPER,
    "accent":    tokens.ACCENT_INK,
    "secondary": tokens.INK_2,
    "ghost":     tokens.INK_2,
    "danger":    _DANGER,
}


class Button(QPushButton):
    """A themed QPushButton honouring the design's five variants + three sizes."""

    def __init__(
        self,
        text: str = "",
        variant: Variant = "secondary",
        size: Size = "md",
        icon_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant: Variant = variant
        self._size: Size = size
        self._icon_name = icon_name

        pad_v, pad_h, radius, fs = _BTN_SIZE_MAP[size]
        self.setFont(ui_font(fs, QFont.Weight.Medium))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        base_qss = f"""
            QPushButton {{
                padding: {pad_v}px {pad_h}px;
                border-radius: {radius}px;
                font-weight: 500;
            }}
        """
        self.setStyleSheet(base_qss + _button_qss(variant))

        if icon_name:
            self.setIcon(mk_icon(icon_name, _ICON_COLOR_BY_VARIANT[variant], size=14))
            self.setIconSize(QSize(14, 14))


# ─── IconButton ───────────────────────────────────────────────────────────────

class IconButton(QPushButton):
    """
    Square 28×28 icon-only button. Matches IconButton in primitives.jsx.

    Active (on) state tints the background and deepens the icon colour.
    Hover mimics the active look.
    """

    def __init__(
        self,
        icon_name: str,
        tooltip: str = "",
        size: int = 28,
        icon_px: int = 16,
        active: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._icon_px = icon_px
        self._active = active

        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"""
            QPushButton {{
                border: none;
                border-radius: {tokens.RADIUS_SM}px;
                background: {'{}'.format(_INK_TINT_6) if active else 'transparent'};
            }}
            QPushButton:hover {{ background: {_INK_TINT_6}; }}
            """
        )
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        color = tokens.INK if (self._active or self.underMouse()) else tokens.INK_3
        self.setIcon(mk_icon(self._icon_name, color, size=self._icon_px))
        self.setIconSize(QSize(self._icon_px, self._icon_px))

    def set_active(self, active: bool) -> None:
        self._active = active
        self.setStyleSheet(
            f"""
            QPushButton {{
                border: none;
                border-radius: {tokens.RADIUS_SM}px;
                background: {_INK_TINT_6 if active else 'transparent'};
            }}
            QPushButton:hover {{ background: {_INK_TINT_6}; }}
            """
        )
        self._refresh_icon()

    def enterEvent(self, e: QEvent) -> None:
        super().enterEvent(e)
        self._refresh_icon()

    def leaveEvent(self, e: QEvent) -> None:
        super().leaveEvent(e)
        self._refresh_icon()


# ─── Kbd (keyboard hint) ──────────────────────────────────────────────────────

class Kbd(QLabel):
    """Keyboard-cap styled inline hint (e.g. `Ctrl`, `R`)."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        f = mono_font(10, QFont.Weight.Medium)
        self.setFont(f)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            f"""
            QLabel {{
                background: {tokens.PAPER};
                color: {tokens.INK_3};
                border: 1px solid {tokens.RULE_2};
                border-bottom-width: 2px;
                border-radius: 4px;
                padding: 0 6px;
                min-height: 18px;
                max-height: 18px;
            }}
            """
        )
        # Compute width manually — Qt's QSS padding isn't always included in a
        # QLabel's sizeHint, which was truncating multi-character keys like
        # "Ctrl" when the widget sat in a Fixed-size-policy layout. Measure
        # the text ourselves and pin the widget's fixed size.
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(f)
        text_w = fm.horizontalAdvance(text)
        self.setFixedSize(max(18, text_w + 14), 18)  # 14 = 6+6 padding + 2 border
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)


# ─── Label (uppercase caption) ────────────────────────────────────────────────

class Label(QLabel):
    """Uppercase 11px section label (ink-3)."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text.upper(), parent)
        f = ui_font(tokens.FS_LABEL, QFont.Weight.Medium)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tokens.LS_LABEL_EM * 100)
        self.setFont(f)
        self.setStyleSheet(f"color: {tokens.INK_3};")


# ─── Input ────────────────────────────────────────────────────────────────────

class Input(QFrame):
    """
    Bordered text-input container with optional prefix icon slot.

    Exposes a QLineEdit via `.line_edit` — wire to `.textChanged` / `.text()`
    as usual. The outer container shows a focus ring when the inner edit is
    focused (achieved via an event filter flipping the `focused` property).
    """

    def __init__(
        self,
        placeholder: str = "",
        prefix_icon: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("focused", False)

        self.setStyleSheet(
            f"""
            Input {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 8px;
            }}
            Input[focused="true"] {{
                border-color: {tokens.INK_3};
            }}
            Input QLineEdit {{
                border: none;
                background: transparent;
                padding: 8px 12px;
                font-size: {tokens.FS_BUTTON}px;
                color: {tokens.INK};
                selection-background-color: {tokens.ACCENT};
                selection-color: {tokens.ACCENT_INK};
            }}
            """
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._prefix_label: QLabel | None = None
        if prefix_icon:
            self._prefix_label = QLabel(self)
            self._prefix_label.setPixmap(icon_pixmap(prefix_icon, tokens.INK_4, size=14))
            self._prefix_label.setContentsMargins(10, 0, 0, 0)
            row.addWidget(self._prefix_label)

        self.line_edit = QLineEdit(self)
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setFont(ui_font(tokens.FS_BUTTON))
        self.line_edit.installEventFilter(self)
        row.addWidget(self.line_edit, 1)

    def eventFilter(self, obj, event: QEvent) -> bool:
        if obj is self.line_edit:
            if event.type() == QEvent.Type.FocusIn:
                self.setProperty("focused", True)
                self.style().unpolish(self)
                self.style().polish(self)
            elif event.type() == QEvent.Type.FocusOut:
                self.setProperty("focused", False)
                self.style().unpolish(self)
                self.style().polish(self)
        return super().eventFilter(obj, event)

    # Convenience pass-throughs
    def text(self) -> str:
        return self.line_edit.text()

    def set_text(self, text: str) -> None:
        self.line_edit.setText(text)


# ─── PdfBadge ─────────────────────────────────────────────────────────────────

class PdfBadge(QLabel):
    """Small uppercase 'PDF' tag, accent-tinted."""

    def __init__(self, text: str = "PDF", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        f = mono_font(9, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106)  # ~0.06em
        self.setFont(f)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            f"""
            QLabel {{
                background: {tokens.oklch_rgba_str(0.55, 0.17, 30, 0.10)};
                color: {tokens.oklch_hex(0.48, 0.18, 30)};
                border-radius: 3px;
                padding: 1px 5px;
            }}
            """
        )
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)


# ─── PdfThumb ─────────────────────────────────────────────────────────────────

# Tone-colour pairs (bg, fg) for the miniature page preview. Matches the JSX.
_TONE_PAIRS: dict[str, tuple[str, str]] = {
    "warm": (tokens.oklch_hex(0.96, 0.03,  70), tokens.oklch_hex(0.88, 0.06,  60)),
    "cool": (tokens.oklch_hex(0.96, 0.02, 220), tokens.oklch_hex(0.85, 0.05, 220)),
    "moss": (tokens.oklch_hex(0.95, 0.03, 150), tokens.oklch_hex(0.82, 0.06, 150)),
    "plum": (tokens.oklch_hex(0.95, 0.03, 330), tokens.oklch_hex(0.82, 0.06, 330)),
}


class PdfThumb(QWidget):
    """
    Miniature page-representation. Width = `size`, height = size*1.28.
    Drawn with QPainter for pixel-perfect control.
    """

    def __init__(
        self,
        tone: str = "warm",
        size: int = 40,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tone = tone if tone in _TONE_PAIRS else "warm"
        self._size = size
        w = size
        h = int(size * 1.28)
        self.setFixedSize(w, h)
        apply_shadow(self, tokens.Shadow(blur=3, dx=0, dy=1, color_alpha=0.08))

    def set_tone(self, tone: str) -> None:
        self._tone = tone if tone in _TONE_PAIRS else "warm"
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        bg, fg = _TONE_PAIRS[self._tone]
        w = self.width()
        h = self.height()

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Rounded-corner background
        path = QPainterPath()
        path.addRoundedRect(0, 0, w, h, tokens.RADIUS_PAGE, tokens.RADIUS_PAGE)
        p.fillPath(path, QColor(bg))

        # Folded corner top-right: triangle from (w-10, 0) -> (w, 0) -> (w, 10)
        corner = QPainterPath()
        corner.moveTo(w - 10, 0)
        corner.lineTo(w, 0)
        corner.lineTo(w, 10)
        corner.closeSubpath()
        p.fillPath(corner, QColor(fg))

        # Body lines — 4 horizontal bars inset 6px with varying widths.
        inset = 6
        bar_h = max(1, int(h * 0.012))  # ~2px at size=40
        if bar_h < 2:
            bar_h = 2
        gap = 3
        fg_col = QColor(fg)
        line_widths = [0.70, 0.90, 0.85, 0.60]
        opacities   = [0.60, 0.40, 0.40, 0.40]
        y = inset
        for lw, op in zip(line_widths, opacities):
            c = QColor(fg_col)
            c.setAlphaF(op)
            p.fillRect(inset, y, int((w - inset * 2) * lw), bar_h, c)
            y += bar_h + gap

        p.end()


# ─── Toggle ───────────────────────────────────────────────────────────────────

class Toggle(QAbstractButton):
    """28×16 animated pill switch. `checked` drives colour + knob position."""

    toggled_value = Signal(bool)

    _TRACK_W = 28
    _TRACK_H = 16
    _KNOB_D = 12
    _OFF_X = 2
    _ON_X = _TRACK_W - _KNOB_D - 2  # = 14

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self._TRACK_W, self._TRACK_H)

        self._knob_x = self._ON_X if checked else self._OFF_X
        self.setChecked(checked)

        self._anim = QPropertyAnimation(self, b"knob_x", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)

        self.toggled.connect(self._on_toggled)

    def _on_toggled(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob_x)
        self._anim.setEndValue(self._ON_X if on else self._OFF_X)
        self._anim.start()
        self.toggled_value.emit(on)

    # QPropertyAnimation needs a Qt-registered property
    def _get_knob_x(self) -> int:
        return self._knob_x

    def _set_knob_x(self, v: int) -> None:
        self._knob_x = int(v)
        self.update()

    knob_x = Property(int, _get_knob_x, _set_knob_x)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Track
        track_color = QColor(tokens.INK) if self.isChecked() else QColor(tokens.RULE_2)
        p.setBrush(track_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(0, 0, self._TRACK_W, self._TRACK_H, self._TRACK_H / 2, self._TRACK_H / 2)

        # Knob
        p.setBrush(QColor(tokens.PAPER))
        p.drawEllipse(self._knob_x, 2, self._KNOB_D, self._KNOB_D)
        p.end()


# ─── Chip ─────────────────────────────────────────────────────────────────────

class Chip(QPushButton):
    """
    Small rounded selectable button. Two variants by sub-role:

      role="preset"  — tiny mono tag, used for Extract presets (e.g. "odd").
      role="picker"  — page-size / orientation / margin chips, ink-2 border on active.

    Toggle via `.setChecked(True)` (it's a checkable QPushButton).
    """

    def __init__(
        self,
        text: str,
        role: Literal["preset", "picker"] = "picker",
        checkable: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._role = role
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        if role == "preset":
            self.setFont(mono_font(11))
            self.setStyleSheet(
                f"""
                QPushButton {{
                    background: {tokens.PAPER_2};
                    color: {tokens.INK_3};
                    border: 1px solid {tokens.RULE};
                    border-radius: {tokens.RADIUS_SM}px;
                    padding: 3px 8px;
                }}
                QPushButton:hover {{ background: {tokens.PAPER_3}; }}
                QPushButton:checked {{
                    background: {tokens.INK};
                    color: {tokens.PAPER};
                    border-color: {tokens.INK};
                }}
                """
            )
        else:
            self.setFont(ui_font(tokens.FS_BUTTON, QFont.Weight.Medium))
            self.setStyleSheet(
                f"""
                QPushButton {{
                    background: {tokens.PAPER};
                    color: {tokens.INK_2};
                    border: 1px solid {tokens.RULE};
                    border-radius: {tokens.RADIUS_SM}px;
                    padding: 6px 10px;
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
