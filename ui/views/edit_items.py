"""
Base class + resize handles shared by every editable item on the canvas.

Subclasses (TextBoxItem, StrokeItem, ShapeItem, ImageItem — added in later
phases) override `paint_content(painter, rect)` to draw their content inside
`self._rect`. The base class owns the bounding rect, selection state, the
eight resize handles, and (in Task 3.2) the drag-to-resize gesture.

We inherit from `QGraphicsObject` rather than `QGraphicsItem` so the class
can declare a `Signal` (`rect_changed`, added in Task 3.2). The trade-off is
slightly more memory per item, which is fine — we expect tens of items per
page, not thousands.
"""
from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTextOption,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsSceneHoverEvent,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)

from .. import tokens


# Side length (px) of each square resize handle. Also used as the hit-test
# radius in Task 3.2 — keeping it as one constant means a tweak in either
# place doesn't drift from the other.
HANDLE_SIZE = 8

# Vertical offset (px) from the top edge of an ImageItem's rect up to the
# centre of its rotation handle. Far enough above the corner handles that
# the user can grab it without misclicking the NW/N/NE handles, but close
# enough that it stays visually associated with the item.
ROTATION_HANDLE_OFFSET = 20


class EditableItem(QGraphicsObject):
    """Base for all editable items (text/stroke/shape/image).

    Owns the bounding rect, paints the dashed selection border + 8 handles
    when selected, and exposes `rect()` / `set_rect()` for subclasses that
    need to react to rect changes (e.g. text re-wrap).
    """

    # Subclasses set this to "text" / "stroke" / "shape" / "image". Used in
    # later phases to drive serialisation and dispatch.
    KIND: str = "abstract"

    # Emitted on mouse-release at the end of a resize gesture. Carries
    # (old_rect, new_rect) so the Phase-8 command stack can wrap a single
    # ResizeItemCmd around the whole drag instead of one per pixel.
    rect_changed = Signal(QRectF, QRectF)

    # Emitted on mouse-release at the end of a move gesture iff the item's
    # position actually changed since press. (old_pos, new_pos). Same
    # rationale as rect_changed — one MoveItemCmd per drag, not per pixel.
    pos_changed = Signal(QPointF, QPointF)

    def __init__(self, rect: QRectF, parent: Optional[QGraphicsItem] = None) -> None:
        super().__init__(parent)
        self._rect = QRectF(rect)
        # Drag-resize state. `_drag_handle` is the index of the handle being
        # dragged (0..7) or None if no resize is in progress. `_drag_start_rect`
        # captures the rect at mouse-press so we can emit a clean (old, new)
        # pair on release without sampling intermediate states.
        self._drag_handle: Optional[int] = None
        self._drag_start_rect: Optional[QRectF] = None
        # Hover indicator state — flipped by hoverEnter/Leave below. Drives a
        # faint border in `paint()` so the user can find their items on a
        # busy page without having to click around blindly. Distinct from the
        # selection chrome (dashed border + handles), which only shows when
        # `isSelected()` is true.
        self._hovered: bool = False
        # Pre-press position captured at mousePressEvent — compared against
        # `self.pos()` at mouseReleaseEvent so the view can tell a real
        # move gesture from a click that didn't move. `None` when no press
        # is in flight; `QPointF` while a press is being held.
        self._pre_press_pos: Optional[QPointF] = None
        # Re-entry guard for undo/redo. Set to True by command do/undo
        # bodies before they call set_rect / setPos / set_rotation_deg, so
        # the corresponding *_changed signal handlers in EditView can skip
        # pushing a recursive command. False at all other times.
        self._in_undo_apply: bool = False
        # Standard QGraphicsItem flags: selectable + movable, and notify on
        # geometry changes so subclasses can override `itemChange` later.
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        # Hover events let future subclasses change the cursor over handles.
        self.setAcceptHoverEvents(True)

    # ── Geometry ─────────────────────────────────────────────────────────────
    def boundingRect(self) -> QRectF:
        # Inflate by HANDLE_SIZE on every side so the resize handles drawn
        # outside `self._rect` aren't clipped by the scene's bounding-rect
        # tracking. Without this, dragging a corner can leave handle ghosts
        # behind on screen.
        m = HANDLE_SIZE
        r = self._rect
        return QRectF(r.x() - m, r.y() - m, r.width() + 2 * m, r.height() + 2 * m)

    def rect(self) -> QRectF:
        # Return a copy — callers must not mutate the internal rect directly,
        # because that would skip prepareGeometryChange().
        return QRectF(self._rect)

    def set_rect(self, r: QRectF) -> None:
        # prepareGeometryChange() is mandatory before changing boundingRect();
        # skipping it leaves stale paint regions in the scene's BSP index.
        self.prepareGeometryChange()
        self._rect = QRectF(r)
        self.update()

    # ── Painting ─────────────────────────────────────────────────────────────
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget = None,
    ) -> None:
        # Subclass content first, then selection chrome on top so the dashed
        # border + handles are never hidden behind the painted content.
        painter.save()
        self.paint_content(painter, self._rect)
        painter.restore()

        # Faint hover border — only when hovered AND not selected (selection
        # chrome takes priority and already makes the item findable). Drawn
        # before the selection branch so even the brief paint where both
        # flags would be true isn't visually muddled.
        if self._hovered and not self.isSelected():
            col = QColor(tokens.HANDLE_BLUE)
            col.setAlphaF(0.5)
            pen = QPen(col)
            pen.setWidth(1)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)

        if self.isSelected():
            self._paint_selection(painter)

    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        """Subclasses override to render their content inside `rect`."""
        pass

    def _paint_selection(self, painter: QPainter) -> None:
        # Dashed selection border — soft blue at 1px so it reads against any
        # underlying page content without dominating it.
        pen = QPen(QColor(tokens.HANDLE_BLUE))
        pen.setWidth(1)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)

        # Eight solid handles (NW, N, NE, E, SE, S, SW, W). Filled, no border —
        # easier to hit-test against in Task 3.2.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(tokens.HANDLE_BLUE)))
        for p in self._handle_centres():
            painter.drawRect(
                QRectF(
                    p.x() - HANDLE_SIZE / 2,
                    p.y() - HANDLE_SIZE / 2,
                    HANDLE_SIZE,
                    HANDLE_SIZE,
                )
            )

    def _handle_centres(self) -> list[QPointF]:
        """Centre points of the 8 resize handles, in handle-index order.

        Index order matches the dispatch table in `_resize_to` (Task 3.2):
        0=NW, 1=N, 2=NE, 3=E, 4=SE, 5=S, 6=SW, 7=W.
        """
        r = self._rect
        cx = r.x() + r.width() / 2
        cy = r.y() + r.height() / 2
        return [
            QPointF(r.x(), r.y()),                              # 0 NW
            QPointF(cx, r.y()),                                 # 1 N
            QPointF(r.x() + r.width(), r.y()),                  # 2 NE
            QPointF(r.x() + r.width(), cy),                     # 3 E
            QPointF(r.x() + r.width(), r.y() + r.height()),     # 4 SE
            QPointF(cx, r.y() + r.height()),                    # 5 S
            QPointF(r.x(), r.y() + r.height()),                 # 6 SW
            QPointF(r.x(), cy),                                 # 7 W
        ]

    # ── Hit-testing + drag-resize ────────────────────────────────────────────
    def _hit_handle(self, scene_point: QPointF) -> Optional[int]:
        """Return the handle index (0..7) under `scene_point`, or None.

        Uses a square hit region of HANDLE_SIZE on each side of the centre —
        slightly larger than the visible handle (which is HANDLE_SIZE square
        centred on the same point) to make grabbing easier for the user.
        """
        item_pt = self.mapFromScene(scene_point)
        for i, c in enumerate(self._handle_centres()):
            if (
                abs(item_pt.x() - c.x()) <= HANDLE_SIZE
                and abs(item_pt.y() - c.y()) <= HANDLE_SIZE
            ):
                return i
        return None

    def mousePressEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # If the press lands on a handle of an already-selected item, start a
        # resize drag and accept the event so the base class doesn't also
        # treat it as a move. Otherwise fall through to the default handling
        # (which begins a move drag via ItemIsMovable).
        if self.isSelected():
            h = self._hit_handle(e.scenePos())
            if h is not None:
                self._drag_handle = h
                self._drag_start_rect = QRectF(self._rect)
                e.accept()
                return
        # Body press → potential move drag. Capture the pre-press position
        # so mouseReleaseEvent can tell whether to emit pos_changed (which
        # the EditView wraps into a MoveItemCmd). Captured even when not
        # selected so a click-to-select-and-drag still records the move.
        self._pre_press_pos = QPointF(self.pos())
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # Resize drag in progress — translate the cursor's scene position into
        # this item's local coordinates and apply it to the dragged handle.
        # Holding Shift locks the aspect ratio to whatever the rect was at
        # press time. Standard convention in image editors and the natural
        # gesture for "resize this picture but don't squash it".
        if self._drag_handle is not None:
            keep_ratio = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._resize_to(
                self._drag_handle,
                self.mapFromScene(e.scenePos()),
                keep_ratio=keep_ratio,
            )
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # End-of-resize: emit (old, new) once for the whole gesture so the
        # command stack gets a single coalesced ResizeItemCmd. Skip the emit
        # if the user pressed but didn't actually drag (rect unchanged).
        if self._drag_handle is not None:
            new_rect = QRectF(self._rect)
            self._drag_handle = None
            start_rect = self._drag_start_rect
            self._drag_start_rect = None
            if start_rect is not None and new_rect != start_rect:
                self.rect_changed.emit(start_rect, new_rect)
            # A resize gesture is *not* a move — the body of the item never
            # moved through the press, so clear the pre-press position to
            # avoid a stray pos_changed emit on the next normal release.
            self._pre_press_pos = None
            return
        # End-of-move: if the body was pressed-and-released and the position
        # actually changed, emit pos_changed so the EditView can wrap the
        # whole drag in a single MoveItemCmd. Compared with QPointF
        # equality (exact float compare) — a sub-pixel "move" still counts
        # as a move and produces an undo entry, which is the expected
        # behaviour for any geometry editor.
        pre = self._pre_press_pos
        self._pre_press_pos = None
        super().mouseReleaseEvent(e)
        if pre is not None and self.pos() != pre:
            self.pos_changed.emit(pre, QPointF(self.pos()))

    # ── Hover cursor feedback ────────────────────────────────────────────────
    # Why on the base class: every editable item shares the same handle layout
    # (corners + sides) and the same "drag the body to move" semantics. The
    # ImageItem subclass adds a rotation handle, so it overrides this method
    # to extend (not replace) the cursor mapping below.
    #
    # These overrides only mutate the *visual* cursor; they don't touch
    # `_drag_handle` or any drag state, so the existing mousePress/Move/Release
    # resize logic is unaffected.
    def hoverEnterEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        # Mark hovered + repaint so the faint border in `paint()` shows up.
        # Cursor is set in hoverMoveEvent (which fires immediately after
        # hoverEnter), so we don't bother setting it here too.
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverMoveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        h = self._hit_handle(event.scenePos())
        # Diagonal handles use the matching diagonal cursor; axis-aligned
        # handles (N/S/E/W) use vertical or horizontal arrows. Anything else
        # over the body of the item gets the 4-way move cursor — Qt's
        # convention for "this thing can be dragged in any direction".
        if h == 0 or h == 4:        # NW or SE
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif h == 2 or h == 6:      # NE or SW
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif h == 1 or h == 5:      # N or S
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif h == 3 or h == 7:      # E or W
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif h == "rotation":       # only ImageItem returns this
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        # Reset to whatever the parent view's cursor is — leaving a stale
        # cursor set would make every empty-canvas hover look like a move
        # gesture is available.
        self.unsetCursor()
        # Drop the hover indicator + repaint to remove the faint border.
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def _resize_to(
        self,
        handle: int,
        item_pt: QPointF,
        keep_ratio: bool = False,
    ) -> None:
        """Update `self._rect` so the dragged handle follows `item_pt`.

        Uses QRectF's setTopLeft / setTopRight / etc. helpers so opposite
        corners stay anchored — this is what makes a resize feel "natural"
        rather than translating the whole rect.

        When `keep_ratio` is True (Shift held during the drag), the rect's
        aspect ratio is locked to the press-time aspect. The opposite
        corner stays pinned, and the handle's "free" dimension becomes
        whichever of the two axes the cursor moved further along.
        """
        r = QRectF(self._rect)
        if handle == 0:        # NW
            r.setTopLeft(item_pt)
        elif handle == 1:      # N
            r.setTop(item_pt.y())
        elif handle == 2:      # NE
            r.setTopRight(item_pt)
        elif handle == 3:      # E
            r.setRight(item_pt.x())
        elif handle == 4:      # SE
            r.setBottomRight(item_pt)
        elif handle == 5:      # S
            r.setBottom(item_pt.y())
        elif handle == 6:      # SW
            r.setBottomLeft(item_pt)
        elif handle == 7:      # W
            r.setLeft(item_pt.x())

        if keep_ratio and self._drag_start_rect is not None:
            r = self._lock_aspect(handle, r, self._drag_start_rect)

        # Enforce a 10px minimum on each axis. Without this, a fast inward
        # drag can flip the rect (negative w/h), which paints inverted and
        # confuses hit-testing.
        if r.width() < 10:
            r.setWidth(10)
        if r.height() < 10:
            r.setHeight(10)
        self.set_rect(r)

    @staticmethod
    def _lock_aspect(handle: int, r: QRectF, start: QRectF) -> QRectF:
        """Re-shape `r` so its aspect ratio matches `start`'s.

        The corner opposite the dragged handle stays pinned. For corner
        handles we pick whichever of the two new dimensions implies the
        larger box and grow the other axis to match — this matches the
        Photoshop/Figma convention where the user can drag past the
        natural ratio in either direction without the rect snapping
        sideways. For edge handles (N/S/E/W) we drive the orthogonal
        axis purely from the dragged one so the user gets the same lock.
        """
        ar = start.width() / max(start.height(), 1.0)
        # Anchor = corner opposite the dragged handle.
        anchors = {
            0: start.bottomRight(),  # NW dragged → anchor SE
            2: start.bottomLeft(),   # NE → SW
            4: start.topLeft(),      # SE → NW
            6: start.topRight(),     # SW → NE
            1: None, 3: None, 5: None, 7: None,
        }
        anchor = anchors.get(handle)

        if handle in (0, 2, 4, 6) and anchor is not None:
            # Corner: use whichever new dim implies the larger box.
            new_w = abs(r.width())
            new_h = abs(r.height())
            if new_w / max(new_h, 1.0) > ar:
                new_h = new_w / ar
            else:
                new_w = new_h * ar
            # The rect extends LEFT of the anchor when a left-side handle
            # (NW / SW) is dragged — the anchor is then the rect's right
            # edge — and UP from the anchor for a top-side handle (NW / NE).
            # (These conditions were previously inverted, which snapped the
            # locked rect to the wrong side of the anchor and made
            # Shift-resize appear to ignore the aspect lock entirely.)
            x0 = anchor.x() - new_w if handle in (0, 6) else anchor.x()
            y0 = anchor.y() - new_h if handle in (0, 2) else anchor.y()
            return QRectF(x0, y0, new_w, new_h)

        # Edge: derive the orthogonal axis from the dragged one, anchor
        # the rect's centre on the unmoved axis so it grows symmetrically.
        if handle in (1, 5):  # N / S — height changes, width follows
            new_h = abs(r.height())
            new_w = new_h * ar
            cx = (start.x() + start.right()) / 2
            y0 = r.y()
            return QRectF(cx - new_w / 2, y0, new_w, new_h)
        if handle in (3, 7):  # E / W — width changes, height follows
            new_w = abs(r.width())
            new_h = new_w / ar
            cy = (start.y() + start.bottom()) / 2
            x0 = r.x()
            return QRectF(x0, cy - new_h / 2, new_w, new_h)
        return r


