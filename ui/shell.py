"""
Folio main window shell.

Holds the horizontal Sidebar + QStackedWidget layout, registers the four tool
views, and wires tool-switching to a 250ms fade-in animation on the active
stack page. Active-tool id is persisted via QSettings under "folio/tool".

Ported from `design_handoff_pdf_editor/src/app.jsx`.
"""

from __future__ import annotations

from typing import Dict

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QSettings,
    Qt,
)
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from . import fonts, primitives, tokens
from .sidebar import Sidebar


# QSettings keys. Scope them under "folio/*" to match the localStorage prefix
# used in the JSX reference.
_SETTINGS_ORG = "Folio"
_SETTINGS_APP = "Folio"
_SETTINGS_KEY_TOOL = "folio/tool"

# The five tool ids must match what the Sidebar emits via `tool_changed`.
_TOOL_IDS: tuple[str, ...] = ("extract", "combine", "custom", "convert", "edit")
_DEFAULT_TOOL = "extract"

def _make_placeholder(label: str) -> QWidget:
    """Centre-aligned 'View: X' stub used before a real view is implemented."""
    w = QWidget()
    w.setStyleSheet(f"background: {tokens.PAPER_2};")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    msg = QLabel(f"View: {label}", w)
    msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
    # Use the serif title face — it signals "this is still a placeholder"
    # without looking like a debug string.
    msg.setFont(primitives.serif_font(tokens.FS_SERIF, italic=True))
    msg.setStyleSheet(f"color: {tokens.INK_3}; background: {tokens.PAPER_2};")
    lay.addWidget(msg)
    return w


