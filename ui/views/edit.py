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

from pathlib import Path

import fitz
from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

# Import SCENE_DPI from the backend so the canvas DPI matches the constant the
# backend uses to interpret edit coordinates when saving (Phase 10). Hard-coding
# 144 in two places would be a recipe for silent miscalibration.
from backend.pdf_edit import SCENE_DPI

from .. import tokens
from ..primitives import Button, ui_font
from ..toast import show_toast


# ── Bundled-font resolution ─────────────────────────────────────────────────
#
# The Phase-1 backend's text branch needs `font_name` (the internal name
# PyMuPDF registers the font under) and `font_path` (the actual .ttf/.otf
# file on disk). The serialised text dicts only carry `font_family` — the
# user-facing label — so we have to resolve that to a (name, path) pair at
# save time. The map is keyed by the family strings exposed in the Text
# tool's Font combo box; values point at the bundled fonts shipped under
# `resources/fonts/`.
#
# Paths are ABSOLUTE, resolved via the same PyInstaller-aware base-dir logic
# `ui.fonts` uses for Qt font registration. An earlier version stored
# repo-relative paths resolved against the process working directory at save
# time — that broke saving with a "font not found" error whenever the app
# wasn't launched from the repo root (in particular the frozen .exe, whose
# bundled fonts live under sys._MEIPASS, not the CWD).
from ..fonts import _resource_base

_FONT_DIR = _resource_base() / "resources" / "fonts"
_FONT_FILE_MAP = {
    "Inter":            ("Inter",            str(_FONT_DIR / "Inter-Variable.ttf")),
    "Instrument Serif": ("Instrument Serif", str(_FONT_DIR / "InstrumentSerif-Regular.ttf")),
    "JetBrains Mono":   ("JetBrains Mono",   str(_FONT_DIR / "JetBrainsMono-Variable.ttf")),
}