class TextBoxItem(EditableItem):
    """A rectangular text box.

    The user types into this via the canvas's keyPressEvent (handled in
    `_Canvas.keyPressEvent` in edit.py) — we don't host a QGraphicsTextItem
    or otherwise become an editable native widget. The model is a single
    string; `paint_content` either renders the wrapped string in the chosen
    font/size/colour, or — when the string is empty — paints a faint dashed
    border so the user can still see the box's bounds.

    Font weight + italic are stored on the item (Phase 4 doesn't expose UI
    controls for them, but the serialisation in Phase 9/10 will round-trip
    them, so the accessors are here from day one to avoid a follow-up
    schema migration).
    """

    KIND = "text"

    def __init__(self, rect: QRectF, parent: Optional[QGraphicsItem] = None) -> None:
        super().__init__(rect, parent)
        # Initial state. Inter is the default to match Folio's primary UI face;
        # 14pt is a reasonable middle-of-the-road body size for an annotation.
        self._text: str = ""
        self._font_family: str = "Inter"
        self._font_size_pt: float = 14
        self._font_weight: QFont.Weight = QFont.Weight.Normal
        self._italic: bool = False
        # Copy the QColor — tokens.INK is a hex string, so wrap it in QColor.
        # Later phases (properties panel) hand us a QColor directly; we copy
        # there too so callers can't mutate our internal state through their
        # own reference.
        self._color = QColor(tokens.INK)
        # Text-edit mode state. `_editing` is True only while this box is the
        # EditView's active edit target (entered by double-click, by creating
        # a fresh box, or by typing with the box selected); the caret is only
        # painted in this mode, so "selected" and "editing" read differently
        # on screen. `_cursor` is a character index into `_text` (0..len) —
        # insertion/deletion happen at this index, and the arrow keys move it.
        self._editing: bool = False
        self._cursor: int = 0

    # ── Accessors ────────────────────────────────────────────────────────────
    # Each setter calls update() so the scene repaints immediately. Used both
    # by direct interaction (keyPressEvent) and by the properties panel.
    def text(self) -> str:
        return self._text

    def set_text(self, t: str) -> None:
        self._text = t
        # Clamp the caret — undo/redo can replace the text with a shorter
        # string while this box is still in edit mode, and a cursor index
        # past the end would crash the next insert.
        self._cursor = min(self._cursor, len(t))
        self.update()

    # ── Edit mode + caret ────────────────────────────────────────────────────
    def is_editing(self) -> bool:
        return self._editing

    def set_editing(self, editing: bool) -> None:
        if self._editing == editing:
            return
        self._editing = editing
        self.update()

    def cursor_pos(self) -> int:
        return self._cursor

    def set_cursor_pos(self, pos: int) -> None:
        self._cursor = max(0, min(len(self._text), int(pos)))
        self.update()

    def insert_at_cursor(self, s: str) -> None:
        c = self._cursor
        self.set_text(self._text[:c] + s + self._text[c:])
        self.set_cursor_pos(c + len(s))

    def backspace_at_cursor(self) -> None:
        c = self._cursor
        if c <= 0:
            return
        self.set_text(self._text[:c - 1] + self._text[c:])
        self.set_cursor_pos(c - 1)

    def delete_at_cursor(self) -> None:
        c = self._cursor
        if c >= len(self._text):
            return
        self.set_text(self._text[:c] + self._text[c + 1:])
        # Cursor stays put — the character after it was removed.
        self.update()

    def _cursor_row_col(self) -> tuple[int, int]:
        """(row, column) of the caret, counting explicit \\n breaks only.

        Soft wraps introduced by QPainter's word-wrap are invisible to this
        calculation — same "good enough" trade-off as the caret painting."""
        before = self._text[:self._cursor].split("\n")
        return len(before) - 1, len(before[-1])

    def _index_for_row_col(self, row: int, col: int) -> int:
        """Character index for a (row, column) pair, clamping both axes."""
        lines = self._text.split("\n")
        row = max(0, min(len(lines) - 1, row))
        col = max(0, min(len(lines[row]), col))
        # +1 per preceding line accounts for the \n separators themselves.
        return sum(len(l) + 1 for l in lines[:row]) + col

    def move_cursor_vertical(self, delta_rows: int) -> None:
        """Move the caret up/down by `delta_rows`, keeping the column where
        possible (clamped to the target line's length — the convention every
        text editor follows)."""
        row, col = self._cursor_row_col()
        self.set_cursor_pos(self._index_for_row_col(row + delta_rows, col))

    def move_cursor_line_edge(self, end: bool) -> None:
        """Home/End — jump to the start or end of the caret's current line."""
        row, col = self._cursor_row_col()
        lines = self._text.split("\n")
        self.set_cursor_pos(
            self._index_for_row_col(row, len(lines[row]) if end else 0)
        )

    def font_family(self) -> str:
        return self._font_family

    def set_font_family(self, f: str) -> None:
        self._font_family = f
        self.update()

    def font_size_pt(self) -> float:
        return self._font_size_pt

    def set_font_size_pt(self, s: float) -> None:
        self._font_size_pt = float(s)
        self.update()

    def color(self) -> QColor:
        # Hand back a copy so the caller's mutations don't leak in.
        return QColor(self._color)

    def set_color(self, c: QColor) -> None:
        self._color = QColor(c)
        self.update()

    # ── Painting ─────────────────────────────────────────────────────────────
    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        # Build the QFont once up here (used by both the empty-text caret
        # placement and the text-rendering branch below). Cheap to construct
        # and avoids needing a cached font invalidation on every set_font_*.
        font = QFont(self._font_family)
        font.setPointSizeF(self._font_size_pt)
        font.setWeight(self._font_weight)
        font.setItalic(self._italic)

        # Empty text → faint dashed border so the user can still find/select
        # an empty box (e.g. after click-to-create but before typing). We use
        # INK_3 (muted) instead of HANDLE_BLUE so this doesn't read as
        # "selected" — the selection chrome is layered on top by the base
        # class's paint().
        if not self._text:
            painter.setPen(QPen(QColor(tokens.INK_3), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            # Caret on an empty box being edited: anchor at top-left with a
            # small inset so the typing position is obviously inside the
            # box rather than touching the dashed border. Static (no
            # blink) — adding a QTimer per item just to flash a 1px line
            # would be a lot of plumbing for marginal UX benefit.
            if self._editing:
                fm = QFontMetricsF(font)
                line_h = fm.height()
                cx = rect.x() + 2
                cy = rect.y() + 2
                painter.setPen(QPen(QColor(self._color), 1))
                painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + line_h))
            return

        painter.setFont(font)
        painter.setPen(self._color)
        # Word-wrap inside the rect. Multi-line strings (\n from Enter key)
        # also work because QPainter.drawText with a rect respects \n.
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WordWrap)
        painter.drawText(rect, self._text, opt)

        # Caret at the cursor position — only while in edit mode, so a
        # selected-but-not-editing box (arrow keys move the box) is visually
        # distinct from an editing box (arrow keys move the caret). We
        # compute the position from the *raw* string (split on \n) rather
        # than from QPainter's wrapped layout — the user can't trigger a
        # soft wrap without typing past the right edge, and once they do,
        # drawText's wrapping makes the caret position diverge from our
        # calculation anyway. A "good enough" caret beats no caret.
        if self._editing:
            fm = QFontMetricsF(font)
            line_h = fm.height()
            row, _col = self._cursor_row_col()
            line_before_caret = self._text[:self._cursor].split("\n")[-1]
            cx = rect.x() + fm.horizontalAdvance(line_before_caret)
            # `row` line-heights down from the top of the rect gets us to
            # the top of the caret's line.
            cy = rect.y() + row * line_h
            painter.setPen(QPen(QColor(self._color), 1))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + line_h))