class MainWindow(QMainWindow):
    """
    Top-level window. Fixed 240px sidebar on the left, swappable content on
    the right. Handles tool persistence and view-switch animations.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.setWindowTitle("Folio — PDF Workshop")
        # Size defaults chosen so the canvas + 320 px rail fit the design's
        # intrinsic widths at every tool. The Convert / Combine drop zones
        # have ~612 px of natural content; with the 240 px sidebar that's a
        # 1172 px working area. We default to 1280 and enforce a 1040 px
        # minimum to prevent the canvas from clipping into the right rail.
        self.resize(1280, 840)
        self.setMinimumSize(1040, 620)

        # Paint the window background with PAPER_2 so the area behind the
        # (transparent) stack during view-in-flight animation never flashes
        # the system default window colour.
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(tokens.PAPER_2))
        self.setPalette(pal)
        self.setAutoFillBackground(True)

        # ─── Restore persisted active tool ──────────────────────────────
        self._settings = QSettings(_SETTINGS_ORG, _SETTINGS_APP)
        persisted = self._settings.value(_SETTINGS_KEY_TOOL, _DEFAULT_TOOL)
        self._active_tool = persisted if persisted in _TOOL_IDS else _DEFAULT_TOOL

        # ─── Central widget: horizontal layout (sidebar | stack) ────────
        central = QWidget(self)
        central.setStyleSheet(f"background: {tokens.PAPER_2};")
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._sidebar = Sidebar(self._active_tool, central)
        row.addWidget(self._sidebar)

        self._stack = QStackedWidget(central)
        self._stack.setStyleSheet(f"background: {tokens.PAPER_2};")
        row.addWidget(self._stack, 1)

        self.setCentralWidget(central)

        # ─── Register views ─────────────────────────────────────────────
        # `_views` maps tool id → stack index, so we can jump by name.
        self._views: Dict[str, int] = {}
        self._register_views()

        # ─── Animation state ────────────────────────────────────────────
        # A single reusable parallel animation group; we re-target it to the
        # current stack page on each switch. Holding onto the effect ref is
        # important — Qt takes ownership, but we need to keep the anim alive
        # too so it isn't GC'd mid-run.
        self._anim_group: QParallelAnimationGroup | None = None

        # Show the initial view with the current stack index (no animation
        # on first paint — the initial view should already be visible).
        self._stack.setCurrentIndex(self._views[self._active_tool])

        # ─── Wire the sidebar signal ────────────────────────────────────
        self._sidebar.tool_changed.connect(self._on_tool_changed)

    # ─── View registration ──────────────────────────────────────────────
    def _register_views(self) -> None:
        """
        Add the four tool views to the stack.

        Each view import is guarded so the shell still boots if one module
        has an import-time error — the failing tool falls back to a
        placeholder, the others continue to work.
        """
        from .views.extract import ExtractView
        from .views.combine import CombineView
        from .views.custom import CustomView
        from .views.convert import ConvertView
        from .views.edit import EditView

        specs = (
            ("extract", "Extract", ExtractView),
            ("combine", "Combine", CombineView),
            ("custom",  "Custom",  CustomView),
            ("convert", "Convert", ConvertView),
            ("edit",    "Edit",    EditView),
        )

        for tool_id, label, cls in specs:
            try:
                view = cls()
            except Exception:
                view = _make_placeholder(label)
            self._views[tool_id] = self._stack.addWidget(view)

    # ─── Tool-switch handler + animation ────────────────────────────────
    def _on_tool_changed(self, tool_id: str) -> None:
        """Sidebar emitted a new tool id → switch the stack and animate in."""
        if tool_id not in self._views:
            return  # unknown id — ignore rather than crash

        self._active_tool = tool_id
        self._settings.setValue(_SETTINGS_KEY_TOOL, tool_id)

        new_index = self._views[tool_id]
        if self._stack.currentIndex() == new_index:
            return

        self._stack.setCurrentIndex(new_index)
        self._animate_view_in(self._stack.currentWidget())

    def _animate_view_in(self, view: QWidget) -> None:
        """
        Fade + slide the view in over 250ms.

        Matches the `fadeIn` keyframes described in the design README:
          opacity 0 → 1,  translateY(4px) → 0,  easing = ease (≈ InOutQuad).

        Implementation notes:
          - We use QGraphicsOpacityEffect rather than `setWindowOpacity`,
            because windowOpacity only applies to top-level windows.
          - For the translate, we animate the widget's `pos` property. Since
            the widget is inside a QStackedWidget (which sizes/places pages
            itself), we snapshot the layout-chosen position and animate
            from (x, y + 4) → (x, y). This survives resize: each invocation
            re-reads the current layout position.
        """
        # Stop any in-flight animation so we don't stack effects.
        if self._anim_group is not None:
            self._anim_group.stop()
            self._anim_group = None

        # Opacity — attach a fresh effect each run. The effect becomes the
        # widget's child, so it's cleaned up with the widget.
        effect = QGraphicsOpacityEffect(view)
        effect.setOpacity(0.0)
        view.setGraphicsEffect(effect)

        opacity_anim = QPropertyAnimation(effect, b"opacity", self)
        opacity_anim.setDuration(250)
        opacity_anim.setStartValue(0.0)
        opacity_anim.setEndValue(1.0)
        opacity_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        # Position — 4px down → final layout position.
        final_pos = view.pos()
        start_pos = QPoint(final_pos.x(), final_pos.y() + 4)
        view.move(start_pos)

        pos_anim = QPropertyAnimation(view, b"pos", self)
        pos_anim.setDuration(250)
        pos_anim.setStartValue(start_pos)
        pos_anim.setEndValue(final_pos)
        pos_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)

        # Run both in parallel; keep a ref on self so they don't get GC'd.
        group = QParallelAnimationGroup(self)
        group.addAnimation(opacity_anim)
        group.addAnimation(pos_anim)

        # When finished, clear the graphics effect so we're not paying for
        # an offscreen composite on every paint after the animation.
        def _cleanup() -> None:
            # If the user has since switched again, a newer animation owns the
            # effect — don't touch it.
            if view.graphicsEffect() is effect:
                view.setGraphicsEffect(None)

        group.finished.connect(_cleanup)
        group.start()
        self._anim_group = group
