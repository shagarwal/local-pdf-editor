"""
Shared hover-to-magnify page-preview widget.

Extracted from the original implementation in `ui/views/custom.py` so that
every view that shows page thumbnails (Extract, Custom Combine, Combine file
rows) can offer the same "hover-and-hold for a larger preview" interaction.

Public API:

    HoverPreviewSignals  — QObject with `ready(str, int, int, QPixmap)` and
                            `failed(str)` signals used by the render job to
                            deliver results back onto the UI thread.
    HoverPreviewJob       — QRunnable that calls `backend.pdf_ops.render_page_pil`
                            at a higher resolution (default 420 px wide) and
                            emits the resulting pixmap through its signals
                            hub. Supports cancellation via `cancel()`.
    HoverPreview          — frameless, translucent, shadowed popup window
                            that displays a rendered page pixmap. Positions
                            itself near a cursor position via `show_near()`,
                            clamped to the primary screen's available area.

The view is expected to manage the hover timer, drift-threshold, event
filter, and stale-render token. See `ui/views/custom.py` for the reference
integration — `ui/views/extract.py` mirrors the same pattern.
"""

from __future__ import annotations

from PIL.ImageQt import ImageQt

from PySide6.QtCore import QObject, QPoint, QRect, QRunnable, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QLabel, QWidget

from backend.pdf_ops import render_page_pil

from . import tokens


# ─── Render job (UI-thread signal hub + QThreadPool runnable) ─────────────────

class HoverPreviewSignals(QObject):
    """Signal hub owned by the view (UI-thread affinity)."""

    # (src_path, page_idx, rotation, pixmap)
    ready = Signal(str, int, int, QPixmap)
    # error message
    failed = Signal(str)


class HoverPreviewJob(QRunnable):
    """One-shot high-resolution page render used by HoverPreview."""

    def __init__(
        self,
        pdf_path: str,
        page_idx: int,
        rotation: int,
        signals: HoverPreviewSignals,
        target_w: int = 420,
    ) -> None:
        super().__init__()
        self._pdf_path = pdf_path
        self._page_idx = page_idx
        self._rotation = rotation
        self._signals = signals
        self._target_w = target_w
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        if self._cancel:
            return
        try:
            img = render_page_pil(
                self._pdf_path, self._page_idx,
                rotation=self._rotation, target_w=self._target_w,
            )
        except Exception as exc:
            self._signals.failed.emit(str(exc))
            return
        if self._cancel:
            return
        qimg = QImage(ImageQt(img)).copy()
        pix = QPixmap.fromImage(qimg)
        self._signals.ready.emit(self._pdf_path, self._page_idx, self._rotation, pix)


# ─── Popover widget ───────────────────────────────────────────────────────────

class HoverPreview(QWidget):
    """
    Frameless, translucent popover that shows a rendered page preview.

    Visual: 10 px rounded rect, PAPER fill, 1 px RULE border. The caller is
    responsible for giving it the rendered pixmap via `set_pixmap()` and
    positioning it via `show_near(global_pos)`.
    """

    # Inner padding — leaves room between the pixmap and the rounded border
    # so the border doesn't get aliased into the pixmap edges.
    _PAD = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._label = QLabel(self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet("background: transparent;")

    def set_pixmap(self, pix: QPixmap) -> None:
        """Install a rendered page pixmap and resize the popup to wrap it."""
        self._label.setPixmap(pix)
        self._label.resize(pix.size())
        self._label.move(self._PAD, self._PAD)
        self.resize(pix.width() + self._PAD * 2, pix.height() + self._PAD * 2)

    def paintEvent(self, _e: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        radius = 10.0
        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, float(w - 1), float(h - 1), radius, radius)
        p.fillPath(path, QColor(tokens.PAPER))

        pen = QPen(QColor(tokens.RULE))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()

    def show_near(self, global_pos: QPoint) -> None:
        """Position so the popup sits near `global_pos`, clamped to the screen."""
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)

        offset = 18  # nudge so the popup doesn't sit exactly on the cursor
        x = global_pos.x() + offset
        y = global_pos.y() - self.height() // 2

        if x + self.width() > avail.right():
            x = global_pos.x() - offset - self.width()
        x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))
        y = max(avail.top() + 4, min(y, avail.bottom() - self.height() - 4))

        self.move(x, y)
        self.show()