class StrokeItem(EditableItem):
    """A freehand pen stroke — a polyline of scene-space points.

    Captured by `_Canvas` while the Pen tool is active and the user is
    dragging. The model is a flat list of `QPointF` (no smoothing — the
    design doc mentions Catmull-Rom as a polish item, deferred); the visual
    is a `QPainterPath` connecting the points with rounded caps and joins so
    the stroke reads as a single continuous mark rather than a sequence of
    line segments.

    Bounding rect is the axis-aligned hull of the point cloud, plus a 1-px
    buffer so a perfectly horizontal/vertical stroke (zero height/width)
    still has a non-degenerate rect — important because `boundingRect()` in
    the base class inflates by `HANDLE_SIZE` and Qt's BSP index dislikes
    zero-area items.
    """

    KIND = "stroke"

    def __init__(self, points: list[QPointF], color: QColor, width_pt: float) -> None:
        # Defensive defaults — an empty point list shouldn't crash construction.
        # Falls back to a 1×1 rect at the origin if `points` is empty (callers
        # in _Canvas always pass at least 1 point, but the type allows empty).
        xs = [p.x() for p in points] or [0.0]
        ys = [p.y() for p in points] or [0.0]
        # +1 on each axis prevents a zero-size rect for purely horizontal /
        # vertical strokes; see class docstring.
        rect = QRectF(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
        super().__init__(rect)
        # Copy the input list so external mutations don't leak in. Same for
        # the QColor — we don't want a caller's later .setRed() to retro-edit
        # an already-finalised stroke.
        self._points: list[QPointF] = [QPointF(p) for p in points]
        self._color: QColor = QColor(color)
        self._width: float = float(width_pt)

    # ── Accessors ────────────────────────────────────────────────────────────
    # All return copies so callers can't mutate internal state through the
    # returned reference. Pattern matches TextBoxItem above.
    def points(self) -> list[QPointF]:
        return [QPointF(p) for p in self._points]

    def color(self) -> QColor:
        return QColor(self._color)

    def width_pt(self) -> float:
        return self._width

    # ── Geometry ─────────────────────────────────────────────────────────────
    def boundingRect(self) -> QRectF:
        # The pen paints width/2 either side of the polyline (plus round
        # caps past the endpoints). The base class's HANDLE_SIZE inflation
        # covers that only for widths up to 2×HANDLE_SIZE — a thicker
        # stroke would paint outside the reported rect and smear ghost
        # trails when dragged. +2 covers the antialiasing fringe.
        base = super().boundingRect()
        extra = self._width / 2 + 2 - HANDLE_SIZE
        if extra > 0:
            base = base.adjusted(-extra, -extra, extra, extra)
        return base

    # ── Painting ─────────────────────────────────────────────────────────────
    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        # A single-point stroke (or empty) has no segments to draw — bail early.
        # The base class's selection chrome will still render via paint().
        if len(self._points) < 2:
            return
        pen = QPen(self._color)
        pen.setWidthF(self._width)
        # Round caps + joins make consecutive short segments read as a smooth
        # continuous mark rather than visible kinks at every sample point.
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Build a fresh QPainterPath each paint — the path itself is cheap to
        # construct from a point list, and avoids needing to invalidate a
        # cached path on every (currently rare) mutation.
        path = QPainterPath(self._points[0])
        for p in self._points[1:]:
            path.lineTo(p)
        painter.drawPath(path)


class ShapeItem(EditableItem):
    """A geometric shape — one of seven kinds.

    Stores its bounding rect, the shape kind ("rectangle" / "ellipse" /
    "rounded_rect" / "line" / "arrow" / "triangle" / "star"), stroke colour,
    stroke width (pt), and an optional fill colour (None = unfilled).

    Geometry choices match the backend's `_apply_shape` in `backend/pdf_edit.py`
    so the on-screen preview lines up with the saved PDF:

    - `rounded_rect` corner radius = 15% of the shorter side
    - `arrow` head spread = 25°, head length = max(8, stroke_width * 4)
    - `triangle` is apex-top (apex at top-centre, base on the bottom edge)
    - `star` is 5-point with inner radius = 0.45 × outer radius

    `line` and `arrow` use the rect's diagonal as the actual line direction
    (top-left → bottom-right of the *unnormalised* rect when drawing live;
    once stored on the item we just redraw across whatever rect we have).
    """

    KIND = "shape"

    def __init__(
        self,
        rect: QRectF,
        shape: str,
        stroke: QColor,
        stroke_width_pt: float,
        fill: Optional[QColor],
        parent: Optional[QGraphicsItem] = None,
    ) -> None:
        super().__init__(rect, parent)
        # Copy the inputs — same defensive-copy pattern used elsewhere in this
        # module so a caller mutating their original QColor doesn't retro-edit
        # an already-finalised shape.
        self._shape: str = shape
        self._stroke: QColor = QColor(stroke)
        self._stroke_width: float = float(stroke_width_pt)
        self._fill: Optional[QColor] = QColor(fill) if fill is not None else None

    # ── Accessors ────────────────────────────────────────────────────────────
    # Return copies of the QColors so callers can't mutate internal state.
    def shape_kind(self) -> str:
        return self._shape

    def stroke_color(self) -> QColor:
        return QColor(self._stroke)

    def fill_color(self) -> Optional[QColor]:
        return QColor(self._fill) if self._fill is not None else None

    def stroke_width_pt(self) -> float:
        return self._stroke_width

    # ── Geometry ─────────────────────────────────────────────────────────────
    def boundingRect(self) -> QRectF:
        # Same rationale as StrokeItem: the outline straddles the rect's
        # edge, painting stroke_width/2 outside it, which exceeds the base
        # HANDLE_SIZE inflation for widths past 2×HANDLE_SIZE.
        base = super().boundingRect()
        extra = self._stroke_width / 2 + 2 - HANDLE_SIZE
        if extra > 0:
            base = base.adjusted(-extra, -extra, extra, extra)
        return base

    # ── Painting ─────────────────────────────────────────────────────────────
    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        # Configure pen + brush once; per-kind drawing follows below.
        pen = QPen(self._stroke)
        pen.setWidthF(self._stroke_width)
        # Round caps + joins so line / arrow / star segments don't read as
        # mitred corners — mirrors the lineCap/lineJoin=1 used in the backend
        # for strokes, and makes the canvas preview match more closely.
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if self._fill is not None:
            painter.setBrush(QBrush(self._fill))
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)

        s = self._shape
        if s == "rectangle":
            painter.drawRect(rect)
        elif s == "ellipse":
            painter.drawEllipse(rect)
        elif s == "rounded_rect":
            # 15% of the shorter side — matches backend (`radius=0.15`).
            r = min(rect.width(), rect.height()) * 0.15
            painter.drawRoundedRect(rect, r, r)
        elif s == "line":
            # Diagonal across the rect. Direction (tl→br) doesn't matter
            # visually for a plain line; the arrow case below relies on it.
            painter.drawLine(rect.topLeft(), rect.bottomRight())
        elif s == "arrow":
            # Shaft + filled triangular head at bottom-right.
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            self._paint_arrow_head(painter, rect.topLeft(), rect.bottomRight())
        elif s == "triangle":
            # Apex top-centre; base spans the rect's bottom edge.
            apex = QPointF((rect.x() + rect.right()) / 2, rect.y())
            poly = QPolygonF(
                [
                    apex,
                    QPointF(rect.x(), rect.bottom()),
                    QPointF(rect.right(), rect.bottom()),
                ]
            )
            painter.drawPolygon(poly)
        elif s == "star":
            painter.drawPolygon(self._star_polygon(rect))

    def _paint_arrow_head(
        self, painter: QPainter, p0: QPointF, p1: QPointF
    ) -> None:
        """Draw a small filled triangular head pointing from p0 toward p1.

        Geometry mirrors the backend (`_apply_shape`'s arrow branch): rotate
        two points back from `p1` along the shaft angle by ±25°, then fill
        the resulting triangle with the stroke colour.
        """
        ang = math.atan2(p1.y() - p0.y(), p1.x() - p0.x())
        # Head length scales with stroke width so thick arrows still look
        # proportionate. Floor at 8 so very thin strokes still get a visible
        # head. Matches `max(8.0, width * 4)` in backend.
        head = max(8.0, self._stroke_width * 4)
        spread = math.radians(25)
        a = QPointF(
            p1.x() - head * math.cos(ang - spread),
            p1.y() - head * math.sin(ang - spread),
        )
        b = QPointF(
            p1.x() - head * math.cos(ang + spread),
            p1.y() - head * math.sin(ang + spread),
        )
        # Always fill the head with the stroke colour (regardless of the
        # shape's overall fill) — an outlined-only arrow head reads as a
        # broken arrow.
        painter.setBrush(QBrush(self._stroke))
        painter.drawPolygon(QPolygonF([p1, a, b]))

    def _star_polygon(self, rect: QRectF) -> QPolygonF:
        """Return a 5-point star polygon inscribed in `rect`.

        10 vertices alternating outer/inner radius at 36° increments,
        starting straight up (-π/2). Inner radius is 0.45 × outer radius —
        same ratio used by the backend so the saved PDF matches the preview.
        """
        cx = (rect.x() + rect.right()) / 2
        cy = (rect.y() + rect.bottom()) / 2
        ro = min(rect.width(), rect.height()) / 2
        ri = ro * 0.45
        pts: list[QPointF] = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r = ro if i % 2 == 0 else ri
            pts.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))
        return QPolygonF(pts)


