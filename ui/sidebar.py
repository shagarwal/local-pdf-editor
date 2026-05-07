"""
Folio left sidebar.

Direct port of `design_handoff_pdf_editor/src/sidebar.jsx` into PySide6.

Layout top-to-bottom:
    1. Brand row           — 26x26 gradient logo, "Folio" name, "PDF Workshop" tag,
                             a settings IconButton.
    2. Tools section       — 4 NavItem buttons (Extract / Combine / Custom / Convert).
    3. Recent files list   — scrollable list of (name, relative-time) rows.

The sidebar emits `tool_changed` when a NavItem is activated; the parent shell
listens and flips the main-content stack.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import fonts, icons, primitives, tokens


def _make_transparent(w: QWidget) -> None:
    """
    Suppress any system-level background painting on a plain QWidget
    container so the sidebar's dark fill (painted in Sidebar.paintEvent)
    shows through.

    When an app has any QSS stylesheet active, Qt's style engine takes
    over widget painting even for widgets without explicit rules, and
    plain QWidget containers end up drawing their palette Window colour
    (which on Windows is often the system window colour) on top of the
    parent's fill. `WA_NoSystemBackground` tells Qt "never paint any
    bg for this widget, under any circumstance", and `autoFillBackground
    =False` makes sure palette-based filling is also off.
    """
    w.setAutoFillBackground(False)
    w.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)


# ─── Tool catalogue ───────────────────────────────────────────────────────────
# Matches the TOOLS array in sidebar.jsx. Keeping description strings here even
# though we don't render them yet — makes it easy to add tooltips later.
TOOLS: tuple[tuple[str, str, str], ...] = (
    ("extract", "Extract Pages",  "extract"),
    ("combine", "Combine PDFs",   "combine"),
    ("custom",  "Custom Combine", "custom"),
    ("convert", "Convert to PDF", "convert"),
    ("edit",    "Edit PDF",       "edit"),
)


# ─── Brand/Avatar gradient widgets ────────────────────────────────────────────
# QSS can't express linear-gradient + a custom glyph precisely, so we drop to
# paintEvent for the rounded-square brand logo and the circular user avatar.

class _BrandLogo(QWidget):
    """26x26 rounded-square tile with a terracotta diagonal gradient and a
    centred 'ƒ' (U+0192) glyph. Matches `sbStyles.brandLogo` in sidebar.jsx.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(26, 26)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # Clip to a 7px rounded square so the gradient is crisply confined.
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 7, 7)
        p.setClipPath(path)

        # Diagonal gradient 145deg — approximated with a top-left → bottom-right
        # QLinearGradient (Qt doesn't have an angle-based ctor).
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor(tokens.ACCENT))
        grad.setColorAt(1.0, QColor(tokens.oklch_hex(0.48, 0.14, 30)))
        p.fillPath(path, QBrush(grad))

        # 'ƒ' glyph — U+0192 Latin small f with hook; rendered in accent-ink.
        p.setPen(QColor(tokens.ACCENT_INK))
        f = QFont(fonts.UI_FAMILY)
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.DemiBold)
        # Tighten letter-spacing a touch so the italic hook sits balanced.
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97)
        p.setFont(f)
        # Nudge baseline up a hair — the hook's descender otherwise sits low.
        p.drawText(self.rect().adjusted(0, -1, 0, -1),
                   Qt.AlignmentFlag.AlignCenter, "ƒ")
        p.end()


# ─── NavItem (single tool row in the Tools section) ───────────────────────────

class NavItem(QPushButton):
    """
    A single tool-switcher row in the sidebar.

    Styled via QSS for the base/hover/active fill + text colour. The 2px
    terracotta accent bar shown when active is painted manually in `paintEvent`
    — QSS can't reliably draw an inset vertical bar with the positioning the
    design calls for.
    """

    # Named colours used in both the stylesheet and the icon tint. Declared
    # once so they stay in sync.
    _TEXT_ACTIVE   = tokens.oklch_hex(0.98, 0.005, 80)   # near-white
    _TEXT_INACTIVE = tokens.SIDEBAR_INK

    def __init__(
        self,
        tool_id: str,
        label: str,
        icon_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tool_id = tool_id
        self._icon_name = icon_name
        self._active = False

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(False)  # we manage 'active' state manually
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.setText(label)
        self.setFont(primitives.ui_font(13, QFont.Weight.Normal))

        # Style via a Qt dynamic property "active" — the stylesheet is declared
        # once and Qt swaps the matched selector when the property changes.
        # This is substantially more reliable than rebuilding setStyleSheet on
        # every state change (which in our earlier approach was causing the
        # newly-active item to render mis-styled until the next repaint).
        self.setProperty("active", False)
        self.setStyleSheet(self._qss())
        self.setIconSize(QSize(16, 16))
        self._refresh_icon()

    def _qss(self) -> str:
        """Single stylesheet with active/inactive branches driven by the
        dynamic `active` property. The property is toggled in `set_active`
        and a polish pass re-applies the matching selector."""
        return f"""
            QPushButton {{
                background: transparent;
                color: {self._TEXT_INACTIVE};
                border: none;
                border-radius: 7px;
                padding: 7px 10px 7px 14px;
                text-align: left;
            }}
            QPushButton:hover {{ background: {tokens.WHITE_A_HOVER}; }}
            QPushButton[active="true"] {{
                background: {tokens.WHITE_A_ACTIVE};
                color: {self._TEXT_ACTIVE};
            }}
            QPushButton[active="true"]:hover {{
                background: {tokens.WHITE_A_ACTIVE};
            }}
        """

    def _refresh_icon(self) -> None:
        color = self._TEXT_ACTIVE if self._active else self._TEXT_INACTIVE
        self.setIcon(icons.icon(self._icon_name, color, size=16))

    def tool_id(self) -> str:
        return self._tool_id

    def set_active(self, active: bool) -> None:
        if active == self._active:
            return
        self._active = active
        # Flip the dynamic property and force Qt to re-evaluate which selector
        # branch applies. Without the unpolish/polish dance, Qt may leave the
        # widget in its previous visual state until the next full style pass.
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self._refresh_icon()
        self.update()

    def is_active(self) -> bool:
        return self._active

    # The active accent bar is intentionally NOT drawn here. The design pins it
    # at x=0 of the sidebar (outside the NavItem's own rect, via absolute
    # positioning with left:-12 in the JSX). In Qt, a child widget's painter
    # is clipped to its own rect — so drawing it from the Sidebar itself is
    # the only way to land it against the sidebar's leading edge. See
    # Sidebar.paintEvent below.


# ─── Sidebar (public) ─────────────────────────────────────────────────────────

class Sidebar(QWidget):
    """
    Fixed-width (240px) left sidebar: brand row + Tools section.

    Emits `tool_changed(str)` when a NavItem is clicked. The parent MainWindow
    wires this to the QStackedWidget to swap views.
    """

    tool_changed = Signal(str)

    def __init__(
        self,
        active_tool: str = "extract",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._active_tool = active_tool
        self._nav_items: list[NavItem] = []

        self.setFixedWidth(tokens.SIDEBAR_W)
        self.setObjectName("Sidebar")

        # Paint the sidebar background directly in paintEvent (see below).
        # We deliberately avoid both QSS `background:` and palette+autoFill
        # for the fill: when any QSS stylesheet is present anywhere in the
        # app, Qt's style engine takes over background rendering for styled
        # widgets and the palette's Window colour + autoFillBackground are
        # silently ignored. Direct painting is unconditional.
        #
        # We DO still set the palette Window colour so descendants that
        # enable autoFillBackground themselves (or inherit the palette via
        # Qt's palette propagation) get a dark fill rather than the default
        # system window colour.
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(tokens.SIDEBAR))
        self.setPalette(pal)

        # Root vertical layout — no padding; each child section controls its own.
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_brand())
        root.addSpacing(6)
        root.addWidget(self._build_tools_label())
        root.addWidget(self._build_tools_section())
        # Tools section sits at the top; remaining vertical space is empty.
        root.addStretch(1)

        # Apply the initial active state.
        self.set_active(active_tool)

    # ─── Section builders ────────────────────────────────────────────────
    def _build_brand(self) -> QWidget:
        """Brand row: gradient logo + name/plan stack + settings IconButton."""
        w = QWidget(self)
        _make_transparent(w)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(20, 18, 14, 14)  # padding 18/20/14 per spec
        lay.setSpacing(10)

        # Logo — explicitly vertical-centred so it aligns with the text column
        # even if the text column's natural height differs from 26 px.
        lay.addWidget(_BrandLogo(w), 0, Qt.AlignmentFlag.AlignVCenter)

        # Name/plan stack — wrapped in a QWidget so we can size and align it
        # cleanly against the logo. A bare QVBoxLayout expands to the row's
        # height, which pushes the labels apart; a fixed-height wrapper keeps
        # the whole block the same height as the logo and centres it.
        text_wrap = QWidget(w)
        _make_transparent(text_wrap)
        text_col = QVBoxLayout(text_wrap)
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(0)  # labels control their own leading

        name = QLabel("Folio", text_wrap)
        name.setFont(primitives.ui_font(14, QFont.Weight.DemiBold))
        name.setStyleSheet(
            f"color: {tokens.oklch_hex(0.96, 0.005, 80)}; background: transparent;"
        )
        name.setContentsMargins(0, 0, 0, 0)
        text_col.addWidget(name)

        plan = QLabel("PDF WORKSHOP", text_wrap)
        plan_font = primitives.ui_font(10, QFont.Weight.Normal)
        plan_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)  # ~0.04em
        plan.setFont(plan_font)
        plan.setStyleSheet(
            f"color: {tokens.SIDEBAR_MUTE}; background: transparent;"
        )
        plan.setContentsMargins(0, 0, 0, 0)
        text_col.addWidget(plan)

        lay.addWidget(text_wrap, 1, Qt.AlignmentFlag.AlignVCenter)

        # Settings IconButton (inherits IconButton's inbuilt dark-on-light tint
        # — but it's on a dark surface here, so we override via a targeted QSS).
        settings_btn = primitives.IconButton("settings", tooltip="Settings",
                                             size=26, icon_px=15)
        settings_btn.setStyleSheet(
            f"""
            QPushButton {{
                border: none;
                border-radius: {tokens.RADIUS_SM}px;
                background: transparent;
            }}
            QPushButton:hover {{ background: {tokens.WHITE_A_HOVER}; }}
            """
        )
        # Re-tint the icon for the dark surface.
        settings_btn.setIcon(icons.icon("settings", tokens.SIDEBAR_MUTE, size=15))
        lay.addWidget(settings_btn)

        return w

    def _build_section_label(self, text: str) -> QLabel:
        """An uppercase caption at `padding: 14/10/6/10`. Shared by Tools/Recent."""
        lbl = QLabel(text.upper(), self)
        f = primitives.ui_font(10, QFont.Weight.Medium)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106)  # 0.06em
        lbl.setFont(f)
        lbl.setStyleSheet(
            f"color: {tokens.SIDEBAR_MUTE}; background: transparent;"
            f"padding: 14px 22px 6px 22px;"
        )
        return lbl

    def _build_tools_label(self) -> QLabel:
        return self._build_section_label("Tools")

    def _build_tools_section(self) -> QWidget:
        """Vertical list of NavItem rows, 4px gaps, 12px horizontal padding."""
        w = QWidget(self)
        _make_transparent(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 0, 12, 6)  # design: padding 6/12
        lay.setSpacing(2)

        for tool_id, label, icon_name in TOOLS:
            item = NavItem(tool_id, label, icon_name, w)
            item.clicked.connect(lambda _=False, tid=tool_id: self._on_nav_clicked(tid))
            self._nav_items.append(item)
            lay.addWidget(item)
        return w

    # ─── Nav-item wiring / state ─────────────────────────────────────────
    def _on_nav_clicked(self, tool_id: str) -> None:
        """Handle a NavItem click: update visual + emit signal."""
        if tool_id == self._active_tool:
            return
        self.set_active(tool_id)
        self.tool_changed.emit(tool_id)

    def set_active(self, tool_id: str) -> None:
        """Imperatively set the active tool — used on startup to restore
        persisted selection, and by `_on_nav_clicked` to update the UI.
        """
        self._active_tool = tool_id
        for item in self._nav_items:
            item.set_active(item.tool_id() == tool_id)
        # Repaint so the accent bar moves to the new row.
        self.update()

    def active_tool(self) -> str:
        return self._active_tool

    # ─── Background + accent bar painting ───────────────────────────────
    def paintEvent(self, event: QPaintEvent) -> None:
        """
        Paint the sidebar's own fill (dark), a faint right-edge rule, and
        the 2px terracotta accent bar against the active NavItem.

        The bar is pinned at `x=0` of the sidebar — matching the JSX's
        `absolute; left: -12` intent — which is why it can't live inside
        the NavItem's own paintEvent (a child widget's painter is clipped
        to its own rect).
        """
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1. Dark fill for the whole sidebar.
        p.fillRect(self.rect(), QColor(tokens.SIDEBAR))

        # 2. 1px faint right-edge rule (rgba(0,0,0,0.2)).
        rule = QColor(0, 0, 0, int(0.20 * 255))
        p.fillRect(self.width() - 1, 0, 1, self.height(), rule)

        # 3. Accent bar over the active nav item, if any.
        active = next((i for i in self._nav_items if i.is_active()), None)
        if active is not None:
            top_left = active.mapTo(self, active.rect().topLeft())
            y = top_left.y() + 6
            h = max(0, active.height() - 12)
            p.setBrush(QColor(tokens.ACCENT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(0, y, 2, h, 1, 1)

        p.end()
