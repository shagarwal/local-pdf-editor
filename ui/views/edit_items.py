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

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QStyleOptionGraphicsItem,
    QWidget,
)

from .. import tokens


# Side length (px) of each square resize handle. Also used as the hit-test
# radius in Task 3.2 — keeping it as one constant means a tweak in either
# place doesn't drift from the other.
HANDLE_SIZE = 8


class EditableItem(QGraphicsObject):
    """Base for all editable items (text/stroke/shape/image).

    Owns the bounding rect, paints the dashed selection border + 8 handles
    when selected, and exposes `rect()` / `set_rect()` for subclasses that
    need to react to rect changes (e.g. text re-wrap).
    """

    # Subclasses set this to "text" / "stroke" / "shape" / "image". Used in
    # later phases to drive serialisation and dispatch.
    KIND: str = "abstract"

    def __init__(self, rect: QRectF, parent: Optional[QGraphicsItem] = None) -> None:
        super().__init__(parent)
        self._rect = QRectF(rect)
        # Standard QGraphicsItem flags: selectable + movable, and notify on
        # geometry changes so subclasses can override `itemChange` later.
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)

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