class ImageItem(EditableItem):
    """A raster image (PNG / JPG / BMP / TIFF) placed on the page.

    Stores the original image bytes (so the Phase-10 save flow can pass them
    straight through to the backend without a decode → re-encode round trip,
    which would lose quality on JPEGs) AND a `QPixmap` derived from those
    bytes for on-screen rendering.

    Adds free rotation about the rect centre (no 45° snapping per the design
    decision) via a single rotation handle drawn above the top edge of the
    rect. The handle is hit-tested in `_hit_handle` (which returns the
    sentinel string `"rotation"` instead of an int 0..7), and the drag is
    tracked by overrides on the three mouse handlers — held local to this
    subclass so the base class doesn't accumulate rotation-only state.

    Phase-8 will hook `set_rotation_deg` (and a corresponding command) into
    the undo stack; for now the drag mutates `_rotation` directly.
    """

    KIND = "image"

    # Emitted on mouse-release at the end of a rotation gesture iff the
    # angle changed. (old_deg, new_deg). Mirrors `rect_changed` /
    # `pos_changed` on the base class — one RotateItemCmd per drag, not
    # one per angular step.
    rotation_changed = Signal(float, float)

    def __init__(self, rect: QRectF, image_bytes: bytes) -> None:
        super().__init__(rect)
        # Keep the raw bytes around — we hand them straight to the backend
        # on save so JPEGs aren't re-encoded (which would compound artifacts).
        self._image_bytes = image_bytes
        # Decode for display. Caller is expected to have validated that the
        # bytes are a Qt-readable format; if not, the resulting QPixmap is
        # null and `paint_content` will just draw nothing. EditView's
        # `_add_image_clicked` does the validation + toast before
        # constructing the item, so a null pixmap shouldn't reach here in
        # the normal path.
        img = QImage.fromData(image_bytes)
        self._pixmap = QPixmap.fromImage(img)
        # Rotation in degrees, normalised to [0, 360). Float because the
        # rotation-handle drag yields fractional angles; the spinbox in the
        # props panel rounds to integer for display.
        self._rotation: float = 0.0
        # Drag-rotation state. `_drag_rotating` mirrors the base class's
        # `_drag_handle` pattern (None / not None ↔ inactive / active),
        # and `_rot_start_angle` captures the rotation at mouse-press so a
        # future Phase-8 RotateItemCmd can wrap the whole gesture into one
        # command (mirroring how `_drag_start_rect` works for resize).
        self._drag_rotating: bool = False
        self._rot_start_angle: float | None = None

    # ── Accessors ────────────────────────────────────────────────────────────
    def image_bytes(self) -> bytes:
        return self._image_bytes

    def rotation_deg(self) -> float:
        return self._rotation

    def set_rotation_deg(self, deg: float) -> None:
        # boundingRect() depends on the rotation (the rotated pixmap's
        # axis-aligned extent changes with the angle), so Qt must be told
        # the geometry is about to change — otherwise the scene's BSP index
        # keeps the stale rect and rotated corners leave paint ghosts.
        self.prepareGeometryChange()
        # Normalise to [0, 360). Negative angles from atan2 land here on
        # every drag step; modulo keeps the value monotonically wrapping.
        self._rotation = float(deg) % 360
        self.update()

    # ── Geometry ─────────────────────────────────────────────────────────────
    def boundingRect(self) -> QRectF:
        """Extend the base bounding rect to cover everything this item
        actually paints outside `self._rect`:

        - the rotation handle, drawn ROTATION_HANDLE_OFFSET px above the
          top edge — without this, dragging a selected image left a trail
          of stale handle dots across the page (Qt only repaints regions
          inside the reported bounding rect);
        - the rotated pixmap, whose corners sweep outside the unrotated
          rect at non-cardinal angles.
        """
        base = super().boundingRect()
        r = self._rect
        m = HANDLE_SIZE

        # Rotation-handle circle (drawn centred HANDLE_SIZE/2 wide; use a
        # full HANDLE_SIZE margin to match the forgiving hit-test region).
        cx = r.x() + r.width() / 2
        base = base.united(
            QRectF(
                cx - m,
                r.y() - ROTATION_HANDLE_OFFSET - m,
                2 * m,
                2 * m,
            )
        )

        # Axis-aligned extent of the rect rotated about its centre.
        # getattr guard: QGraphicsObject machinery can probe boundingRect
        # during base-class construction, before ImageItem.__init__ has
        # set `_rotation`.
        rotation = getattr(self, "_rotation", 0.0)
        if rotation % 360 != 0:
            th = math.radians(rotation)
            rw = abs(r.width() * math.cos(th)) + abs(r.height() * math.sin(th))
            rh = abs(r.width() * math.sin(th)) + abs(r.height() * math.cos(th))
            c = r.center()
            base = base.united(
                QRectF(
                    c.x() - rw / 2 - m,
                    c.y() - rh / 2 - m,
                    rw + 2 * m,
                    rh + 2 * m,
                )
            )
        return base

    # ── Painting ─────────────────────────────────────────────────────────────
    def paint_content(self, painter: QPainter, rect: QRectF) -> None:
        # Rotate about the rect's centre so the user's mental model
        # ("spinning around the middle of the picture") matches reality.
        cx = rect.x() + rect.width() / 2
        cy = rect.y() + rect.height() / 2
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._rotation)
        # After rotation, draw the pixmap with its top-left at (-w/2, -h/2)
        # of the rotated frame so the geometric centre lines up with the
        # rect centre we just translated to.
        painter.translate(-rect.width() / 2, -rect.height() / 2)
        painter.drawPixmap(
            QRectF(0, 0, rect.width(), rect.height()),
            self._pixmap,
            QRectF(self._pixmap.rect()),
        )
        painter.restore()

    def _paint_selection(self, painter: QPainter) -> None:
        # Base class draws the dashed border + 8 resize handles first, then
        # we add the rotation handle on top.
        super()._paint_selection(painter)
        # Rotation handle: a small filled circle, ROTATION_HANDLE_OFFSET
        # pixels above the top edge of the rect, horizontally centred.
        # Same HANDLE_BLUE colour as the resize handles so the chrome reads
        # as one coherent control set.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(tokens.HANDLE_BLUE)))
        cx = self._rect.x() + self._rect.width() / 2
        painter.drawEllipse(
            QPointF(cx, self._rect.y() - ROTATION_HANDLE_OFFSET),
            HANDLE_SIZE / 2,
            HANDLE_SIZE / 2,
        )

    # ── Hit-testing + rotation drag ──────────────────────────────────────────
    def _hit_handle(self, scene_point: QPointF):
        """Return `"rotation"` if `scene_point` is on the rotation handle,
        otherwise delegate to the base class's int-returning hit-test for
        the 8 resize handles. Mixed return type (str | int | None) is
        deliberate — callers (this class's mouse handlers) only need to
        distinguish "rotation" from the int handles, and Python's duck
        typing handles the rest.
        """
        item_pt = self.mapFromScene(scene_point)
        cx = self._rect.x() + self._rect.width() / 2
        rot_pt = QPointF(cx, self._rect.y() - ROTATION_HANDLE_OFFSET)
        # Same square-radius hit region pattern as the base class's resize
        # handles — slightly larger than the visible circle so grabbing is
        # forgiving.
        if (
            abs(item_pt.x() - rot_pt.x()) <= HANDLE_SIZE
            and abs(item_pt.y() - rot_pt.y()) <= HANDLE_SIZE
        ):
            return "rotation"
        return super()._hit_handle(scene_point)

    def mousePressEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # If the press lands on the rotation handle of an already-selected
        # image, start a rotation drag. Otherwise fall through to the base
        # class, which handles the 8 resize handles + standard move drag.
        if self.isSelected():
            h = self._hit_handle(e.scenePos())
            if h == "rotation":
                self._drag_rotating = True
                self._rot_start_angle = self._rotation
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # Rotation drag: angle from the rect centre to the cursor. We add
        # 90° so straight up (negative Y in scene coords) reads as 0° to
        # the user, matching the natural "12 o'clock = no rotation" mental
        # model. set_rotation_deg normalises to [0, 360).
        if self._drag_rotating:
            cx = self._rect.x() + self._rect.width() / 2
            cy = self._rect.y() + self._rect.height() / 2
            ip = self.mapFromScene(e.scenePos())
            ang = math.degrees(math.atan2(ip.y() - cy, ip.x() - cx)) + 90
            # Wrap negatives explicitly so set_rotation_deg's modulo always
            # sees a non-negative angle (Python's % already does the right
            # thing for negatives, but being explicit is clearer here).
            self.set_rotation_deg((ang + 360) % 360)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QGraphicsSceneMouseEvent) -> None:
        # End-of-rotation: emit (old_deg, new_deg) once for the whole
        # gesture so the command stack gets a single coalesced
        # RotateItemCmd. Mirrors EditableItem's rect_changed pattern.
        if self._drag_rotating:
            new_angle = self._rotation
            start = self._rot_start_angle
            self._drag_rotating = False
            self._rot_start_angle = None
            # A rotation gesture is *not* a move — the body never moved
            # through the press, so clear pre_press_pos to suppress a
            # stray pos_changed emit on the super-class release path.
            self._pre_press_pos = None
            if start is not None and new_angle != start:
                self.rotation_changed.emit(start, new_angle)
            return
        super().mouseReleaseEvent(e)


