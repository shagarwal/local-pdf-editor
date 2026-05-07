"""
Command pattern for the EditView's undo / redo stack.

Every mutation that the user can undo lives behind one of the concrete
`EditCommand` subclasses below. The EditView's `push(cmd)` method runs the
command immediately, appends it to the undo stack, and clears the redo
stack — Ctrl+Z then pops it back off and calls `undo()`, Ctrl+Y / Ctrl+Y /
Ctrl+Shift+Z replays it.

Each command captures `page` (the 0-based index of the page it relates to)
so the EditView can jump back to the correct page before applying do/undo
when the user has navigated elsewhere. Commands NEVER hold a reference to
the QGraphicsScene directly — they go through the EditView so cross-page
behaviour stays in one place.

`set_rect` / `setPos` mutations from undo/redo would naturally re-fire the
EditableItem's `rect_changed` / `pos_changed` signals (which the EditView
listens to in order to push fresh commands). To prevent infinite loops, the
EditView toggles a `_in_undo_apply` flag on the view AND the affected item
around each do/undo call — the signal handlers check this flag and skip
pushing recursive commands while it's set.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF


class EditCommand:
    """Base class. Subclasses override `do` / `undo` and set `page`."""

    page: int = 0

    def do(self) -> None:
        raise NotImplementedError

    def undo(self) -> None:
        raise NotImplementedError


class AddItemCmd(EditCommand):
    """Add a freshly-created item to a page.

    The item is constructed by the caller (text/stroke/shape/image creation
    paths in edit.py) BEFORE this command runs — `do()` is responsible for
    appending it to the per-page edit list and parenting it onto the live
    QGraphicsScene if the page is currently visible.
    """

    def __init__(self, view, page: int, item) -> None:
        self.view = view
        self.page = page
        self.item = item

    def do(self) -> None:
        items = self.view._items_for(self.page)
        if self.item not in items:
            items.append(self.item)
        # Only parent to the scene if we're currently looking at this page —
        # otherwise the item lives only in the per-page list until the user
        # navigates back, at which point _render_current_page re-adds it.
        if self.view._current_page == self.page and self.item.scene() is None:
            self.view._scene.addItem(self.item)
        # Wire up the per-item signal hooks so subsequent move / resize
        # gestures generate their own commands. Idempotent — calling it a
        # second time after redo doesn't double-connect because the EditView
        # method tracks already-wired items.
        self.view._wire_item_signals(self.item)

    def undo(self) -> None:
        items = self.view._items_for(self.page)
        if self.item in items:
            items.remove(self.item)
        if (
            self.view._current_page == self.page
            and self.item.scene() is not None
        ):
            self.view._scene.removeItem(self.item)


class RemoveItemCmd(EditCommand):
    """Remove an existing item from a page.

    Used by the Delete-key handler. The item stays alive (Python refs in the
    command + per-page list keep it from being garbage collected) so undo
    can simply re-parent it onto the scene.
    """

    def __init__(self, view, page: int, item) -> None:
        self.view = view
        self.page = page
        self.item = item

    def do(self) -> None:
        items = self.view._items_for(self.page)
        if self.item in items:
            items.remove(self.item)
        if (
            self.view._current_page == self.page
            and self.item.scene() is not None
        ):
            self.view._scene.removeItem(self.item)

    def undo(self) -> None:
        items = self.view._items_for(self.page)
        if self.item not in items:
            items.append(self.item)
        if self.view._current_page == self.page and self.item.scene() is None:
            self.view._scene.addItem(self.item)
        # Re-wire signals — the item may have been removed from the scene
        # but the connection survives Qt-side; this is defensive in case
        # the item has been re-instantiated by a future serialisation path.
        self.view._wire_item_signals(self.item)


class MoveItemCmd(EditCommand):
    """Translate an item from one position to another.

    Built on top of QGraphicsItem.setPos so it works for every EditableItem
    subclass without per-kind logic. Old/new positions are copied at
    construction so callers can freely mutate their originals afterward.
    """

    def __init__(
        self, view, page: int, item, old_pos: QPointF, new_pos: QPointF
    ) -> None:
        self.view = view
        self.page = page
        self.item = item
        self.old_pos = QPointF(old_pos)
        self.new_pos = QPointF(new_pos)

    def do(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.setPos(self.new_pos)
        finally:
            self.item._in_undo_apply = False

    def undo(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.setPos(self.old_pos)
        finally:
            self.item._in_undo_apply = False


class ResizeItemCmd(EditCommand):
    """Change an item's bounding rect.

    `EditableItem.set_rect` re-fires `rect_changed` only on user-driven
    drags (the press/release pair), so simply calling it here does NOT
    re-enter the command stack — but we set the flag anyway so a future
    refactor that lifts the signal up to set_rect itself is safe.
    """

    def __init__(
        self, view, page: int, item, old_rect: QRectF, new_rect: QRectF
    ) -> None:
        self.view = view
        self.page = page
        self.item = item
        self.old_rect = QRectF(old_rect)
        self.new_rect = QRectF(new_rect)

    def do(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.set_rect(self.new_rect)
        finally:
            self.item._in_undo_apply = False

    def undo(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.set_rect(self.old_rect)
        finally:
            self.item._in_undo_apply = False


class EditTextCmd(EditCommand):
    """Replace a TextBoxItem's text content.

    Coalesced at the EditView level — typing a 30-char word produces ONE
    EditTextCmd (old="" / new="hello world…") rather than 30, by buffering
    the pre-edit text on the first keystroke and committing on
    selection-change / page-switch / tool-change.
    """

    def __init__(
        self, view, page: int, item, old_text: str, new_text: str
    ) -> None:
        self.view = view
        self.page = page
        self.item = item
        self.old_text = old_text
        self.new_text = new_text

    def do(self) -> None:
        self.item.set_text(self.new_text)

    def undo(self) -> None:
        self.item.set_text(self.old_text)


class StylePropCmd(EditCommand):
    """Generic single-property mutation on a selected item.

    Wraps any `setter(value)` call (font family, font size, colour, stroke
    width, fill, etc.) along with its old + new values. The setter is a
    bound method on the item — callers in the props panels capture
    `item.set_color`, `item.set_font_size_pt`, etc. and pass it through.
    """

    def __init__(
        self, view, page: int, item, attr_setter, old_value: Any, new_value: Any
    ) -> None:
        self.view = view
        self.page = page
        self.item = item
        self.setter = attr_setter
        self.old = old_value
        self.new = new_value

    def do(self) -> None:
        self.setter(self.new)

    def undo(self) -> None:
        self.setter(self.old)


class RotateItemCmd(EditCommand):
    """Change an ImageItem's rotation in degrees.

    Rotation isn't a rect mutation, so ResizeItemCmd doesn't cover it
    cleanly — and the rotation drag (in ImageItem.mouseReleaseEvent) wraps
    the whole gesture, so we get one command per drag rather than one per
    angular step.
    """

    def __init__(
        self, view, page: int, item, old_deg: float, new_deg: float
    ) -> None:
        self.view = view
        self.page = page
        self.item = item
        self.old_deg = float(old_deg)
        self.new_deg = float(new_deg)

    def do(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.set_rotation_deg(self.new_deg)
        finally:
            self.item._in_undo_apply = False

    def undo(self) -> None:
        self.item._in_undo_apply = True
        try:
            self.item.set_rotation_deg(self.old_deg)
        finally:
            self.item._in_undo_apply = False