# ── Local helpers ────────────────────────────────────────────────────────────
#
# Folio's design system (ui.primitives) doesn't ship a checkable Button, but
# the tool palette's 5 toggle buttons NEED a visible :checked state so the user
# can tell which tool is currently active. We chose to subclass Button here
# (over per-instance setStyleSheet appends) because it keeps the construction
# call sites simple — every tool button is just `_ToolToggleButton("Select")`
# and the visual contract lives in one place. Inactive = ghost variant; active
# (checked) = INK_2 background with PAPER text, mirroring how primary/secondary
# buttons reverse-tint when emphasised in the rest of the design system.
class _ToolToggleButton(Button):
    """Checkable Button used for the right-rail tool toggles.

    Extends `primitives.Button` (ghost variant) with a `:checked` rule so the
    active tool button is visibly distinguished from the inactive ones —
    primitives.Button on its own has no checked-state styling.
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, variant="ghost", size="md", parent=parent)
        self.setCheckable(True)
        # Append a :checked rule to whatever the ghost variant set up. Using
        # setStyleSheet REPLACES the existing sheet, so we read it back and
        # add the extra rule rather than clobber the variant styling.
        existing = self.styleSheet()
        self.setStyleSheet(
            existing
            + f"""
            QPushButton:checked {{
                background: {tokens.INK_2};
                color: {tokens.PAPER};
                border: 1px solid {tokens.INK_2};
            }}
            QPushButton:checked:hover {{
                background: {tokens.INK};
                border-color: {tokens.INK};
            }}
            """
        )


def _form_label(text: str, parent: QWidget | None = None) -> QLabel:
    """Small ink-3 form-field label, matching the style used in extract.py
    helper rows (e.g. the helper text under the Selection pattern input).

    Used by the property panels (Font / Size / Colour / Width / etc.) so the
    labels are visually consistent with the rest of Folio's chrome — plain
    QLabels would render as 9pt system text against the paper rail and read
    as visual noise."""
    lbl = QLabel(text, parent)
    lbl.setFont(ui_font(12, QFont.Weight.Medium))
    lbl.setStyleSheet(f"color: {tokens.INK_3};")
    return lbl


# ── Combo / spinbox styling helpers ──────────────────────────────────────────
#
# The default Qt styling for QComboBox + QSpinBox renders the popup items as
# light grey on light grey against Folio's PAPER background — basically
# unreadable. We apply a stylesheet that pins the colours to our design
# tokens so the dropdown items look like the rest of the chrome.
#
# Kept as free helpers (not on a panel base class) because they're the only
# stylesheet plumbing in this file and inheriting just to share two helpers
# would be heavier than the two-line apply pattern at each call site.
def _style_combo(combo: QComboBox) -> None:
    """Apply readable colours to a QComboBox AND its dropdown popup."""
    # Both the combo itself AND its QAbstractItemView popup need styling —
    # the popup inherits the application palette by default, which on
    # PAPER renders dark-on-dark. Selection-* rules keep the highlighted
    # item legible while the user is hovering through choices.
    combo.setStyleSheet(f"""
        QComboBox {{
            background: {tokens.PAPER};
            color: {tokens.INK};
            border: 1px solid {tokens.RULE};
            border-radius: 6px;
            padding: 4px 8px;
        }}
        QComboBox:hover {{ border-color: {tokens.RULE_2}; }}
        QComboBox QAbstractItemView {{
            background: {tokens.PAPER};
            color: {tokens.INK};
            selection-background-color: {tokens.PAPER_3};
            selection-color: {tokens.INK};
            border: 1px solid {tokens.RULE};
            padding: 4px;
        }}
    """)


def _style_spinbox(sb) -> None:
    """Apply readable colours to a QSpinBox or QDoubleSpinBox.

    Same parameter-typed-as-Any pattern as similar styling helpers elsewhere
    in the codebase — typing it as `QSpinBox` would reject `QDoubleSpinBox`
    even though the styling is identical, and the inheritance hierarchy
    (`QAbstractSpinBox`) isn't useful here since we don't import it.
    """
    # Up/down arrow buttons inherit the system style — we leave them alone
    # because Qt restyles the buttons when we override the field, and a
    # half-styled spinner looks worse than the default one.
    sb.setStyleSheet(f"""
        QAbstractSpinBox {{
            background: {tokens.PAPER};
            color: {tokens.INK};
            border: 1px solid {tokens.RULE};
            border-radius: 6px;
            padding: 4px 8px;
        }}
        QAbstractSpinBox:hover {{ border-color: {tokens.RULE_2}; }}
    """)


# Curated font list for the Text tool's properties panel. This is also the
# authoritative list the backend serialisation will reference in Phase 9/10
# (each TextBoxItem's font_family is round-tripped on save). Keeping it as a
# module-level constant means a future "bundle more fonts" task only has one
# place to update.
#
# Phase 4 ships only the three families currently bundled under
# resources/fonts/: Inter, Instrument Serif, JetBrains Mono. The original
# plan also listed the TeX Gyre triple, but the bundled-fonts task (0.3) was
# skipped — Qt will fall back gracefully if the user picks an unmatched name,
# but listing names we don't actually ship would be misleading.
EDIT_FONTS = [
    "Inter",
    "Instrument Serif",
    "JetBrains Mono",
]


class _TextPropertiesPanel(QWidget):
    """Right-rail panel shown when exactly one TextBoxItem is selected.

    Three controls — font family (dropdown), size (spinbox 8..96), colour
    (button → QColorDialog). Each change is wrapped in a StylePropCmd
    pushed onto the EditView's undo stack so it can be reversed with
    Ctrl+Z.
    """

    def __init__(self, owner, item, parent=None):
        super().__init__(parent)
        self._owner = owner
        self._item = item

        lay = QVBoxLayout(self)
        # Top margin only — the panel sits below the tool buttons inside the
        # palette, and a 12px gap separates it visually from them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Font family ---------------------------------------------------------
        lay.addWidget(_form_label("Font", self))
        self._family = QComboBox(self)
        _style_combo(self._family)
        self._family.addItems(EDIT_FONTS)
        # If the item's family isn't in EDIT_FONTS (e.g. loaded from disk in
        # a future phase with a now-removed font), setCurrentText silently
        # leaves the combobox unchanged — that's fine, the user can pick a
        # new family and the item will update accordingly.
        self._family.setCurrentText(item.font_family())
        self._family.currentTextChanged.connect(self._on_family_changed)
        lay.addWidget(self._family)

        # Size (pt) -----------------------------------------------------------
        lay.addWidget(_form_label("Size", self))
        self._size = QSpinBox(self)
        _style_spinbox(self._size)
        self._size.setRange(8, 96)
        self._size.setValue(int(item.font_size_pt()))
        self._size.valueChanged.connect(self._on_size_changed)
        lay.addWidget(self._size)

        # Colour --------------------------------------------------------------
        self._color_btn = Button("Colour…", variant="secondary", size="sm", parent=self)
        self._color_btn.clicked.connect(self._pick_color)
        lay.addWidget(self._color_btn)

        # Trailing stretch keeps controls packed at the top of the panel,
        # matching the visual layout of the tool buttons above.
        lay.addStretch(1)

    # ── Style-change handlers (Phase 8) ──────────────────────────────────────
    # Each one captures the item's current value, pushes a StylePropCmd onto
    # the undo stack (which calls the setter with the new value), and lets
    # the command's do/undo replay the mutation as needed.
    def _on_family_changed(self, new_family: str) -> None:
        old = self._item.font_family()
        if new_family == old:
            return
        # Remember as the sticky default so the next created box inherits it.
        self._owner._text_family = new_family
        from .edit_commands import StylePropCmd

        page = self._owner._page_of(self._item)
        if page is None:
            # Defensive — an untracked item shouldn't surface in a panel,
            # but if one slips through, fall back to a direct setter call
            # so the user's input isn't silently dropped.
            self._item.set_font_family(new_family)
            return
        self._owner.push(
            StylePropCmd(
                self._owner, page, self._item,
                self._item.set_font_family, old, new_family,
            )
        )

    def _on_size_changed(self, v: int) -> None:
        old = self._item.font_size_pt()
        new = float(v)
        if new == old:
            return
        # Remember as the sticky default so the next created box inherits it.
        self._owner._text_size_pt = new
        from .edit_commands import StylePropCmd

        page = self._owner._page_of(self._item)
        if page is None:
            self._item.set_font_size_pt(new)
            return
        self._owner.push(
            StylePropCmd(
                self._owner, page, self._item,
                self._item.set_font_size_pt, old, new,
            )
        )

    def _pick_color(self) -> None:
        # QColorDialog.getColor blocks until the user picks or cancels. An
        # invalid QColor (cancel pressed) leaves the item's colour unchanged.
        c = QColorDialog.getColor(self._item.color(), self, "Text colour")
        if not c.isValid():
            return
        old = self._item.color()
        # Compare RGBA so a pick of the same colour doesn't add a no-op
        # entry to the undo stack.
        if c.rgba() == old.rgba():
            return
        # Remember as the sticky default so the next created box inherits it.
        self._owner._text_color = QColor(c)
        from .edit_commands import StylePropCmd

        page = self._owner._page_of(self._item)
        if page is None:
            self._item.set_color(c)
            return
        self._owner.push(
            StylePropCmd(
                self._owner, page, self._item,
                self._item.set_color, QColor(old), QColor(c),
            )
        )


class _PenPropertiesPanel(QWidget):
    """Right-rail panel shown when the Pen tool is the active tool.

    Two controls — colour (button → QColorDialog) and stroke width
    (spinbox 1..20). Unlike the text panel, this panel doesn't bind to a
    single selected item — pen settings are tool-level state on the
    EditView (`_pen_color`, `_pen_width`), applied to the next stroke the
    user draws. Mutating an existing stroke's colour/width is a Phase-8
    selection-driven operation, not part of this panel.
    """

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        # `owner` is the EditView — we mutate `_pen_color` / `_pen_width`
        # directly on it, so the next StrokeItem the canvas creates picks
        # up the new settings. No signals needed.
        self._owner = owner

        lay = QVBoxLayout(self)
        # Same top-margin / spacing as _TextPropertiesPanel for visual
        # consistency between tool panels.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Colour --------------------------------------------------------------
        self._color_btn = Button("Colour…", variant="secondary", size="sm", parent=self)
        self._color_btn.clicked.connect(self._pick_color)
        lay.addWidget(self._color_btn)

        # Width (pt) ----------------------------------------------------------
        lay.addWidget(_form_label("Width (pt)", self))
        self._width = QSpinBox(self)
        _style_spinbox(self._width)
        self._width.setRange(1, 20)
        # Cast float → int for the spinbox; `_pen_width` is stored as float
        # so future fractional-width UI (slider) won't need a schema change.
        self._width.setValue(int(owner._pen_width))
        self._width.valueChanged.connect(self._on_width_changed)
        lay.addWidget(self._width)

        # Trailing stretch keeps controls packed at the top of the panel.
        lay.addStretch(1)

    def _pick_color(self) -> None:
        # Seed the dialog with the current pen colour so the user sees
        # where they're starting from. Cancel (invalid QColor) is a no-op.
        c = QColorDialog.getColor(QColor(self._owner._pen_color), self, "Pen colour")
        if c.isValid():
            self._owner._pen_color = QColor(c)

    def _on_width_changed(self, v: int) -> None:
        # Widen int → float here; matches the float storage on EditView.
        self._owner._pen_width = float(v)


# Display-name → internal-id mapping for the Shapes menu / combo. Kept as a
# module-level constant so the menu builder, the combo population, and any
# future serialisation use the same source of truth. Order = display order.
_SHAPE_CHOICES: list[tuple[str, str]] = [
    ("Rectangle", "rectangle"),
    ("Ellipse", "ellipse"),
    ("Rounded rectangle", "rounded_rect"),
    ("Line", "line"),
    ("Arrow", "arrow"),
    ("Triangle", "triangle"),
    ("Star", "star"),
]


class _ShapesPropertiesPanel(QWidget):
    """Right-rail panel shown when the Shapes tool is the active tool.

    Four controls:
    - Shape combo box — mirrors the menu attached to the Shapes button so
      either entry point updates `_active_shape`. Changing the combo
      mid-drag is effectively a no-op for the in-progress shape (the
      anchor + kind were committed at mousePress in `_Canvas`); the next
      drag will use the new shape.
    - Stroke colour button → QColorDialog. Updates `_shape_stroke` on the
      EditView, which the canvas reads when finalising a shape.
    - Fill colour button + "No fill" checkbox. The checkbox toggles
      `_shape_fill` between None and a real QColor; the colour button
      mutates the QColor when one is set. Disabling fill leaves the last
      chosen colour intact internally so re-checking restores it.
    - Stroke width spinbox (1.0..20.0pt, 0.5 step). QDoubleSpinBox so the
      Phase-9 serialisation can round-trip fractional widths without a
      schema change.

    Like `_PenPropertiesPanel` this is tool-level state on the EditView,
    not a per-item binding. Mutating an existing shape's properties is a
    Phase-8 selection-driven operation, not part of this panel.
    """

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        # `owner` is the EditView — we mutate its `_active_shape`,
        # `_shape_stroke`, `_shape_fill`, `_shape_stroke_width` directly so
        # the canvas's mouse handlers pick up the new values on the next
        # drag. No signals needed.
        self._owner = owner

        lay = QVBoxLayout(self)
        # Same top-margin / spacing as the other tool panels for visual
        # consistency between them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Shape ---------------------------------------------------------------
        lay.addWidget(_form_label("Shape", self))
        self._shape_combo = QComboBox(self)
        _style_combo(self._shape_combo)
        for label, sid in _SHAPE_CHOICES:
            self._shape_combo.addItem(label, sid)
        # Pre-select the current active shape. findData returns -1 if the
        # id isn't in the list (shouldn't happen, but defensive); we leave
        # the combo at index 0 in that case.
        idx = self._shape_combo.findData(owner._active_shape)
        if idx >= 0:
            self._shape_combo.setCurrentIndex(idx)
        self._shape_combo.currentIndexChanged.connect(self._on_shape_combo_changed)
        lay.addWidget(self._shape_combo)

        # Stroke colour -------------------------------------------------------
        self._stroke_btn = Button("Stroke colour…", variant="secondary", size="sm", parent=self)
        self._stroke_btn.clicked.connect(self._pick_stroke_color)
        lay.addWidget(self._stroke_btn)

        # Fill colour + "no fill" toggle --------------------------------------
        self._fill_btn = Button("Fill colour…", variant="secondary", size="sm", parent=self)
        self._fill_btn.clicked.connect(self._pick_fill_color)
        lay.addWidget(self._fill_btn)
        # "No fill" checkbox — checked = unfilled (matches the stored None).
        # Pre-state from the owner so a tool-switch doesn't visually reset.
        self._no_fill = QCheckBox("No fill", self)
        self._no_fill.setChecked(owner._shape_fill is None)
        self._no_fill.toggled.connect(self._on_no_fill_toggled)
        lay.addWidget(self._no_fill)
        # Disable the Fill colour button when "No fill" is checked — picking
        # a colour while fill is suppressed is confusing UX (the choice
        # would silently not show until they unchecked the box).
        self._fill_btn.setEnabled(not self._no_fill.isChecked())

        # Stroke width (pt) ---------------------------------------------------
        lay.addWidget(_form_label("Stroke width (pt)", self))
        self._width = QDoubleSpinBox(self)
        _style_spinbox(self._width)
        self._width.setRange(1.0, 20.0)
        self._width.setSingleStep(0.5)
        self._width.setDecimals(1)
        self._width.setValue(float(owner._shape_stroke_width))
        self._width.valueChanged.connect(self._on_width_changed)
        lay.addWidget(self._width)

        # Trailing stretch keeps controls packed at the top of the panel.
        lay.addStretch(1)

    # ── Combo / colour / width handlers ──────────────────────────────────────
    def _on_shape_combo_changed(self, _index: int) -> None:
        # currentData() returns the second tuple element from _SHAPE_CHOICES.
        # Update the owning view; the menu's checked-state is also kept in
        # sync via `EditView._set_active_shape` when this is invoked from
        # there, so we route through that single setter.
        sid = self._shape_combo.currentData()
        if sid is not None:
            self._owner._set_active_shape(sid, source="combo")

    def sync_to_active_shape(self) -> None:
        """Called by `EditView._set_active_shape` when the menu changes
        the active shape, so the combo box doesn't get stuck on the old
        value while the menu shows the new one."""
        idx = self._shape_combo.findData(self._owner._active_shape)
        if idx >= 0 and idx != self._shape_combo.currentIndex():
            # Block the signal so we don't loop back into _set_active_shape.
            blocker = self._shape_combo.blockSignals(True)
            try:
                self._shape_combo.setCurrentIndex(idx)
            finally:
                self._shape_combo.blockSignals(blocker)

    def _pick_stroke_color(self) -> None:
        c = QColorDialog.getColor(
            QColor(self._owner._shape_stroke), self, "Stroke colour"
        )
        if c.isValid():
            self._owner._shape_stroke = QColor(c)

    def _pick_fill_color(self) -> None:
        # Seed with the existing fill (or black if currently None) so the
        # dialog doesn't open on whatever last colour QColorDialog
        # remembered globally.
        seed = (
            QColor(self._owner._shape_fill)
            if self._owner._shape_fill is not None
            else QColor("#ffffff")
        )
        c = QColorDialog.getColor(seed, self, "Fill colour")
        if c.isValid():
            self._owner._shape_fill = QColor(c)
            # Picking a colour implicitly turns "no fill" off — feels more
            # natural than silently storing a colour that won't be used.
            if self._no_fill.isChecked():
                self._no_fill.setChecked(False)

    def _on_no_fill_toggled(self, checked: bool) -> None:
        # checked = True → suppress fill (None).
        # checked = False → restore a fill colour. We default to black if
        # there's no existing colour to restore (e.g. user has never picked
        # one). The button is enabled/disabled in tandem.
        if checked:
            self._owner._shape_fill = None
        else:
            if self._owner._shape_fill is None:
                self._owner._shape_fill = QColor("#ffffff")
        self._fill_btn.setEnabled(not checked)

    def _on_width_changed(self, v: float) -> None:
        # QDoubleSpinBox already emits float; storing as float keeps the
        # type stable across the codebase.
        self._owner._shape_stroke_width = float(v)


class _ImageToolPanel(QWidget):
    """Right-rail panel shown when the Image tool is active and no image is
    currently selected.

    A single "Choose image…" button — the entry point for adding a new
    image to the current page. The button delegates to
    `EditView._add_image_clicked` which handles the file dialog, byte read,
    placement, and selection. Once an image exists and is selected, the
    props panel swaps to `_ImagePropertiesPanel` (Replace + rotation), so
    this panel is short-lived: typically visible only between picking the
    Image tool and successfully adding the first image.
    """

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self._owner = owner

        lay = QVBoxLayout(self)
        # Same top-margin / spacing as the other tool panels for visual
        # consistency between them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Choose image button — opens the file dialog. The owner method
        # already gates on `_source_path is None`, so clicking with no PDF
        # open is a no-op (matches Phase 4's empty-PDF guard for text).
        self._choose_btn = Button("Choose image…", variant="secondary", size="sm", parent=self)
        self._choose_btn.clicked.connect(owner._add_image_clicked)
        lay.addWidget(self._choose_btn)

        # Trailing stretch keeps the button packed at the top of the panel.
        lay.addStretch(1)


class _ImagePropertiesPanel(QWidget):
    """Right-rail panel shown when exactly one ImageItem is selected.

    Two controls:
    - Rotation spinbox (0..359, integer degrees). Bound to the item's
      `set_rotation_deg`. Read at construction-time from the item's
      current rotation; we don't subscribe to live changes because the
      drag-rotation handle (in ImageItem) is the only other source of
      rotation mutation, and the panel is rebuilt on selection change
      anyway. Phase-8 may add a `rotation_changed` signal for two-way
      live sync if it's needed for undo/redo polish.
    - "Replace image…" button — opens the same file dialog as the
      tool-panel "Choose image…" button, but mutates the currently
      selected ImageItem instead of creating a new one. Implemented by
      `EditView._replace_selected_image`.
    """

    def __init__(self, owner, item, parent=None):
        super().__init__(parent)
        self._owner = owner
        self._item = item

        lay = QVBoxLayout(self)
        # Same top-margin / spacing as the other tool panels for visual
        # consistency between them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        # Replace image button --------------------------------------------
        self._replace_btn = Button("Replace image…", variant="secondary", size="sm", parent=self)
        self._replace_btn.clicked.connect(self._on_replace_clicked)
        lay.addWidget(self._replace_btn)

        # Rotation spinbox -------------------------------------------------
        lay.addWidget(_form_label("Rotation (deg)", self))
        self._rotation = QSpinBox(self)
        _style_spinbox(self._rotation)
        # 0..359 inclusive; wrapping makes the spinbox feel circular (359
        # → 0 with one up-press), matching the user's mental model of an
        # angular value.
        self._rotation.setRange(0, 359)
        self._rotation.setWrapping(True)
        # Round float rotation → int for display. The float storage on the
        # item handles fractional drag angles; the spinbox is for coarse
        # nudging only.
        self._rotation.setValue(int(round(item.rotation_deg())) % 360)
        self._rotation.valueChanged.connect(self._on_rotation_changed)
        lay.addWidget(self._rotation)

        # Trailing stretch keeps controls packed at the top of the panel.
        lay.addStretch(1)

    # ── Rotation handler (Phase 8) ───────────────────────────────────────────
    def _on_rotation_changed(self, v: int) -> None:
        # Compare against the current item rotation to suppress no-op
        # commands. The spinbox can fire valueChanged at construction
        # time (we set its value above), and we don't want that to land
        # on the undo stack.
        old = float(self._item.rotation_deg()) % 360
        new = float(v) % 360
        if new == old:
            return
        from .edit_commands import StylePropCmd

        page = self._owner._page_of(self._item)
        if page is None:
            self._item.set_rotation_deg(new)
            return
        self._owner.push(
            StylePropCmd(
                self._owner, page, self._item,
                self._item.set_rotation_deg, old, new,
            )
        )

    def _on_replace_clicked(self) -> None:
        # Delegated to the owning view so the file-dialog logic + format
        # validation lives in one place rather than being duplicated across
        # this panel and `_add_image_clicked`.
        self._owner._replace_selected_image(self._item)


class _SignatureToolPanel(QWidget):
    """Right-rail panel shown when the Signature tool is active.

    Two entry points — "Draw signature…" and "Type signature…" — both open
    the SignatureDialog on the corresponding tab. The dialog renders the
    result to a transparent PNG which `EditView._insert_signature` places on
    the page as an ImageItem, so a signature immediately inherits the full
    move / resize / rotate / undo / save machinery images already have.
    """

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self._owner = owner

        lay = QVBoxLayout(self)
        # Same top-margin / spacing as the other tool panels for visual
        # consistency between them.
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)

        draw_btn = Button("Draw signature…", variant="secondary", size="sm", parent=self)
        draw_btn.clicked.connect(lambda: owner._insert_signature("draw"))
        lay.addWidget(draw_btn)

        type_btn = Button("Type signature…", variant="secondary", size="sm", parent=self)
        type_btn.clicked.connect(lambda: owner._insert_signature("type"))
        lay.addWidget(type_btn)

        hint = _form_label("Signatures are placed on the page and\ncan be moved, resized, and rotated.", self)
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # Trailing stretch keeps controls packed at the top of the panel.
        lay.addStretch(1)


class _Canvas(QGraphicsView):
    """QGraphicsView subclass that distinguishes "clicked empty area" from
    "clicked an existing item", and hosts the Pen-tool drag gesture.

    The text tool needs the former to spawn a new TextBoxItem at the click
    point, but should never spawn a box on top of an existing item (the user
    is selecting/dragging that item, not creating a new one). We emit
    `canvas_clicked` only when the click hits empty area — defined as
    nothing-at-all OR the background pixmap (which lives at zValue -1000,
    well below the -500 cutoff).

    The keyPressEvent override (Task 4.3) routes typed characters into the
    currently-selected TextBoxItem. We implement it on the view rather than
    on the item itself because QGraphicsItem subclasses don't receive key
    events unless they have keyboard focus, and giving a graphics item
    focus inside a QGraphicsScene is fiddly — easier to have the view
    capture all keys and dispatch.

    Pen tool (Task 5.2): mouse-press starts a stroke, mouse-move accumulates
    points and shows a live `StrokeItem` preview, mouse-release finalises
    into a real `StrokeItem`. The view holds a reference to its owning
    `EditView` so the handlers can read the active tool + pen colour/width
    without having to be wired up via signals.
    """

    canvas_clicked = Signal(QPointF)

    def __init__(self, scene, view_parent):
        super().__init__(scene, view_parent)
        # Stash the owning EditView so mouse handlers can read the active
        # tool and pen settings. Using a parent reference (rather than
        # signals) keeps the per-mouse-move hot path allocation-free.
        self._owner = view_parent
        # Without StrongFocus the view's setFocus() call after creating a
        # new TextBoxItem is a no-op — keyboard focus stays on whichever
        # toolbar/palette button the user clicked last and our keyPressEvent
        # never fires, so typing into a fresh text box silently does
        # nothing.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # In-progress stroke state. Empty list = not currently drawing.
        # `_stroke_preview` is the live StrokeItem rendered on every
        # mouseMove; replaced wholesale on each refresh, then removed on
        # release before adding the final stroke.
        self._stroke_pts: list[QPointF] = []
        self._stroke_preview = None
        # In-progress shape-drag state (Task 6.2). `_shape_anchor` holds the
        # mouse-press scene point (the rect's first corner). `_shape_preview`
        # is the live ShapeItem swapped in on every mouse-move so the user
        # sees the shape grow under their cursor. Both are cleared on release
        # (or if the drag is below the 5×5 minimum size and discarded).
        self._shape_anchor: QPointF | None = None
        self._shape_preview = None

    def mousePressEvent(self, e):
        # Translate the viewport-space click into scene coords, then probe
        # what (if anything) is under it. self.transform() gives Qt the
        # current view transform so hit-testing works at any zoom level.
        scene_pt = self.mapToScene(e.pos())

        # Pen tool takes precedence — start a stroke regardless of what's
        # under the cursor. The user is drawing, not selecting, so we don't
        # forward to the scene's default press handling (which would start
        # moving any item that happens to be under the press).
        if self._owner._active_tool == "pen":
            self._stroke_pts = [scene_pt]
            return

        # Shapes tool — anchor the first corner at the press point and
        # return without forwarding to the base class. Same rationale as
        # pen above: we're starting a draw gesture, not a selection drag,
        # so we don't want any item under the cursor to start moving.
        # The anchor is the raw press point (NOT normalised) — line and
        # arrow rely on direction (top-left vs bottom-right of the dragged
        # rect) to point the arrow head the way the user dragged.
        if self._owner._active_tool == "shapes":
            self._shape_anchor = scene_pt
            return

        item = self.scene().itemAt(scene_pt, self.transform())
        # zValue() < -500 → background pixmap (set to -1000 in
        # _render_current_page). Treat it as "empty area".
        on_background = item is None or item.zValue() < -500
        if on_background:
            # Text mode: empty-area click creates a new text box. The
            # _on_canvas_clicked handler does the spawn — we early-return
            # here because the base class's default press handling would
            # otherwise also try to clear the selection (no-op in this
            # case, but the explicit return keeps the flow obvious).
            if self._owner._active_tool == "text":
                self.canvas_clicked.emit(scene_pt)
                return
            # Select mode: clicking empty space should drop any prior
            # selection so the props panel returns to its tool-default
            # state. Without this, an item stayed selected forever once
            # picked, even after the user obviously moved on.
            if self._owner._active_tool == "select":
                self.scene().clearSelection()
                # Fall through so Qt's default press handling still runs
                # (focus changes, rubber-band start, etc.).
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        # If a pen-stroke is in progress, append the current scene-point and
        # refresh the live preview. Returning early skips the base class's
        # default move handling (which would otherwise also drag selected
        # items along with the cursor).
        if self._stroke_pts:
            scene_pt = self.mapToScene(e.pos())
            self._stroke_pts.append(scene_pt)
            self._refresh_preview()
            return
        # Shape-drag in progress — refresh the live preview rect under the
        # cursor. Same teardown-and-readd pattern as the pen preview; cheap
        # because a ShapeItem is just a few floats + a paint method.
        if self._shape_anchor is not None:
            scene_pt = self.mapToScene(e.pos())
            self._refresh_shape_preview(scene_pt)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        # Finalise an in-progress stroke. We always tear down the preview
        # (whether or not we end up creating a real item), then check that
        # the stroke has at least 2 points — a single-point "click without
        # drag" is discarded so accidental clicks in pen mode don't litter
        # the page with invisible 1-point strokes.
        if self._stroke_pts:
            from .edit_items import StrokeItem
            from .edit_commands import AddItemCmd

            if self._stroke_preview is not None:
                self.scene().removeItem(self._stroke_preview)
                self._stroke_preview = None

            if len(self._stroke_pts) >= 2:
                item = StrokeItem(
                    self._stroke_pts,
                    QColor(self._owner._pen_color),
                    self._owner._pen_width,
                )
                # Phase 8: route the addition through the command stack
                # so the stroke is undoable. AddItemCmd.do() takes care of
                # both the per-page list AND scene parenting.
                self._owner.push(
                    AddItemCmd(self._owner, self._owner._current_page, item)
                )
                # Drop any prior selection and select the new stroke so
                # the user can immediately drag/resize/recolour it without
                # also dragging every other item on the page.
                self.scene().clearSelection()
                item.setSelected(True)
            # Reset state regardless of whether we kept the stroke.
            self._stroke_pts = []
            return
        # Finalise an in-progress shape drag.
        if self._shape_anchor is not None:
            from .edit_items import ShapeItem

            scene_pt = self.mapToScene(e.pos())
            anchor = self._shape_anchor

            # Tear the live preview down regardless of what we do next —
            # we'll either replace it with a real ShapeItem (kept on the
            # canvas + tracked in `_edits`) or discard.
            if self._shape_preview is not None:
                self.scene().removeItem(self._shape_preview)
                self._shape_preview = None
            self._shape_anchor = None

            # Compute the rect to commit. For line / arrow the direction
            # matters (otherwise an arrow always points NW→SE regardless
            # of how the user dragged), so we use the raw QRectF(anchor,
            # cursor) without normalising. For everything else we
            # normalise so a backward drag still produces a sensible rect.
            shape = self._owner._active_shape
            if shape in ("line", "arrow"):
                rect = QRectF(anchor, scene_pt)
            else:
                rect = QRectF(anchor, scene_pt).normalized()

            # Discard click-without-drag (or near-zero drag): a 5×5 floor
            # avoids littering the page with degenerate shapes from a
            # stray click. We measure on the *normalised* size so a
            # backward-dragged line still passes when long enough.
            normed = QRectF(anchor, scene_pt).normalized()
            if normed.width() >= 5 and normed.height() >= 5:
                from .edit_commands import AddItemCmd

                item = ShapeItem(
                    rect,
                    shape,
                    QColor(self._owner._shape_stroke),
                    self._owner._shape_stroke_width,
                    QColor(self._owner._shape_fill)
                    if self._owner._shape_fill is not None
                    else None,
                )
                # Phase 8: route through the command stack so the shape is
                # undoable. AddItemCmd.do() handles per-page list AND
                # scene parenting.
                self._owner.push(
                    AddItemCmd(self._owner, self._owner._current_page, item)
                )
                # Same selection-discipline note as the stroke branch:
                # clear stale selection, then select the freshly-drawn
                # shape so dragging it doesn't sweep the whole page.
                self.scene().clearSelection()
                item.setSelected(True)
            return
        super().mouseReleaseEvent(e)

    def _refresh_preview(self):
        """Replace the live preview StrokeItem with one reflecting the
        current point list.

        Re-creating the item every move is cheap (a StrokeItem is a thin
        wrapper around a list of points) and avoids needing a setter on the
        item that would invalidate caches / re-emit prepareGeometryChange.
        """
        from .edit_items import StrokeItem

        if self._stroke_preview is not None:
            self.scene().removeItem(self._stroke_preview)
        self._stroke_preview = StrokeItem(
            self._stroke_pts,
            QColor(self._owner._pen_color),
            self._owner._pen_width,
        )
        self.scene().addItem(self._stroke_preview)

    def _refresh_shape_preview(self, cursor_pt: QPointF) -> None:
        """Replace the live preview ShapeItem to reflect the current drag.

        For line / arrow we keep the rect unnormalised so the diagonal
        direction (anchor → cursor) is preserved — otherwise an arrow
        dragged up-and-left would still point down-and-right. For all
        other shapes the rect is normalised so backward drags still
        render correctly.
        """
        from .edit_items import ShapeItem

        anchor = self._shape_anchor
        if anchor is None:
            return  # defensive — shouldn't happen if callers gate on _shape_anchor

        shape = self._owner._active_shape
        if shape in ("line", "arrow"):
            rect = QRectF(anchor, cursor_pt)
        else:
            rect = QRectF(anchor, cursor_pt).normalized()

        # Drop the previous preview before creating the new one — same
        # remove-then-readd pattern as `_refresh_preview` for consistency.
        if self._shape_preview is not None:
            self.scene().removeItem(self._shape_preview)
        self._shape_preview = ShapeItem(
            rect,
            shape,
            QColor(self._owner._shape_stroke),
            self._owner._shape_stroke_width,
            QColor(self._owner._shape_fill)
            if self._owner._shape_fill is not None
            else None,
        )
        self.scene().addItem(self._shape_preview)

    def wheelEvent(self, e):
        """Ctrl+wheel zooms; bare wheel falls through to default (panning).

        Matches the convention every PDF reader and image viewer uses, so
        the user's muscle memory just works. We dispatch to the EditView's
        zoom helpers rather than scaling locally because they own the
        clamp + percentage-label update — keeping that logic in one place
        means wheel-zoom and button-zoom can never disagree about state.
        """
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # angleDelta().y() > 0 is "scroll up / forward" on every
            # platform we target — that's the natural "zoom in" direction.
            if e.angleDelta().y() > 0:
                self._owner._on_zoom_in()
            else:
                self._owner._on_zoom_out()
            e.accept()
            return
        # No Ctrl held — fall through so the QGraphicsView default (vertical
        # scroll / pan) still works.
        super().wheelEvent(e)

    def mouseDoubleClickEvent(self, e):
        """Double-click on a text box → enter text-edit mode.

        Only in Select / Text modes — a double-click mid-pen-stroke or
        mid-shape-drag shouldn't hijack the gesture. The box is selected
        (if it wasn't already) and the caret goes to the end of the text,
        ready for the user to type or steer with the arrow keys.
        """
        from .edit_items import TextBoxItem

        if self._owner._active_tool in ("select", "text"):
            scene_pt = self.mapToScene(e.pos())
            item = self.scene().itemAt(scene_pt, self.transform())
            if isinstance(item, TextBoxItem):
                self.scene().clearSelection()
                item.setSelected(True)
                self._owner._start_text_editing(item)
                e.accept()
                return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e):
        """Route keys to the right consumer based on edit state.

        Why on the view, not the item: QGraphicsItems only get key events
        when they explicitly have keyboard focus, and managing focus inside
        a QGraphicsScene is fiddly (focus needs to flip to the new box on
        creation, back to the view when an item is hidden, etc.). It's
        simpler for the view to capture all keys and dispatch.

        Dispatch order:
        1. Escape — exits text-edit mode if active (box stays selected);
           otherwise clears the selection.
        2. A box in text-edit mode consumes everything text-like: arrows /
           Home / End move the caret, Backspace/Delete edit around it,
           printable keys insert at it.
        3. No edit mode: arrow keys nudge the selected item(s) around the
           page (1px, or 10px with Shift) as undoable moves.
        4. Delete removes the selected item(s).
        5. Typing with a text box selected (not editing) drops straight
           into edit mode with the caret at the end — matches the
           PowerPoint/Figma convention and preserves the old behaviour.
        """
        from .edit_items import EditableItem, TextBoxItem

        key = e.key()

        # Resolve the box currently in text-edit mode, dropping a stale
        # reference (e.g. the item was deleted via undo while editing).
        edit_item = self._owner._editing_item
        if edit_item is not None and (
            edit_item.scene() is None or not edit_item.isSelected()
        ):
            self._owner._stop_text_editing()
            edit_item = None

        # Escape: leave edit mode first; a second press deselects. The
        # universally-expected two-step in graphics editors. Flush any
        # pending text edit so it still lands on the undo stack.
        if key == Qt.Key.Key_Escape:
            if edit_item is not None:
                self._owner._stop_text_editing()
            else:
                self._owner._commit_pending_text_edits()
                self.scene().clearSelection()
            return

        # ── Text-edit mode: keys act on the caret ────────────────────────
        if edit_item is not None:
            if self._handle_text_edit_key(edit_item, e):
                return
            # Not a text-editing key (tab traversal, shortcuts, …) — let
            # the base class have it.
            super().keyPressEvent(e)
            return

        # ── No edit mode: arrows nudge the selected item(s) ──────────────
        arrow_deltas = {
            Qt.Key.Key_Left: (-1.0, 0.0),
            Qt.Key.Key_Right: (1.0, 0.0),
            Qt.Key.Key_Up: (0.0, -1.0),
            Qt.Key.Key_Down: (0.0, 1.0),
        }
        if key in arrow_deltas:
            dx, dy = arrow_deltas[key]
            # Shift = coarse nudge, the near-universal convention.
            step = (
                10.0
                if e.modifiers() & Qt.KeyboardModifier.ShiftModifier
                else 1.0
            )
            if self._owner._nudge_selection(dx * step, dy * step):
                return
            # Nothing selected — fall through so arrows still scroll the view.

        # Delete key removes whatever is currently selected — works for
        # any EditableItem subclass (text, stroke, shape, image) regardless
        # of the active tool. Only reachable when no box is in text-edit
        # mode (edit mode consumes Delete as forward-delete above).
        if key == Qt.Key.Key_Delete:
            from .edit_commands import RemoveItemCmd

            removed = False
            for it in list(self.scene().selectedItems()):
                if isinstance(it, EditableItem):
                    page = self._owner._page_of(it)
                    if page is None:
                        # Defensive — an EditableItem that isn't tracked on
                        # any page shouldn't be in the scene, but if one
                        # slips through (e.g. via a future copy/paste bug)
                        # silently fall back to a plain remove rather than
                        # raising.
                        self.scene().removeItem(it)
                    else:
                        # Phase 8: route deletes through the command stack
                        # so they're undoable. One RemoveItemCmd per item
                        # because a multi-select-delete is rare in the
                        # current UI (selection is single-item after the
                        # Phase-7 fix), and the simpler 1:1 mapping makes
                        # the stack readable.
                        self._owner.push(RemoveItemCmd(self._owner, page, it))
                    removed = True
            if removed:
                return
            # Nothing was removed — fall through to base handling.

        # Typing with a text box selected (not editing) → enter edit mode
        # with the caret at the end, then apply the keystroke.
        sel = [it for it in self.scene().selectedItems() if isinstance(it, TextBoxItem)]
        if sel:
            t = sel[0]
            starts_edit = (
                key in (Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter)
                or (e.text() and e.text().isprintable())
            )
            if starts_edit:
                self._owner._start_text_editing(t)
                if self._handle_text_edit_key(t, e):
                    return
        super().keyPressEvent(e)

    def _handle_text_edit_key(self, t, e) -> bool:
        """Apply one keystroke to the box in text-edit mode.

        Returns True if the key was consumed (caret move or text mutation),
        False for keys that aren't text-editing keys so the caller can fall
        back to default handling.
        """
        key = e.key()

        # Caret movement — no text mutation, so no undo-buffer capture.
        if key == Qt.Key.Key_Left:
            t.set_cursor_pos(t.cursor_pos() - 1)
            return True
        if key == Qt.Key.Key_Right:
            t.set_cursor_pos(t.cursor_pos() + 1)
            return True
        if key == Qt.Key.Key_Up:
            t.move_cursor_vertical(-1)
            return True
        if key == Qt.Key.Key_Down:
            t.move_cursor_vertical(1)
            return True
        if key == Qt.Key.Key_Home:
            t.move_cursor_line_edge(end=False)
            return True
        if key == Qt.Key.Key_End:
            t.move_cursor_line_edge(end=True)
            return True

        mutating = (
            key in (
                Qt.Key.Key_Backspace,
                Qt.Key.Key_Delete,
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
            )
            or (e.text() and e.text().isprintable())
        )
        if not mutating:
            return False
        # Phase 8: capture the pre-edit text the first time we see a
        # mutating key for this item so the EditView can wrap a whole
        # burst of typing in a single EditTextCmd. The buffer entry is
        # flushed by `_commit_pending_text_edits` (called on selection
        # changes / page switches / undo invocations).
        if t not in self._owner._text_undo_buf:
            self._owner._text_undo_buf[t] = t.text()
        if key == Qt.Key.Key_Backspace:
            t.backspace_at_cursor()
        elif key == Qt.Key.Key_Delete:
            t.delete_at_cursor()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            t.insert_at_cursor("\n")
        else:
            # e.text() is the literal printable string for the key
            # (handles shift/altgr correctly). isprintable() filters out
            # control characters that would otherwise render as boxes.
            t.insert_at_cursor(e.text())
        return True


# ── Save worker thread (Phase 10) ───────────────────────────────────────────
#
# `apply_edits` opens fitz on the source, mutates each page in memory, then
# writes the whole document back out. For a long PDF with many edits that
# can take a noticeable beat — running it on the GUI thread would freeze
# the toolbar and canvas, so we punt to a QThread worker and surface the
# outcome via signals. The worker takes only plain primitives (paths and a
# dict) so there's no Qt-cross-thread-ownership tripwire — no QObject in
# the signature crosses the thread boundary at construction time.
class _SaveWorker(QThread):
    """Run `backend.pdf_edit.apply_edits` off the GUI thread.

    Emits `done(output_path)` on success or `failed(error_message)` on any
    exception. The view holds a strong reference to the worker (see
    `EditView._save_worker`) so it survives until `run()` returns and the
    matching slot fires.
    """

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, src: str, edits: dict, dst: str) -> None:
        super().__init__()
        self._src = src
        self._edits = edits
        self._dst = dst

    def run(self) -> None:
        try:
            # Local import — fitz is heavy and there's no need to pay for it
            # at module load. Inside the try so an import failure surfaces
            # as a `failed` toast too.
            from backend import pdf_edit

            pdf_edit.apply_edits(self._src, self._edits, self._dst)
        except BaseException as exc:  # noqa: BLE001 — surface ANY failure to UI
            # BaseException (not Exception) on purpose: if the worker dies
            # without emitting either signal, the Save button would stay
            # disabled forever and every later Save click would silently do
            # nothing. `str(exc)` can be empty for some exception types, so
            # fall back to the class name.
            self.failed.emit(str(exc) or type(exc).__name__)
            return
        self.done.emit(self._dst)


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

        # Undo / redo stacks. Each entry is an EditCommand subclass instance
        # from ui.views.edit_commands. `push(cmd)` runs the command, appends
        # to undo, and clears redo. `undo()` / `redo()` shuttle commands
        # between the two stacks. The toolbar Undo / Redo buttons are
        # enabled iff the corresponding stack is non-empty — see
        # `_refresh_undo_redo_buttons`.
        self._undo_stack: list = []
        self._redo_stack: list = []
        # Set of items already wired to the move / resize signal handlers so
        # `_wire_item_signals` is idempotent — important because both
        # AddItemCmd.do (initial add) and AddItemCmd.do on redo would
        # otherwise double-connect.
        self._wired_items: set = set()
        # Per-item "old text on first keystroke" buffer for EditTextCmd
        # coalescing. Cleared when a TextBoxItem loses sole-selection or
        # the user navigates away. See `_commit_pending_text_edits`.
        self._text_undo_buf: dict = {}

        # In-app clipboard for Ctrl+C / Ctrl+X / Ctrl+V (Phase 9.2). Holds a
        # single serialised item dict (single-select only, by design) — None
        # until the first copy/cut. We deliberately don't use the system
        # clipboard: cross-app paste of an EditableItem isn't meaningful
        # (no other app would know what to do with our internal dict format),
        # and a private clipboard avoids collisions with user-managed text
        # they have on the OS clipboard for an unrelated reason.
        self._clipboard: dict | None = None
        # Stagger counter so successive Ctrl+V pastes of the same clipboard
        # entry land 20px down-and-right of the previous paste rather than
        # all stacking on top of each other. Reset on every fresh copy/cut
        # so a new "source" item starts paste #1 at the conventional offset.
        self._paste_offset_count: int = 0

        # Thumbnail buttons in left-rail order. Cleared on every reopen.
        self._thumb_buttons: list[Button] = []

        # Active tool id ("select" / "text" / "pen" / "shapes" / "image").
        # Default = "select" matches the checked button in the palette.
        # Per-tool behaviour is wired up in Phases 4–7; for now this is just
        # state that the canvas's mouse handlers will eventually read from.
        self._active_tool: str = "select"

        # Sticky Text-tool defaults. Seeded from TextBoxItem's built-in
        # defaults (Inter / 14pt / INK) and updated every time the user
        # changes a style in the text props panel — so the NEXT box they
        # create inherits the last-used family/size/colour instead of
        # resetting. Deliberately not touched by undo: undoing an edit to
        # one box shouldn't silently change what the next box will look like.
        self._text_family: str = "Inter"
        self._text_size_pt: float = 14.0
        self._text_color: QColor = QColor(tokens.INK)

        # The TextBoxItem currently in text-edit mode (caret visible, keys
        # type into it), or None. Entered via double-click, box creation, or
        # typing with a box selected; exited via Escape, deselection, tool
        # change, or page switch. Distinct from selection: a selected box
        # that is NOT editing gets arrow-key nudge instead of caret moves.
        self._editing_item = None

        # tool_id → its palette toggle button, filled by _build_tool_palette.
        # Lets programmatic tool switches (e.g. reverting to Select after
        # placing a text box) keep the palette's checked state in sync.
        self._tool_buttons: dict[str, _ToolToggleButton] = {}

        # Pen-tool defaults (Task 5.2). Mutated by `_PenPropertiesPanel`;
        # read by `_Canvas.mouseReleaseEvent` when finalising a stroke into
        # a `StrokeItem`. Black at 2pt is a reasonable starting ink — visible
        # on white pages without being heavy.
        self._pen_color: QColor = QColor("#000000")
        self._pen_width: float = 2.0

        # Shapes-tool defaults (Task 6.2). Mutated by `_ShapesPropertiesPanel`
        # AND by the Shapes button's QMenu (whichever the user reaches for
        # first). `_active_shape` is read by `_Canvas` on every shape drag.
        # `_shape_fill` is None for unfilled outlines — the most common
        # starting choice — and a real QColor once the user picks one.
        # Width matches the pen default for consistency between tools.
        self._active_shape: str = "rectangle"
        self._shape_stroke: QColor = QColor("#000000")
        self._shape_fill: QColor | None = None
        self._shape_stroke_width: float = 2.0

        # Save worker reference (Phase 10). Held on `self` so the QThread
        # isn't garbage-collected mid-run — losing the reference while the
        # thread is still executing would tear it down before `apply_edits`
        # finishes. Replaced on each save click; the previous worker (if
        # any) has already finished by then because the Save button is
        # disabled while a save is in flight.
        self._save_worker: _SaveWorker | None = None

        # Zoom state. Multiplicative scale relative to the canvas's natural
        # rendering at SCENE_DPI. 1.0 == 100%; clamped to [0.25, 4.0] in
        # `_apply_zoom`. Mutated by the toolbar zoom buttons, Ctrl+wheel on
        # the canvas, and Ctrl+= / Ctrl+- / Ctrl+0 keyboard shortcuts.
        self._zoom: float = 1.0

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

        # Selection-driven property panel swap (Task 4.4). Connecting *after*
        # _build_canvas + _build_tool_palette have run guarantees both the
        # scene and the palette layout exist by the time the signal could
        # fire. Wiring the slot also covers the empty-selection case (no
        # TextBoxItem selected → we install an empty placeholder), which
        # gracefully handles _scene.clear() during page switches as well.
        self._scene.selectionChanged.connect(self._on_selection_changed)

        # Zoom keyboard shortcuts. Bound on `self` (the EditView) so they
        # fire whenever this view has focus, regardless of which child widget
        # currently has it. Two bindings for "zoom in" because Ctrl+= is what
        # most users actually press (no Shift) but Ctrl++ is the technically
        # correct form — supporting both avoids confusing "shortcut doesn't
        # work" reports. Ctrl+0 resets to 100% (matches every browser).
        QShortcut(QKeySequence("Ctrl++"), self, self._on_zoom_in)
        QShortcut(QKeySequence("Ctrl+="), self, self._on_zoom_in)
        QShortcut(QKeySequence("Ctrl+-"), self, self._on_zoom_out)
        QShortcut(QKeySequence("Ctrl+0"), self, lambda: self._apply_zoom(1.0))

        # Undo / redo shortcuts. Ctrl+Z is universal; Ctrl+Y is the
        # Windows/Linux convention and Ctrl+Shift+Z is the macOS / vim
        # convention — supporting both means the user's muscle memory
        # works regardless of platform.
        QShortcut(QKeySequence("Ctrl+Z"), self, self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)

        # Clipboard shortcuts (Phase 9.2). StandardKey.* resolves to the
        # platform-conventional sequence for each action — Ctrl+C/X/V on
        # Windows/Linux, Cmd+C/X/V on macOS — without us having to maintain
        # the per-platform mapping by hand. The handlers themselves are
        # no-ops when there's nothing to copy / paste, so it's safe to
        # bind them unconditionally.
        QShortcut(QKeySequence.StandardKey.Copy, self, self._copy_selection)
        QShortcut(QKeySequence.StandardKey.Cut, self, self._cut_selection)
        QShortcut(QKeySequence.StandardKey.Paste, self, self._paste_clipboard)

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

        # Open is the primary CTA when no PDF is loaded — primary variant
        # gives it the strong INK-on-PAPER fill used elsewhere for "the
        # action the user is here to take".
        self._open_btn = Button("Open PDF…", variant="primary", size="md", parent=bar)
        self._open_btn.clicked.connect(self._on_open_clicked)
        lay.addWidget(self._open_btn)

        # Save / Undo / Redo are scaffolded disabled — wiring lands in Phase 8 and 10.
        # All three are secondary actions (the user has already decided what to
        # do; the button just executes it), so they share the secondary variant.
        self._save_btn = Button("Save As…", variant="secondary", size="md", parent=bar)
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._on_save_clicked)
        lay.addWidget(self._save_btn)

        # Undo / Redo wired in Phase 8. Both start disabled — the
        # `_refresh_undo_redo_buttons` helper flips them based on stack
        # depth as the user accumulates / replays commands.
        self._undo_btn = Button("Undo", variant="secondary", size="md", parent=bar)
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self.undo)
        self._redo_btn = Button("Redo", variant="secondary", size="md", parent=bar)
        self._redo_btn.setEnabled(False)
        self._redo_btn.clicked.connect(self.redo)
        lay.addWidget(self._undo_btn)
        lay.addWidget(self._redo_btn)

        lay.addStretch(1)

        # Page indicator — INK_2 body text against the toolbar's PAPER
        # background. Matches the typographic scale used for similar inline
        # status text in other views (see _StatRow in extract.py).
        self._page_label = QLabel("— / —", bar)
        self._page_label.setFont(ui_font(tokens.FS_META))
        self._page_label.setStyleSheet(f"color: {tokens.INK_2};")
        lay.addWidget(self._page_label)

        # Small fixed gap between the page indicator and the zoom group so
        # they read as two separate clusters rather than running together.
        lay.addSpacing(16)

        # Zoom controls. Three secondary "sm" buttons + a fixed-width
        # percentage label between minus and plus. The fixed width on the
        # label (~52 px) prevents the +/- buttons from jiggling sideways
        # as the digit count shifts between e.g. "75%" and "100%".
        self._zoom_out_btn = Button("−", variant="secondary", size="sm", parent=bar)
        self._zoom_out_btn.clicked.connect(self._on_zoom_out)
        lay.addWidget(self._zoom_out_btn)

        self._zoom_label = QLabel("100%", bar)
        self._zoom_label.setFont(ui_font(tokens.FS_META))
        self._zoom_label.setStyleSheet(f"color: {tokens.INK_2};")
        self._zoom_label.setFixedWidth(52)
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._zoom_label)

        self._zoom_in_btn = Button("+", variant="secondary", size="sm", parent=bar)
        self._zoom_in_btn.clicked.connect(self._on_zoom_in)
        lay.addWidget(self._zoom_in_btn)

        self._zoom_fit_btn = Button("Fit", variant="secondary", size="sm", parent=bar)
        self._zoom_fit_btn.clicked.connect(self._on_zoom_fit)
        lay.addWidget(self._zoom_fit_btn)

        return bar

    # ── Thumbnail rail ───────────────────────────────────────────────────────
    def _build_thumbnail_rail(self) -> QWidget:
        """Scrollable column of page thumbnails.

        Each thumbnail is a ghost-variant Button showing a small render of the
        page plus its 1-based page number. Clicking switches the canvas page.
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

                btn = Button(
                    f"  Page {i + 1}",
                    variant="ghost",
                    size="sm",
                    parent=self._thumbs_inner,
                )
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
        # Leave text-edit mode and flush any in-flight typing so the
        # EditTextCmd records the right page (the page we're leaving, not
        # the one we're navigating to). Safe to call even with an empty
        # buffer / no active edit.
        self._stop_text_editing()
        self._commit_pending_text_edits()
        self._current_page = idx
        self._render_current_page()
        self._refresh_page_label()

    # ── Canvas (filled in Task 2.3) ──────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        self._scene = QGraphicsScene(self)
        # Use the _Canvas subclass instead of plain QGraphicsView so we get
        # the canvas_clicked signal (empty-area clicks) and, in Task 4.3,
        # keyboard capture for the selected text box.
        self._view = _Canvas(self._scene, self)
        self._view.canvas_clicked.connect(self._on_canvas_clicked)
        # Light-grey "table" colour around the rendered page. Distinguishes
        # the page bounds from the surrounding workspace.
        self._view.setBackgroundBrush(Qt.GlobalColor.lightGray)
        return self._view

    def _on_canvas_clicked(self, pt: QPointF) -> None:
        """Empty-area click handler. Currently only the Text tool reacts —
        future phases (Pen / Shapes / Image) will start their own gestures
        here, but Phase 4 keeps it text-only."""
        if self._active_tool == "text":
            # Local import to avoid pulling edit_items into module load —
            # also dodges any future import-cycle risk.
            from .edit_items import TextBoxItem
            from .edit_commands import AddItemCmd

            # 400×80 in scene-px = 200×40 in PDF points (SCENE_TO_PDF=0.5).
            # That gives the default 14pt font enough vertical room for one
            # comfortably-leaded line; with a smaller default rect PyMuPDF's
            # insert_textbox silently drops text on save when the rect is
            # too tight to fit even one line of the chosen font.
            rect = QRectF(pt.x(), pt.y(), 400, 80)
            item = TextBoxItem(rect)
            # Apply the sticky style defaults — the last family/size/colour
            # the user picked in the text props panel — so consecutive boxes
            # don't keep resetting to Inter 14pt black.
            item.set_font_family(self._text_family)
            item.set_font_size_pt(self._text_size_pt)
            item.set_color(QColor(self._text_color))
            # Phase 8: route the addition through the command stack so it
            # can be undone. AddItemCmd.do() handles both per-page list
            # tracking AND parenting to the live scene.
            self.push(AddItemCmd(self, self._current_page, item))
            # Clear any prior selection BEFORE selecting the new item.
            # Without this, every previously-created item stays selected and
            # the user ends up dragging an entire group whenever they grab
            # one — and the props panel's "single item selected" branch
            # never triggers.
            self._scene.clearSelection()
            item.setSelected(True)
            # One-shot tool: creating a box reverts the palette to Select so
            # the NEXT empty-canvas click deselects instead of spawning
            # another box. Creating a second box means clicking the Text
            # tool again — the behaviour the user actually expects.
            # (_activate_tool → _on_tool_changed stops any previous edit
            # session, so start editing the new box only AFTER this call.)
            self._activate_tool("select")
            # Drop straight into text-edit mode with the caret ready.
            self._start_text_editing(item)
            # Move keyboard focus to the view so subsequent typed keys land
            # in our keyPressEvent (added in Task 4.3) rather than the
            # surrounding chrome (toolbar buttons, etc.).
            self._view.setFocus()

    # ── Image tool handlers ──────────────────────────────────────────────────
    def _add_image_clicked(self) -> None:
        """Open a file dialog and add the chosen image to the current page.

        Mirrors the empty-PDF guard pattern used in `_on_canvas_clicked`:
        if no document is loaded we silently bail (the toolbar Open button
        is the next thing the user should reach for; surfacing a toast
        here would be noisier than necessary).

        Validates the chosen file's bytes via `QImage.fromData` — if Qt
        can't decode the format (`isNull()` true) we toast an error and
        don't add a broken item, rather than letting an invisible
        zero-pixmap ImageItem land on the page.

        Default placement is a 240×240 rect centred in the visible scene.
        We use the scene rect's centre rather than the viewport's centre
        because the scene is what edits are stored in — placing relative
        to a scrolled-view's centre would mean repeated "Choose image…"
        clicks pile up in different places depending on scroll position,
        which is more confusing than helpful.
        """
        if self._source_path is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)",
        )
        if not path:
            return
        # Read the raw bytes once; the same bytes get stored on the
        # ImageItem (so the Phase-10 save can pass them through to the
        # backend without a re-encode) and decoded for validation.
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as exc:
            show_toast(self, f"Could not read image: {exc}", kind="error")
            return
        # Validate format support before constructing the item.
        # QImage.fromData returns a null QImage on failure rather than
        # raising — `.isNull()` is the canonical check.
        probe = QImage.fromData(data)
        if probe.isNull():
            show_toast(self, "Image format not supported", kind="error")
            return

        from .edit_items import ImageItem
        from .edit_commands import AddItemCmd

        # Default size: fit the image's natural aspect ratio inside a
        # 240×240 box centred on the scene. The previous square default
        # squashed wide or tall images on import — picking the larger
        # source dimension as the 240-pixel side preserves the picture's
        # shape so the user only resizes if they actually want to change
        # it. The 240px max is hand-picked to be obviously visible on a
        # typical Letter page (~1224px wide at SCENE_DPI=144) without
        # covering too much of the existing content.
        max_dim = 240.0
        iw, ih = max(probe.width(), 1), max(probe.height(), 1)
        if iw >= ih:
            rw, rh = max_dim, max_dim * ih / iw
        else:
            rw, rh = max_dim * iw / ih, max_dim
        sr = self._scene.sceneRect()
        c = sr.center()
        rect = QRectF(c.x() - rw / 2, c.y() - rh / 2, rw, rh)
        item = ImageItem(rect, data)
        # Phase 8: push through the command stack so the image add is
        # undoable. AddItemCmd.do() handles per-page tracking AND
        # scene parenting in one place.
        self.push(AddItemCmd(self, self._current_page, item))
        # Clear any prior scene selection before selecting the new image —
        # otherwise dragging the image will drag every other item the user
        # has already created on this page along with it.
        self._scene.clearSelection()
        # Selecting the new item flips the props panel from the
        # "Choose image…" tool entry-point to the "Replace + rotation"
        # selected-item panel via _refresh_props_panel's selection branch.
        item.setSelected(True)

    def _replace_selected_image(self, item) -> None:
        """Swap the underlying bytes + pixmap of an existing ImageItem.

        Driven by the "Replace image…" button in `_ImagePropertiesPanel`.
        Reuses the same format-validation pattern as `_add_image_clicked`
        so an invalid file doesn't leave the user with a broken pixmap.
        Rotation and rect are preserved — the user is replacing the
        picture, not its position or orientation.

        Direct mutation here (rather than a swap of the whole item) is
        intentional: it keeps the selection / handles / props panel
        binding stable so the user doesn't get a flicker of "selection
        cleared → reselected" between the click and the new image
        appearing.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Replace image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)",
        )
        if not path:
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as exc:
            show_toast(self, f"Could not read image: {exc}", kind="error")
            return
        probe = QImage.fromData(data)
        if probe.isNull():
            show_toast(self, "Image format not supported", kind="error")
            return
        # Reach in and replace the bytes + pixmap directly. We avoid
        # adding a public setter because no other call site needs to do
        # this (and Phase-9 copy/paste serialises bytes only at
        # deserialisation time, not via a runtime setter).
        item._image_bytes = data
        item._pixmap = QPixmap.fromImage(probe)
        item.update()

    # ── Signature tool handler ───────────────────────────────────────────────
    def _insert_signature(self, mode: str) -> None:
        """Open the signature dialog and place the result on the page.

        `mode` picks the initially-shown tab ("draw" or "type"); the user
        can still switch tabs inside the dialog. The dialog hands back a
        transparent PNG which we place as a regular ImageItem — signatures
        thereby get move / resize / rotate / undo / copy-paste / save for
        free through the existing image machinery.
        """
        # Same silent empty-PDF guard as the other creation entry points.
        if self._source_path is None:
            return
        # Local import — the dialog pulls in QFontDatabase probing and is
        # only needed when the user actually reaches for the tool.
        from .signature_dialog import SignatureDialog

        dlg = SignatureDialog(self, mode=mode)
        if not dlg.exec():
            return
        data = dlg.png_bytes()
        if data is None:
            return
        probe = QImage.fromData(data)
        if probe.isNull():
            # Shouldn't happen — the dialog rendered the PNG itself — but a
            # broken item on the page would be worse than a silent no-op.
            return

        from .edit_items import ImageItem
        from .edit_commands import AddItemCmd

        # Fit the rendered signature into a 360×140 scene-px box preserving
        # aspect (signatures are typically wide and short; 360px is clearly
        # visible on a ~1224px-wide Letter page without dominating it). The
        # PNG is rendered at 2× for quality, so downscaling here is expected.
        iw, ih = max(probe.width(), 1), max(probe.height(), 1)
        scale = min(360.0 / iw, 140.0 / ih)
        rw, rh = iw * scale, ih * scale
        c = self._scene.sceneRect().center()
        rect = QRectF(c.x() - rw / 2, c.y() - rh / 2, rw, rh)
        item = ImageItem(rect, data)
        self.push(AddItemCmd(self, self._current_page, item))
        self._scene.clearSelection()
        item.setSelected(True)
        # Revert to Select so the user can immediately drag the signature
        # into place — same one-shot convention as the Text tool.
        self._activate_tool("select")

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

        # (id, label) pairs in display order. Shapes gets a real dropdown
        # menu (Task 6.2) rather than the temporary "▾" label suffix.
        tools = [
            ("select", "Select"),
            ("text", "Text"),
            ("pen", "Pen"),
            ("shapes", "Shapes ▾"),
            ("image", "Image"),
            ("signature", "Signature"),
        ]
        # Hold a reference to the Shapes button so the menu can flip it to
        # checked when the user picks a kind from the dropdown (since
        # clicking a menu entry doesn't naturally check the parent button).
        self._shapes_btn: _ToolToggleButton | None = None
        # `_shape_actions` maps each shape id to its QAction so
        # `_set_active_shape` can mark exactly one as checked at a time
        # (the menu is a kind of mutually-exclusive radio group).
        self._shape_actions: dict[str, QAction] = {}
        for tool_id, label in tools:
            # _ToolToggleButton is a checkable subclass of primitives.Button
            # that adds the missing :checked styling — see definition near the
            # top of this module for rationale.
            btn = _ToolToggleButton(label, self._palette)
            # Default-arg trick captures `tool_id` per iteration — without it,
            # every lambda would close over the final loop value.
            btn.clicked.connect(
                lambda _checked=False, t=tool_id: self._on_tool_changed(t)
            )
            self._tool_group.addButton(btn)
            lay.addWidget(btn)
            # Keep a per-tool handle so programmatic tool switches (e.g.
            # reverting to Select after placing a text box or a signature)
            # can update the checked state to match.
            self._tool_buttons[tool_id] = btn
            if tool_id == "select":
                btn.setChecked(True)
            if tool_id == "shapes":
                self._shapes_btn = btn
                self._attach_shapes_menu(btn)

        # Properties area placeholder. Later phases swap content in here
        # depending on the active tool / selected item — for now it's just
        # an empty filler with stretch=1 so the buttons stay packed at the
        # top of the rail.
        self._props_panel = QWidget(self._palette)
        lay.addWidget(self._props_panel, 1)

        return self._palette

    def _on_tool_changed(self, tool_id: str) -> None:
        """Update the active tool and refresh the right-rail props panel.

        Kept as its own method (rather than a lambda assigning to
        `self._active_tool` directly) so per-tool wiring — like swapping in
        a tool-specific properties panel — has one obvious hook point.
        """
        # Leaving text-edit mode on any tool change; _stop_text_editing also
        # flushes the pending text-edit buffer so the typed burst finalises
        # into a single EditTextCmd before the user starts doing anything
        # else. The extra commit call covers typing that happened without
        # entering edit mode (defensive — shouldn't occur, but harmless).
        self._stop_text_editing()
        self._commit_pending_text_edits()
        self._active_tool = tool_id
        # Tool change can change which panel is appropriate (e.g. switching
        # to Pen with nothing selected → show the pen panel). The selection
        # itself hasn't changed, but the priority rules in
        # `_refresh_props_panel` may pick a different panel based on the
        # new active tool, so rerun it.
        self._refresh_props_panel()

    def _activate_tool(self, tool_id: str) -> None:
        """Programmatic tool switch that also syncs the palette button.

        Clicking a palette button naturally checks it (exclusive group);
        code-driven switches — like reverting to Select after a one-shot
        Text placement — must check the button themselves or the palette
        would keep showing the old tool as active.
        """
        btn = self._tool_buttons.get(tool_id)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        self._on_tool_changed(tool_id)

    # ── Text-edit mode plumbing ──────────────────────────────────────────────
    def _start_text_editing(self, item) -> None:
        """Put `item` (a TextBoxItem) into text-edit mode, caret at the end."""
        if self._editing_item is item:
            return
        self._stop_text_editing()
        self._editing_item = item
        item.set_editing(True)
        item.set_cursor_pos(len(item.text()))
        # Keyboard focus must be on the canvas or keyPressEvent never fires.
        self._view.setFocus()

    def _stop_text_editing(self) -> None:
        """Leave text-edit mode (if active) and commit the typed burst."""
        item = self._editing_item
        if item is None:
            return
        self._editing_item = None
        item.set_editing(False)
        # Coalesce whatever was typed during the session into one undo step.
        self._commit_pending_text_edits()

    def _nudge_selection(self, dx: float, dy: float) -> bool:
        """Arrow-key nudge: move every selected item by (dx, dy) scene px.

        Each press lands one MoveItemCmd per item on the undo stack — a
        held-down key produces many small undo steps, which is acceptable
        for the occasional fine-positioning this is meant for. Returns True
        if anything moved (so the caller can otherwise let the arrows fall
        through to view scrolling).
        """
        from .edit_items import EditableItem
        from .edit_commands import MoveItemCmd

        moved = False
        for it in self._scene.selectedItems():
            if not isinstance(it, EditableItem):
                continue
            page = self._page_of(it)
            if page is None:
                continue
            old = QPointF(it.pos())
            new = QPointF(old.x() + dx, old.y() + dy)
            # push() runs the command (setPos happens inside do()), so no
            # direct mutation is needed here.
            self.push(MoveItemCmd(self, page, it, old, new))
            moved = True
        return moved

    def _attach_shapes_menu(self, btn: _ToolToggleButton) -> None:
        """Build a 7-entry QMenu and attach it to the Shapes button.

        Using `QPushButton.setMenu(...)` is Qt's standard pattern for a
        button that opens a dropdown — clicking the button shows the menu,
        and selecting an entry fires the action's `triggered` signal. We
        deliberately don't make this a separate top-level widget because
        that would break the visual coupling with the rest of the tool
        palette (and would need extra plumbing to position the popup).

        Each action is checkable so the user can see which kind is currently
        active when they reopen the menu. We mark them as belonging to one
        conceptual group by managing the checked-state in `_set_active_shape`
        rather than via a QActionGroup — simpler, and keeps all the
        active-shape state in one method.
        """
        menu = QMenu(btn)
        for label, sid in _SHAPE_CHOICES:
            act = menu.addAction(label)
            act.setCheckable(True)
            # Default-arg trick to bind `sid` per iteration. `_set_active_shape`
            # ALSO bumps the active tool to "shapes" and ensures the parent
            # button stays checked, so picking from the menu Just Works
            # without separately wiring `_on_tool_changed("shapes")`.
            act.triggered.connect(
                lambda _checked=False, s=sid: self._set_active_shape(s, source="menu")
            )
            self._shape_actions[sid] = act
        # Pre-check the default active shape so the menu reflects state
        # the very first time the user opens it.
        if self._active_shape in self._shape_actions:
            self._shape_actions[self._active_shape].setChecked(True)
        btn.setMenu(menu)

    def _set_active_shape(self, sid: str, *, source: str) -> None:
        """Single source of truth for changing the active shape kind.

        Called from two places — the QMenu actions on the Shapes button,
        and the combo box inside `_ShapesPropertiesPanel`. Always:

        1. Updates `self._active_shape`.
        2. Sets the active tool to "shapes" (otherwise picking a shape from
           the menu while another tool is active would be a no-op visually).
        3. Marks exactly one menu action as checked.
        4. Forces the Shapes button itself to checked, since clicking a
           menu entry doesn't trigger the parent's `clicked` signal.
        5. If the source was the menu, syncs the props-panel combo so it
           doesn't display the previous shape. (When the source was the
           combo, the combo is already current — no need to re-sync.)
        6. Refreshes the props panel so a switch into shapes-mode from
           another tool surfaces the shapes panel.
        """
        self._active_shape = sid
        self._active_tool = "shapes"

        # Menu checked-state — exactly one action checked at a time.
        for k, action in self._shape_actions.items():
            action.setChecked(k == sid)

        # Keep the Shapes button toggled on. The QButtonGroup is exclusive,
        # so this also unchecks whichever other tool button was checked.
        if self._shapes_btn is not None and not self._shapes_btn.isChecked():
            self._shapes_btn.setChecked(True)

        # Refresh the props panel so it shows _ShapesPropertiesPanel (or
        # updates the combo within it if it's already showing).
        self._refresh_props_panel()

        # If a _ShapesPropertiesPanel is currently displayed AND the
        # caller was the menu (not the combo), nudge its combo box to
        # reflect the new shape. _refresh_props_panel above always
        # rebuilds the panel when transitioning into shapes-mode, so the
        # new combo will already have the right index — but if the panel
        # was already a _ShapesPropertiesPanel before this call, the panel
        # builder doesn't get re-run, so we sync explicitly.
        if source == "menu" and isinstance(self._props_panel, _ShapesPropertiesPanel):
            self._props_panel.sync_to_active_shape()

    # ── Undo / redo plumbing ─────────────────────────────────────────────────
    #
    # See `ui/views/edit_commands.py` for the EditCommand base class + the
    # seven concrete subclasses. Every user-driven mutation funnels through
    # `push(cmd)` so it's reversible; direct mutation outside the command
    # stack is reserved for tool-default state (pen colour, shape stroke
    # width, etc.) where there's no per-item history to track.
    def _items_for(self, page: int) -> list:
        """Return (creating if needed) the per-page edit list for `page`.

        Mirrors the `setdefault` pattern used by the older direct-mutation
        sites — kept centralised so AddItemCmd / RemoveItemCmd / external
        callers all touch the same list object for a given page.
        """
        return self._edits.setdefault(page, [])

    def push(self, cmd) -> None:
        """Run `cmd` and record it on the undo stack.

        Clears the redo stack — the standard Photoshop / VS Code behaviour
        of "any new edit invalidates the redo history" matches user
        expectations and avoids the user accidentally replaying a stale
        command after typing into a different position.
        """
        cmd.do()
        self._undo_stack.append(cmd)
        self._redo_stack.clear()
        self._refresh_undo_redo_buttons()

    def undo(self) -> None:
        """Pop the top of the undo stack and reverse it.

        Commits any pending text-edit buffer first so a Ctrl+Z immediately
        after typing rolls back the typing in one step (rather than only
        rolling back what was already committed). Jumps to `cmd.page`
        before applying so the user actually sees the change happen.
        """
        # Flush any in-flight text edits so they appear on the undo stack
        # BEFORE we pop. Otherwise the user's "type then Ctrl+Z" would skip
        # the typing entirely and undo something earlier.
        self._commit_pending_text_edits()
        if not self._undo_stack:
            return
        cmd = self._undo_stack.pop()
        if cmd.page != self._current_page:
            self._switch_page(cmd.page)
        cmd.undo()
        self._redo_stack.append(cmd)
        self._refresh_undo_redo_buttons()

    def redo(self) -> None:
        """Symmetric to `undo` — pop redo, replay, push back onto undo."""
        self._commit_pending_text_edits()
        if not self._redo_stack:
            return
        cmd = self._redo_stack.pop()
        if cmd.page != self._current_page:
            self._switch_page(cmd.page)
        cmd.do()
        self._undo_stack.append(cmd)
        self._refresh_undo_redo_buttons()

    def _refresh_undo_redo_buttons(self) -> None:
        """Enable each toolbar button iff its stack is non-empty."""
        self._undo_btn.setEnabled(bool(self._undo_stack))
        self._redo_btn.setEnabled(bool(self._redo_stack))

    def _wire_item_signals(self, item) -> None:
        """Connect rect_changed + pos_changed for a fresh / restored item.

        Called from AddItemCmd.do (initial creation + redo) and
        RemoveItemCmd.undo. Idempotent via `_wired_items`: a Python id-set
        guard prevents double-connect when an item is added → removed →
        undone (since Qt's connect doesn't deduplicate by default).
        """
        if id(item) in self._wired_items:
            return
        self._wired_items.add(id(item))
        # Resize gestures emit (old_rect, new_rect) on mouse-release; we
        # wrap them in a ResizeItemCmd. The handler checks _in_undo_apply
        # so that when undo/redo themselves call set_rect it doesn't
        # re-enter the stack.
        item.rect_changed.connect(
            lambda old, new, it=item: self._on_item_rect_changed(it, old, new)
        )
        # pos_changed is emitted by EditableItem.mouseReleaseEvent (added
        # in Phase 8) when a move drag actually moved the item.
        item.pos_changed.connect(
            lambda old, new, it=item: self._on_item_pos_changed(it, old, new)
        )
        # Image-only rotation gesture. Use hasattr so non-image items
        # silently skip — keeps the wiring code generic.
        if hasattr(item, "rotation_changed"):
            item.rotation_changed.connect(
                lambda old, new, it=item: self._on_item_rotation_changed(
                    it, old, new
                )
            )

    def _on_item_rect_changed(self, item, old_rect, new_rect) -> None:
        """Wrap a finished resize gesture in a ResizeItemCmd."""
        if getattr(item, "_in_undo_apply", False):
            return
        from .edit_commands import ResizeItemCmd

        page = self._page_of(item)
        if page is None:
            return
        # The drag has already mutated the item to `new_rect`; we want the
        # command to record the transition without re-applying it. Push
        # the command onto the stack manually instead of going through
        # `push()` (which would re-call set_rect and double-apply).
        cmd = ResizeItemCmd(self, page, item, old_rect, new_rect)
        self._undo_stack.append(cmd)
        self._redo_stack.clear()
        self._refresh_undo_redo_buttons()

    def _on_item_pos_changed(self, item, old_pos, new_pos) -> None:
        """Wrap a finished move gesture in a MoveItemCmd."""
        if getattr(item, "_in_undo_apply", False):
            return
        from .edit_commands import MoveItemCmd

        page = self._page_of(item)
        if page is None:
            return
        # Same reasoning as resize — the drag already moved the item, so
        # we record the (old, new) transition without replaying it.
        cmd = MoveItemCmd(self, page, item, old_pos, new_pos)
        self._undo_stack.append(cmd)
        self._redo_stack.clear()
        self._refresh_undo_redo_buttons()

    def _on_item_rotation_changed(self, item, old_deg, new_deg) -> None:
        """Wrap a finished rotation gesture in a RotateItemCmd."""
        if getattr(item, "_in_undo_apply", False):
            return
        from .edit_commands import RotateItemCmd

        page = self._page_of(item)
        if page is None:
            return
        cmd = RotateItemCmd(self, page, item, old_deg, new_deg)
        self._undo_stack.append(cmd)
        self._redo_stack.clear()
        self._refresh_undo_redo_buttons()

    def _page_of(self, item) -> int | None:
        """Return the 0-based page index the item is registered on, or None.

        Linear scan over `self._edits` — fine for the tens-of-items per
        page we expect in practice. None means the item isn't tracked
        (e.g. a stray scene addition that bypassed the command stack).
        """
        for page, items in self._edits.items():
            if item in items:
                return page
        return None

    def _commit_pending_text_edits(self) -> None:
        """Commit any in-flight typing into a single EditTextCmd per item.

        Coalesces a burst of keystrokes into one undo step. Called from
        selection changes, page switches, tool changes, and the start of
        every undo/redo invocation. The buffer is keyed by item, valued by
        the pre-edit text — comparing against the item's current text
        decides whether to push a command.
        """
        if not self._text_undo_buf:
            return
        from .edit_commands import EditTextCmd

        # Snapshot + clear before iterating so re-entrant pushes (which
        # call _refresh_undo_redo_buttons → no further side-effects, but
        # be defensive) don't see stale buffer entries.
        pending = self._text_undo_buf
        self._text_undo_buf = {}
        for item, old_text in pending.items():
            new_text = item.text()
            if new_text == old_text:
                continue
            page = self._page_of(item)
            if page is None:
                continue
            cmd = EditTextCmd(self, page, item, old_text, new_text)
            # The text mutation has already happened in-place via the
            # canvas's keyPressEvent; appending without re-running do()
            # avoids a redundant set_text call.
            self._undo_stack.append(cmd)
            self._redo_stack.clear()
        self._refresh_undo_redo_buttons()

    # ── Clipboard: copy / cut / paste ────────────────────────────────────────
    #
    # Single-select model — the canvas only ever has one EditableItem selected
    # at a time (per the Phase 3 design), so each handler operates on
    # `selectedItems()[0]` with no multi-select branching. Cross-page paste
    # works for free because `_paste_clipboard` always pastes onto
    # `self._current_page`, regardless of which page the source was on.
    def _copy_selection(self) -> None:
        """Serialise the selected item into the in-app clipboard."""
        # Local import keeps the module-level imports tidy and avoids a
        # potential circular if edit_items ever needs to reach back here.
        from .edit_items import serialise

        sel = self._scene.selectedItems()
        if not sel:
            return
        # First (and only — single-select) selected item. Take a snapshot of
        # its current state into a self-contained dict; subsequent edits to
        # the source item don't affect the clipboard.
        self._clipboard = serialise(sel[0])
        # Fresh source → restart the paste stagger from offset #1.
        self._paste_offset_count = 0

    def _cut_selection(self) -> None:
        """Copy the selected item to the clipboard, then remove it (undoable)."""
        from .edit_items import serialise
        from .edit_commands import RemoveItemCmd

        sel = self._scene.selectedItems()
        if not sel:
            return
        # Flush any in-flight typing on the cut target BEFORE we serialise
        # and remove. Without this, a Ctrl+X mid-type would lose the partial
        # text from the undo stack — `set_text` runs in-place during typing
        # and only gets coalesced into an EditTextCmd by the buffer flush,
        # so cutting before that flush leaves the typing un-undoable.
        self._commit_pending_text_edits()
        item = sel[0]
        self._clipboard = serialise(item)
        self._paste_offset_count = 0
        # Wrap the actual removal in a RemoveItemCmd so cut is undoable —
        # Ctrl+X then Ctrl+Z restores the item, matching every other editor.
        self.push(RemoveItemCmd(self, self._current_page, item))

    def _paste_clipboard(self) -> None:
        """Deserialise the clipboard into a new item on the current page.

        Each successive paste of the same clipboard entry is offset by an
        additional 20px down+right so a "Ctrl+V Ctrl+V Ctrl+V" produces three
        visually distinct copies rather than three items stacked exactly on
        top of each other. The counter resets whenever a fresh copy/cut
        happens so a new source starts at offset #1 again.
        """
        if self._clipboard is None:
            return
        # Local imports — same circular-safety + lazy-load rationale as the
        # other clipboard handlers above.
        from copy import deepcopy
        from .edit_items import deserialise
        from .edit_commands import AddItemCmd

        # Bump first so paste #1 comes out at +20 (not +0, which would
        # overlap the source on the first paste). Stagger feels more
        # natural starting at a small but visible offset.
        self._paste_offset_count += 1
        # Deep-copy so each paste mutates its own dict — successive offsets
        # otherwise compound on the shared clipboard entry. For images,
        # `image_bytes` is `bytes` (immutable), so deepcopy effectively
        # shares the reference, which is fine — we never mutate it.
        d = deepcopy(self._clipboard)
        offset = 20 * self._paste_offset_count
        # Offset the rect's origin; size is unchanged.
        d["rect"] = [
            d["rect"][0] + offset,
            d["rect"][1] + offset,
            d["rect"][2],
            d["rect"][3],
        ]
        # Strokes additionally need every point translated — the rect is
        # only the hull, the actual visual is driven by the points. Skipped
        # for the other kinds (text/shape/image use their rect directly).
        if d["kind"] == "stroke":
            d["points"] = [[x + offset, y + offset] for x, y in d["points"]]
        # Fresh item, hooked into the undo stack via AddItemCmd so Ctrl+Z
        # undoes the paste. AddItemCmd.do parents to the scene + wires
        # signals, so no extra scene-management is needed here.
        item = deserialise(d)
        self.push(AddItemCmd(self, self._current_page, item))
        # Select the freshly-pasted item so the user can immediately drag,
        # resize, or recolour it without an explicit re-click. Clear any
        # previous selection first so we're not adding to a multi-select.
        self._scene.clearSelection()
        item.setSelected(True)

    # ── Selection / tool → properties panel swap ─────────────────────────────
    def _on_selection_changed(self) -> None:
        """Selection changed → re-evaluate which props panel to show."""
        # If the box being edited lost its selection (clicked elsewhere,
        # rubber-band, programmatic clear), its edit session is over —
        # _stop_text_editing commits the typed burst as one EditTextCmd.
        if (
            self._editing_item is not None
            and self._editing_item not in self._scene.selectedItems()
        ):
            self._stop_text_editing()
        # Commit any pending typing BEFORE the selection state flips so
        # the EditTextCmd records the state of the previously-selected
        # text box (not whatever the new selection is, if it's also a
        # TextBoxItem).
        self._commit_pending_text_edits()
        self._refresh_props_panel()

    def _refresh_props_panel(self) -> None:
        """Single source of truth for which props panel occupies the right rail.

        Priority order:

        1. If exactly one TextBoxItem is selected → text props panel.
           (Selection wins over tool default — selecting a text box while
           the Pen tool is active still shows the text panel, per the
           Phase 5 integration spec.)
        2. Else if exactly one ImageItem is selected → image props panel
           (Replace + rotation). Selection wins over the image-tool panel
           so the user can immediately tweak rotation after dropping in
           the image, without having to switch tools.
        3. Else if the active tool is "shapes" → shapes props panel.
        4. Else if the active tool is "pen" → pen props panel.
        5. Else if the active tool is "image" → image-tool panel
           ("Choose image…" entry point).
        6. Else → empty placeholder so the rail layout stays stable.

        Tool panels (pen / shapes / image) are tool-level entry points with
        no item-specific binding — they either mutate state on the EditView
        (pen / shapes) or open a dialog to add a new item (image).

        Always swaps exactly one widget: figure out the new widget, remove +
        delete the old one, insert the new one. (An earlier version of the
        text-only branch in the plan did the swap twice — empty placeholder
        then panel — leaking two QWidgets per change. We avoid that here.)
        """
        # Local import keeps edit_items lazy (avoids any future circulars).
        from .edit_items import ImageItem, TextBoxItem

        sel = self._scene.selectedItems()
        if len(sel) == 1 and isinstance(sel[0], TextBoxItem):
            new_panel: QWidget = _TextPropertiesPanel(self, sel[0], self._palette)
        elif len(sel) == 1 and isinstance(sel[0], ImageItem):
            new_panel = _ImagePropertiesPanel(self, sel[0], self._palette)
        elif self._active_tool == "shapes":
            new_panel = _ShapesPropertiesPanel(self, self._palette)
        elif self._active_tool == "pen":
            new_panel = _PenPropertiesPanel(self, self._palette)
        elif self._active_tool == "image":
            new_panel = _ImageToolPanel(self, self._palette)
        elif self._active_tool == "signature":
            new_panel = _SignatureToolPanel(self, self._palette)
        else:
            new_panel = QWidget(self._palette)

        # Single, clean swap. layout.replaceWidget would also work, but
        # remove + delete + add is unambiguous about widget lifetimes.
        layout = self._palette.layout()
        old = self._props_panel
        if old is not None:
            layout.removeWidget(old)
            old.deleteLater()
        self._props_panel = new_panel
        layout.addWidget(new_panel, 1)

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
        # Default to width-fit after opening — the whole first page is the
        # most useful starting view, and this also resets whatever zoom the
        # previous document was left at. Done after _render_current_page so
        # it overrides the fitInView call inside it (which fits BOTH axes
        # and doesn't sync the zoom label). Falls back to 100% if the
        # viewport hasn't been laid out yet (degenerate width), since
        # _on_zoom_fit bails without touching the transform in that case.
        self._apply_zoom(1.0)
        self._on_zoom_fit()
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

        # We can't `_scene.clear()` here any more — that would delete the
        # QGraphicsObject items still referenced from `self._edits`,
        # leaving dangling C++ pointers behind on the next undo. Instead,
        # remove only items currently parented to the scene without
        # destroying them, so they can be re-added when the user navigates
        # back to their page.
        for it in list(self._scene.items()):
            self._scene.removeItem(it)
        bg = self._scene.addPixmap(pm)
        bg.setZValue(-1000)  # always behind any future edit items
        self._scene.setSceneRect(0, 0, pm.width(), pm.height())
        self._view.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        # Re-add any edit items belonging to the just-rendered page so the
        # user sees their work after a navigation. Items are tracked
        # cross-page on `_edits[page]`, but only the currently-visible
        # page's items are parented to the scene at any given moment.
        for it in self._items_for(self._current_page):
            if it.scene() is None:
                self._scene.addItem(it)

    # ── Zoom ─────────────────────────────────────────────────────────────────
    #
    # Zoom is implemented as a view-side scale transform — we don't re-render
    # the page pixmap at a different DPI on every zoom step. That keeps the
    # zoom interaction cheap (just a transform swap) at the cost of some
    # blurriness when zoomed past 200% or so. Acceptable trade-off for an
    # editor where the user is mainly zooming to place precise edits, not
    # to read tiny text.
    def _apply_zoom(self, new_zoom: float) -> None:
        """Apply a zoom level to the canvas view.

        Clamps `new_zoom` into [0.25, 4.0] (25% to 400%), updates the
        internal `_zoom` state, resets the view's transform and re-applies
        the new scale, and refreshes the toolbar zoom-percentage label.

        Reset-then-scale (rather than `view.scale(delta, delta)` against the
        current transform) is deliberate — it keeps `_zoom` as the single
        source of truth and avoids floating-point drift across many zoom
        steps. It also means `fitInView`'s leftover transform from
        `_render_current_page` gets cleanly overridden the first time we
        zoom, instead of compounding with it.
        """
        # Clamp into [0.25, 4.0]. Past 25% the page is too small to edit;
        # past 400% the on-screen blur (no re-render) becomes objectionable.
        new_zoom = max(0.25, min(4.0, new_zoom))
        self._zoom = new_zoom
        # Reset before applying: transforms are multiplicative in Qt, so
        # without a reset every successive call would compound.
        self._view.resetTransform()
        self._view.scale(new_zoom, new_zoom)
        # Round to whole-percent for the label — sub-percent precision would
        # only ever flicker meaninglessly between e.g. 99% and 100%.
        self._zoom_label.setText(f"{int(round(new_zoom * 100))}%")

    def _on_zoom_in(self) -> None:
        # 1.25 step matches the de-facto browser/Qt convention. Felt pace —
        # not so coarse that the user overshoots, not so fine that they
        # have to mash the button.
        self._apply_zoom(self._zoom * 1.25)

    def _on_zoom_out(self) -> None:
        # Inverse of zoom-in's step so a press-pair returns to the same
        # level (within float epsilon).
        self._apply_zoom(self._zoom / 1.25)

    def _on_zoom_fit(self) -> None:
        """Fit the page width into the viewport's width.

        Width-fit (rather than full-page-fit) matches what most PDF readers
        offer as their "fit" mode — for a portrait-orientation document,
        fitting the height usually leaves a lot of horizontal whitespace,
        whereas fitting width gives the user the largest readable page.
        """
        # No document loaded → nothing to fit. Silently bail rather than
        # crash on a zero-width sceneRect.
        if self._source_path is None:
            return
        sr = self._scene.sceneRect()
        if sr.width() <= 0:
            return
        # Subtract a small margin so the page doesn't touch the viewport's
        # vertical scrollbar / edges. viewport().width() reflects the
        # currently-rendered viewport, accounting for any scrollbar already
        # consumed by the previous zoom level.
        viewport_w = self._view.viewport().width()
        if viewport_w <= 0:
            return
        ratio = viewport_w / sr.width()
        self._apply_zoom(ratio)

    # ── Save flow (Phase 10) ─────────────────────────────────────────────────
    def _serialise_all_pages(self) -> dict[int, list[dict]]:
        """Walk `self._edits` and serialise every item to a plain dict.

        Returns the same shape `backend.pdf_edit.apply_edits` expects:
        `{page_idx: [edit_dict, ...]}`. Pages with no items are omitted —
        the backend's loop already skips empty entries, but leaving them
        out keeps the produced dict tidy and makes round-trip debugging
        (print, eyeball) less noisy.

        Calls `_commit_pending_text_edits` first so an in-flight typing
        burst (which lives only on the TextBoxItem until a coalesce point)
        is reflected in the per-item state we read here. Skipping that
        commit would silently drop the user's last few keystrokes from
        the saved PDF — see Phase 8 for the coalescing model.
        """
        # Local import — same rationale as elsewhere in this file: keeps
        # the import graph at module-load time minimal and dodges any
        # future cycle risk between edit.py ↔ edit_items.py.
        from . import edit_items

        # Flush in-flight typing into the per-item state before we read it.
        self._commit_pending_text_edits()

        out: dict[int, list[dict]] = {}
        for page, items in self._edits.items():
            if not items:
                # Cleaner output — backend ignores empty pages anyway.
                continue
            out[page] = [edit_items.serialise(it) for it in items]
        return out

    def _enrich_for_backend(
        self, edits: dict[int, list[dict]]
    ) -> dict[int, list[dict]]:
        """Add `font_name` + `font_path` to every text dict.

        The serialiser only carries `font_family` (the user-facing combo-box
        label). The Phase-1 backend's text branch needs the internal font
        name PyMuPDF will register the font under AND a filesystem path to
        the .ttf/.otf — both resolved here from `_FONT_FILE_MAP`. Unknown
        families fall back to Inter, matching the canvas default and
        keeping the save resilient against any future combo-box additions
        that haven't been wired into the map yet.
        """
        # Default tuple — used when a TextBoxItem somehow carries a family
        # outside the bundled set (e.g. a future custom-font feature, or a
        # malformed clipboard paste).
        default = _FONT_FILE_MAP["Inter"]
        # In-place mutation is fine here: the caller built the dict for
        # this exact purpose and doesn't reuse it.
        for items in edits.values():
            for d in items:
                if d.get("kind") != "text":
                    continue
                family = d.get("font_family", "Inter")
                name, path = _FONT_FILE_MAP.get(family, default)
                d["font_name"] = name
                d["font_path"] = path
        return edits

    def _on_save_clicked(self) -> None:
        """Pick an output path, kick off `_SaveWorker`, disable Save."""
        # Defensive guard — the Save button is enabled only after a PDF is
        # opened (Phase 2), so this should never trigger in practice. Keep
        # it as a no-op so any future code path that mistakenly invokes
        # this handler before _open_pdf doesn't crash.
        if self._source_path is None:
            return
        # A previous save is still running — tell the user instead of racing
        # a second worker against the same source document.
        if self._save_worker is not None and self._save_worker.isRunning():
            show_toast(self, "A save is already in progress…", kind="error")
            return

        # Suggest "<source_stem>_edited.pdf" alongside the source. Saving
        # next to the source is the predictable default; the user can
        # always navigate elsewhere in the dialog if they want to.
        src = Path(self._source_path)
        suggested = str(src.with_name(f"{src.stem}_edited.pdf"))

        dst, _ = QFileDialog.getSaveFileName(
            self,
            "Save Edited PDF As",
            suggested,
            "PDF (*.pdf)",
        )
        if not dst:
            # User cancelled the dialog — nothing to do.
            return

        # Build the edits payload before spinning up the thread so any
        # serialisation error (shouldn't happen, but defensive) surfaces
        # synchronously rather than as a worker `failed` signal.
        edits = self._enrich_for_backend(self._serialise_all_pages())

        # Pre-flight the font files every text edit references. PyMuPDF's
        # "font not found"-style error deep inside the worker is much less
        # actionable than naming the missing path up front — and aborting
        # here leaves the Save button enabled for a retry.
        for items in edits.values():
            for d in items:
                if d.get("kind") == "text" and not Path(d["font_path"]).exists():
                    show_toast(
                        self,
                        f"Font file missing: {d['font_path']}",
                        kind="error",
                    )
                    return

        # Disable Save while the worker runs to prevent re-entrant clicks
        # from launching a second concurrent save against the same source
        # (which would race fitz on the read side).
        self._save_btn.setEnabled(False)

        worker = _SaveWorker(self._source_path, edits, dst)
        worker.done.connect(self._on_save_done)
        worker.failed.connect(self._on_save_failed)
        # Belt-and-braces: `finished` fires when the thread exits no matter
        # what happened inside run(), so the Save button can never get stuck
        # disabled even if neither done nor failed was emitted.
        worker.finished.connect(lambda: self._save_btn.setEnabled(True))
        # Stash on `self` so Python doesn't GC the QThread mid-run — losing
        # the only reference would tear the thread down before run() returns.
        self._save_worker = worker
        worker.start()

    def _on_save_done(self, dst: str) -> None:
        """Worker finished cleanly — re-enable Save and toast the path."""
        self._save_btn.setEnabled(True)
        show_toast(self, f"Saved: {dst}", kind="success")

    def _on_save_failed(self, msg: str) -> None:
        """Worker raised — re-enable Save and toast the error string."""
        self._save_btn.setEnabled(True)
        show_toast(self, f"Save failed: {msg}", kind="error")