# ── Serialisation ────────────────────────────────────────────────────────────
#
# Two top-level helpers used by both the in-app clipboard (Phase 9.2) and the
# save flow (Phase 10). Each EditableItem subclass round-trips through a plain
# dict — no QObjects in the dict, just primitives + raw bytes — so the same
# format can be deep-copied for clipboard pastes AND fed to the backend's
# `apply_edits`.
#
# Key wrinkle: items use `setPos` for moves, so `item.rect()` alone is in the
# item's *local* frame. We collapse `rect()` + `pos()` here so the saved rect
# is in scene-absolute coordinates — the backend (and a freshly deserialised
# item, whose pos defaults to (0,0)) then reads the rect at face value without
# needing to know about Qt's pos / rect split.
def serialise(item: EditableItem) -> dict:
    """Convert an EditableItem to a self-contained dict.

    Format matches what the backend's `apply_edits` expects (Phase 1):
    - "kind" identifies the subclass for dispatch
    - "rect" is [x, y, w, h] in scene-absolute coordinates
    - subclass-specific keys carry the rest of the state

    Colours are serialised as [r, g, b] floats in [0, 1] via QColor.redF()
    etc. — matches the backend's expected format and is lossless across the
    QColor → dict → QColor round-trip used by clipboard paste.
    """
    r = item.rect()
    pos = item.pos()
    # Collapse rect + pos into a single absolute rect. Items with no setPos
    # mutation have pos == (0,0), so this is a no-op for them; items moved
    # by drag-or-undo have pos != (0,0) and we bake the offset in here.
    base = {
        "kind": item.KIND,
        "rect": [r.x() + pos.x(), r.y() + pos.y(), r.width(), r.height()],
    }
    if isinstance(item, TextBoxItem):
        c = item.color()
        return {
            **base,
            "text": item.text(),
            "font_family": item.font_family(),
            "font_size_pt": item.font_size_pt(),
            "color": [c.redF(), c.greenF(), c.blueF()],
        }
    if isinstance(item, StrokeItem):
        c = item.color()
        # Stroke points are also in the item's local frame, so we apply the
        # same pos offset to each point. Without this, a moved-then-copied
        # stroke would paste with its rect in one place and its visible
        # path in another.
        return {
            **base,
            "points": [[p.x() + pos.x(), p.y() + pos.y()] for p in item.points()],
            "color": [c.redF(), c.greenF(), c.blueF()],
            "width_pt": item.width_pt(),
        }
    if isinstance(item, ShapeItem):
        sc = item.stroke_color()
        fc = item.fill_color()
        return {
            **base,
            "shape": item.shape_kind(),
            "stroke_color": [sc.redF(), sc.greenF(), sc.blueF()],
            "stroke_width_pt": item.stroke_width_pt(),
            # `None` (unfilled) is preserved verbatim — deserialise reads this
            # back via `d.get("fill_color")` and rebuilds the item without a fill.
            "fill_color": (
                [fc.redF(), fc.greenF(), fc.blueF()] if fc is not None else None
            ),
        }
    if isinstance(item, ImageItem):
        # Pass the raw bytes through — the backend wants the original encoded
        # image (PNG/JPG/etc) so a deepcopy-then-paste flow doesn't go through
        # a decode → re-encode round trip and lose JPEG quality.
        return {
            **base,
            "image_bytes": item.image_bytes(),
            "rotation_deg": item.rotation_deg(),
        }
    raise ValueError(f"Unknown item type: {type(item).__name__}")


