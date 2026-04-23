"""
Floating toast notifications.

A single `show_toast(parent, text, kind)` call pops a pill-shaped, self-dismissing
notification anchored to the bottom-centre of `parent`. Only one toast is active
at a time per parent: showing a new toast cancels the previous one (tracked via
`parent._folio_toast`).

The toast is a frameless top-level-ish `QWidget` parented to the given widget so
Qt clips it to the app window. It animates:
    - fade in   : 160 ms
    - hold      : `duration_ms`
    - fade out  : 200 ms
then self-deletes.

Visual tokens pulled from `ui.tokens`; colours and iconography match the design
spec in the module docstring for `ui.views.extract`.
"""

from __future__ import annotations

from typing import Callable, Literal, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from . import tokens
from .icons import icon_pixmap
from .primitives import apply_shadow, ui_font


Kind = Literal["success", "error"]

# Error red — used only here, so defined locally rather than bloating tokens.py.
_ERROR_BG = tokens.oklch_hex(0.55, 0.18, 25)


# ═════════════════════════════════════════════════════════════════════════════
# _Toast — the visual pill. Public entry point is `show_toast()` below.
# ═════════════════════════════════════════════════════════════════════════════

class _Toast(QWidget):
    """Internal toast widget. Do not instantiate directly — use `show_toast`."""

    def __init__(
        self,
        parent: QWidget,
        text: str,
        kind: Kind,
        duration_ms: int,
        action: Optional[tuple[str, Callable[[], None]]] = None,
    ) -> None:
        # Parented so Qt clips it and cleans it up if the parent dies, but we
        # manually reposition rather than using the parent's layout.
        super().__init__(parent)

        self._duration_ms = duration_ms

        # Qt allows only one QGraphicsEffect per widget. To get BOTH a drop
        # shadow AND a fade animation, we structure this as an outer widget
        # (this one) carrying the opacity effect, wrapping an inner pill
        # (`self._pill`) that carries the shadow.
        outer_layout = QHBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        bg, fg, icon_name = _kind_style(kind)
        self._pill = QFrame(self)
        self._pill.setStyleSheet(
            f"""
            QFrame {{
                background: {bg};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                color: {fg};
            }}
            """
        )
        self._pill.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(self._pill)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(8)

        icon_label = QLabel(self._pill)
        icon_label.setPixmap(icon_pixmap(icon_name, fg, size=14, stroke=2.0))
        icon_label.setFixedSize(QSize(14, 14))
        row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)

        text_label = QLabel(text, self._pill)
        text_label.setFont(ui_font(tokens.FS_BUTTON, QFont.Weight.Medium))
        row.addWidget(text_label, 0, Qt.AlignmentFlag.AlignVCenter)

        # Optional inline action — a clickable button after the text. Styled
        # to blend with the pill: transparent bg, underlined label, hover
        # slight-white-tint. Click runs the callback then dismisses.
        if action is not None:
            label, callback = action
            btn = QPushButton(label, self._pill)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(ui_font(tokens.FS_BUTTON, QFont.Weight.Medium))
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: transparent;
                    color: {fg};
                    border: none;
                    padding: 0 4px;
                    text-decoration: underline;
                }}
                QPushButton:hover {{
                    color: white;
                }}
                """
            )
            def _on_click() -> None:
                try:
                    callback()
                finally:
                    self._start_fade_out()
            btn.clicked.connect(_on_click)
            row.addSpacing(4)
            row.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # Shadow on the inner pill, opacity on the outer wrapper.
        apply_shadow(self._pill, tokens.SHADOW_MD)
        outer_layout.addWidget(self._pill)

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)

        self._fade_in = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade_in.setDuration(160)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._fade_out = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade_out.setDuration(200)
        self._fade_out.setStartValue(1.0)
        self._fade_out.setEndValue(0.0)
        self._fade_out.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_out.finished.connect(self.deleteLater)

        # Hold timer starts the fade-out after fade-in completes.
        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._start_fade_out)
        self._fade_in.finished.connect(
            lambda: self._hold_timer.start(self._duration_ms)
        )

        # Re-anchor on parent resize.
        parent.installEventFilter(self)

    def _start_fade_out(self) -> None:
        self._fade_out.start()

    def cancel(self) -> None:
        """Fast-path dismiss — used when a newer toast is requested."""
        self._fade_in.stop()
        self._fade_out.stop()
        self._hold_timer.stop()
        self.deleteLater()

    def anchor(self) -> None:
        """Position at the bottom-centre of the parent's visible area."""
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        pw = parent.width()
        ph = parent.height()
        x = (pw - self.width()) // 2
        # 28 px above the parent's bottom edge.
        y = ph - self.height() - 28
        self.move(max(0, x), max(0, y))

    def start(self) -> None:
        self.anchor()
        self.show()
        self.raise_()
        self._fade_in.start()

    # Keep the toast glued to the bottom-centre when the parent resizes.
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.anchor()
        return super().eventFilter(obj, event)


def _kind_style(kind: Kind) -> tuple[str, str, str]:
    """Return (background, text-colour, icon-name) for a toast kind."""
    if kind == "success":
        return tokens.INK, tokens.PAPER, "check"
    # error
    return _ERROR_BG, tokens.PAPER, "x"


# ═════════════════════════════════════════════════════════════════════════════
# Public API
# ═════════════════════════════════════════════════════════════════════════════

def show_toast(
    parent: QWidget,
    text: str,
    kind: Kind = "success",
    duration_ms: int = 3200,
    action: Optional[tuple[str, Callable[[], None]]] = None,
) -> _Toast:
    """
    Show a toast anchored to the bottom-centre of `parent`.

    Only one toast lives on a given parent at a time: any in-flight toast is
    cancelled and deleted before the new one appears. The active toast is
    stored on the parent as `_folio_toast` (dynamic attribute).

    If `action` is given as `(label, callback)`, a clickable button with that
    label is appended to the toast; clicking it runs `callback()` and
    dismisses the toast.
    """
    # Cancel previous toast if any.
    prev = getattr(parent, "_folio_toast", None)
    if prev is not None:
        prev.cancel()

    toast = _Toast(parent, text, kind, duration_ms, action=action)
    parent._folio_toast = toast  # type: ignore[attr-defined]
    toast.start()
    return toast