def deserialise(d: dict) -> EditableItem:
    """Reconstruct an EditableItem from a dict produced by `serialise`.

    Inverse of `serialise`. The returned item has pos == (0,0) — the rect
    in `d` is already absolute, so the constructed item paints in the right
    place without any extra setPos call. Callers who need to offset the
    paste (clipboard stagger) mutate `d["rect"]` BEFORE calling this.
    """
    rect = QRectF(*d["rect"])
    k = d["kind"]
    if k == "text":
        item = TextBoxItem(rect)
        item.set_text(d["text"])
        item.set_font_family(d["font_family"])
        item.set_font_size_pt(d["font_size_pt"])
        item.set_color(QColor.fromRgbF(*d["color"]))
        return item
    if k == "stroke":
        # StrokeItem's constructor recomputes its bounding rect from the
        # point list, so we don't need to pass `rect` here — passing the
        # absolute points is sufficient and avoids a rect / points mismatch.
        pts = [QPointF(x, y) for x, y in d["points"]]
        return StrokeItem(pts, QColor.fromRgbF(*d["color"]), d["width_pt"])
    if k == "shape":
        # `fill_color` may be None (unfilled outline) — guard with .get()
        # so a missing key reads as None rather than KeyError-ing.
        fill = (
            QColor.fromRgbF(*d["fill_color"]) if d.get("fill_color") else None
        )
        return ShapeItem(
            rect,
            d["shape"],
            QColor.fromRgbF(*d["stroke_color"]),
            d["stroke_width_pt"],
            fill,
        )
    if k == "image":
        item = ImageItem(rect, d["image_bytes"])
        # rotation_deg defaults to 0 if missing — older serialised dicts
        # without this key (none exist today, but defensive for future
        # save-file compatibility) round-trip cleanly as un-rotated.
        item.set_rotation_deg(d.get("rotation_deg", 0.0))
        return item
    raise ValueError(f"Unknown kind: {k}")
