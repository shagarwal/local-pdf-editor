"""
Combine PDFs view — merge multiple PDFs into a single file.

Port of `design_handoff_pdf_editor/src/view-combine.jsx` into PySide6.

Layout (vertical):
    ┌────────────── Header (eyebrow, title, subtitle) ────────────┐
    ├────────────────────────────────────┬────────────────────────┤
    │  Drop zone card                    │  RAIL (fixed 320 px):  │
    │  Stack header (title + meta +      │    - Preview spine     │
    │    Sort A–Z / Clear all)           │    - Options toggles   │
    │  File row list (gap 6)             │    - Save as           │
    │                                    │    - Cancel / Combine  │
    └────────────────────────────────────┴────────────────────────┘

Mirrors the threading and signal-hub pattern in `ui/views/extract.py`:
`combine_pdfs` runs on `QThreadPool.globalInstance()` via a `QRunnable`, and a
`QObject` signal hub parented to the view marshals the result back to the UI
thread. All feedback flows through toasts.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from pypdf import PdfReader

from backend.pdf_ops import combine_pdfs

from .. import tokens
from ..icons import icon_pixmap
from ..primitives import (
    Button,
    IconButton,
    Input,
    Label,
    PdfBadge,
    PdfThumb,
    Toggle,
    apply_shadow,
    mono_font,
    serif_font,
    ui_font,
)
from ..hover_preview import HoverPreview, HoverPreviewJob, HoverPreviewSignals
from ..toast import show_toast


# Tone rotation — matches the order used in the JSX mock data. Each new file
# picks the next tone so the spine preview bands vary colour.
_TONE_NAMES: tuple[str, ...] = ("warm", "cool", "moss", "plum")


def _format_size_mb(n_bytes: int) -> str:
    """File size in MB to 1dp when >= 1 MB, otherwise KB rounded."""
    mb = n_bytes / (1024 * 1024)
    if mb >= 1.0:
        return f"{mb:.1f} MB"
    kb = n_bytes / 1024
    return f"{kb:.0f} KB"


def _relative_modified(path: str) -> str:
    """Short 'Modified …' phrase for the row's meta line."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return "recently"
    now = time.time()
    delta = now - mtime
    if delta < 86400:
        return "today"
    if delta < 86400 * 2:
        return "yesterday"
    if delta < 86400 * 7:
        days = int(delta // 86400)
        return f"{days}d ago"
    # Older than a week — show a short date.
    try:
        return datetime.fromtimestamp(mtime).strftime("%b %d")
    except Exception:
        return "recently"


def _count_pages(path: str) -> int:
    """Fast page count via PdfReader — lazy xref, no full parse."""
    try:
        return len(PdfReader(path).pages)
    except Exception:
        return 0


# ═════════════════════════════════════════════════════════════════════════════
# _DropZone — dashed-border "Drop PDFs here, or browse your files" card.
#
# Qt's native drag-and-drop: we accept on dragEnter, track hover state, and
# filter to `.pdf` on drop. The "Add PDFs" button and the "browse your files"
# link both funnel to the same callback as the drop path — the owner supplies
# that callback plus a `files_dropped(list[str])` handler.
# ═════════════════════════════════════════════════════════════════════════════

class _DropZone(QFrame):
    """Dashed drop zone + Add PDFs button. Emits when PDFs arrive or user clicks."""

    files_dropped = Signal(list)     # list[str] of accepted .pdf paths
    browse_requested = Signal()      # user clicked "Add PDFs" or "browse your files"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drag_over = False
        self.setAcceptDrops(True)

        self.setObjectName("DropZone")
        self._apply_style()

        row = QHBoxLayout(self)
        row.setContentsMargins(24, 28, 24, 28)
        row.setSpacing(18)

        # Left: 48×48 rounded paper-2 icon square with the upload icon.
        icon_square = QFrame(self)
        icon_square.setFixedSize(48, 48)
        icon_square.setStyleSheet(
            f"""
            QFrame {{
                background: {tokens.PAPER_2};
                border: 1px solid {tokens.RULE};
                border-radius: 10px;
            }}
            """
        )
        sq_layout = QHBoxLayout(icon_square)
        sq_layout.setContentsMargins(0, 0, 0, 0)
        up_label = QLabel(icon_square)
        up_label.setPixmap(icon_pixmap("upload", tokens.INK_3, size=20))
        up_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sq_layout.addWidget(up_label, 0, Qt.AlignmentFlag.AlignCenter)
        row.addWidget(icon_square, 0, Qt.AlignmentFlag.AlignVCenter)

        # Middle: stacked text lines — primary + accent link, then secondary hint.
        middle = QWidget(self)
        mcol = QVBoxLayout(middle)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.setSpacing(3)

        # Primary line — "Drop PDFs here, or browse your files" with an accent
        # underlined "browse your files" span. Qt doesn't style QLabel partial
        # runs without rich text, so we inline a tiny HTML fragment.
        primary = QLabel(middle)
        primary.setFont(ui_font(14, QFont.Weight.Medium))
        primary.setTextFormat(Qt.TextFormat.RichText)
        primary.setText(
            f'<span style="color:{tokens.INK};">Drop PDFs here, or </span>'
            f'<a href="#browse" style="color:{tokens.ACCENT}; '
            f'text-decoration:underline;">browse your files</a>'
        )
        # Clicking the anchor opens the file picker via browse_requested.
        primary.setOpenExternalLinks(False)
        primary.linkActivated.connect(lambda _: self.browse_requested.emit())
        primary.setCursor(Qt.CursorShape.IBeamCursor)
        mcol.addWidget(primary)

        hint = QLabel("PDF only  ·  up to 100 MB each  ·  unlimited files", middle)
        hint.setFont(ui_font(12))
        hint.setStyleSheet(f"color: {tokens.INK_3};")
        mcol.addWidget(hint)

        row.addWidget(middle, 1)

        # Right: Add PDFs secondary button — same action as clicking the link.
        add_btn = Button(text="Add PDFs", variant="secondary", icon_name="plus")
        add_btn.clicked.connect(self.browse_requested.emit)
        row.addWidget(add_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    # ── Style refresh (invoked when _drag_over flips) ────────────────────────
    def _apply_style(self) -> None:
        border_color = tokens.ACCENT if self._drag_over else tokens.RULE_2
        bg = tokens.ACCENT_A_DROP if self._drag_over else tokens.PAPER
        self.setStyleSheet(
            f"""
            QFrame#DropZone {{
                background: {bg};
                border: 1.5px dashed {border_color};
                border-radius: {tokens.RADIUS_CARD}px;
            }}
            """
        )

    # ── Drag-and-drop handlers ───────────────────────────────────────────────
    # We only accept urls (file://) here — Qt's MIME types vary by platform but
    # urls cover Explorer / Finder / most terminals.
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        md = event.mimeData()
        if md.hasUrls():
            # Pre-check that at least one url looks like a local .pdf.
            if any(u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")
                   for u in md.urls()):
                event.acceptProposedAction()
                self._drag_over = True
                self._apply_style()
                return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._drag_over = False
        self._apply_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._drag_over = False
        self._apply_style()
        md = event.mimeData()
        if not md.hasUrls():
            event.ignore()
            return
        # Filter to local .pdf paths only.
        paths = [u.toLocalFile() for u in md.urls()
                 if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.files_dropped.emit(paths)


# ═════════════════════════════════════════════════════════════════════════════
# _FileRow — one row in the "Your stack" list.
#
# Outer frame carries the optional ring shadow (selected state only) to work
# around Qt's one-effect-per-widget rule: the ring is the outer shadow, while
# the inner frame carries the 1 px border + paper background. Hover surfaces
# the drag handle and action cluster at full opacity.
# ═════════════════════════════════════════════════════════════════════════════

class _FileRow(QFrame):
    """One row in the combine stack. Click to select, hover to reveal controls."""

    clicked = Signal(str)           # emits the file id
    move_up = Signal(str)
    move_down = Signal(str)
    remove = Signal(str)

    def __init__(
        self,
        file_id: str,
        index: int,
        name: str,
        pages: int,
        size_bytes: int,
        modified_text: str,
        tone: str,
        is_first: bool,
        is_last: bool,
        selected: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._file_id = file_id
        self._selected = selected
        self._hover = False
        self._is_first = is_first
        self._is_last = is_last

        # Row cursor hint — design says `grab` even though full drag-reorder is
        # out-of-scope; keeps the surface reading as interactive.
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # Outer wrapper only exists to host the selection ring shadow.
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._inner = QFrame(self)
        self._inner.setObjectName("FileRowInner")
        self._apply_inner_style()
        outer.addWidget(self._inner)

        # Inner row contents — drag handle, index, thumb, name+meta, actions.
        inner_layout = QHBoxLayout(self._inner)
        inner_layout.setContentsMargins(14, 10, 14, 10)
        inner_layout.setSpacing(12)

        # Drag handle — hidden by default, shown on hover. We keep it in the
        # layout with an opacity effect swap via set-palette style tricks;
        # simpler to just use a QLabel whose pixmap we swap.
        self._drag_label = QLabel(self._inner)
        self._drag_label.setFixedSize(14, 14)
        self._drag_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drag_label.setPixmap(
            icon_pixmap("drag", tokens.INK_4, size=14)
        )
        # Start semi-hidden (design: 50% on idle, 100% on hover).
        self._drag_label.setStyleSheet("")
        self._drag_label.setVisible(False)
        inner_layout.addWidget(self._drag_label, 0, Qt.AlignmentFlag.AlignVCenter)

        # Index label (mono, 2-digit, right-aligned, 22 px wide).
        idx_label = QLabel(f"{index + 1:02d}", self._inner)
        idx_label.setFont(mono_font(11))
        idx_label.setStyleSheet(f"color: {tokens.INK_4};")
        idx_label.setFixedWidth(22)
        idx_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        inner_layout.addWidget(idx_label)

        # Tone thumbnail (34 px).
        thumb = PdfThumb(tone=tone, size=34)
        inner_layout.addWidget(thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        # Name + meta stack.
        mid = QWidget(self._inner)
        mid.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        mid_col = QVBoxLayout(mid)
        mid_col.setContentsMargins(0, 0, 0, 0)
        mid_col.setSpacing(2)

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)
        name_row.addWidget(PdfBadge(), 0, Qt.AlignmentFlag.AlignVCenter)

        name_label = QLabel(name, mid)
        name_font = ui_font(14, QFont.Weight.Medium)
        name_label.setFont(name_font)
        name_label.setStyleSheet(f"color: {tokens.INK};")
        # Elide long names via stylesheet doesn't exist — rely on the flex
        # layout's ellipsis-via-setMinimumSize(0) approach.
        name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        name_row.addWidget(name_label, 1)
        mid_col.addLayout(name_row)

        meta_label = QLabel(
            f"{pages} pages  ·  {_format_size_mb(size_bytes)}  ·  Modified {modified_text}",
            mid,
        )
        meta_label.setFont(mono_font(11))
        meta_label.setStyleSheet(f"color: {tokens.INK_4};")
        mid_col.addWidget(meta_label)

        inner_layout.addWidget(mid, 1)

        # Action cluster — up / down / remove. Up/down disabled visually at
        # the list edges; remove always lives.
        actions = QWidget(self._inner)
        arow = QHBoxLayout(actions)
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(2)

        self._up_btn = IconButton("arrow_up", tooltip="Move up", size=26, icon_px=14)
        self._down_btn = IconButton("arrow_down", tooltip="Move down", size=26, icon_px=14)
        self._remove_btn = IconButton("x", tooltip="Remove", size=26, icon_px=14)

        # Dim edge buttons to indicate unavailability without disabling them —
        # keeps consistent with the JSX mock (opacity 0.3 when at an edge).
        if self._is_first:
            self._up_btn.setStyleSheet(self._up_btn.styleSheet()
                                       + "QPushButton { color: rgba(0,0,0,0.3); }")
            self._up_btn.setEnabled(False)
        if self._is_last:
            self._down_btn.setStyleSheet(self._down_btn.styleSheet()
                                         + "QPushButton { color: rgba(0,0,0,0.3); }")
            self._down_btn.setEnabled(False)

        self._up_btn.clicked.connect(lambda: self.move_up.emit(self._file_id))
        self._down_btn.clicked.connect(lambda: self.move_down.emit(self._file_id))
        self._remove_btn.clicked.connect(lambda: self.remove.emit(self._file_id))

        arow.addWidget(self._up_btn)
        arow.addWidget(self._down_btn)
        arow.addWidget(self._remove_btn)
        inner_layout.addWidget(actions, 0, Qt.AlignmentFlag.AlignVCenter)

        # Attach the base shadow (SHADOW_SM) to the outer wrapper. When
        # selected, we upgrade it to a larger ink-tinted "ring" below.
        self._update_selection_shadow()

    # ── Style + selection ────────────────────────────────────────────────────
    def _apply_inner_style(self) -> None:
        border = tokens.INK_2 if self._selected else tokens.RULE
        self._inner.setStyleSheet(
            f"""
            QFrame#FileRowInner {{
                background: {tokens.PAPER};
                border: 1px solid {border};
                border-radius: 10px;
            }}
            """
        )

    def _update_selection_shadow(self) -> None:
        """Swap the outer wrapper's shadow based on selection state."""
        if self._selected:
            # Bigger, ink-tinted halo → simulates the 3 px outer ring.
            shadow = tokens.Shadow(blur=10, dx=0, dy=1, color_alpha=0.18)
            apply_shadow(self, shadow)
        else:
            apply_shadow(self, tokens.SHADOW_SM)

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self._apply_inner_style()
        self._update_selection_shadow()

    # ── Hover handling ───────────────────────────────────────────────────────
    def enterEvent(self, e: QEvent) -> None:  # noqa: N802
        self._hover = True
        self._drag_label.setVisible(True)
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:  # noqa: N802
        self._hover = False
        self._drag_label.setVisible(False)
        super().leaveEvent(e)

    # ── Click → select ───────────────────────────────────────────────────────
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._file_id)
        super().mousePressEvent(e)


# ═════════════════════════════════════════════════════════════════════════════
# _Spine — one vertical "book spine" in the preview rail.
#
# Paints a rounded-top rectangle with a tone colour fill and a bottom-up
# rotated filename label down its length. Transparent where it should be —
# the stack of spines sits on a dark "shelf" rectangle drawn separately.
# ═════════════════════════════════════════════════════════════════════════════

class _Spine(QWidget):
    """Vertical spine bar in the preview rail."""

    def __init__(
        self,
        name: str,
        tone_color: str,
        height_px: int,
        width_px: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._name = name.replace(".pdf", "")
        self._tone_color = tone_color
        self.setFixedSize(width_px, height_px)
        # Slight hairline edge matches the JSX — ink at low alpha.
        self._edge = QColor(0, 0, 0)
        self._edge.setAlphaF(0.08)

    def paintEvent(self, _event: QPaintEvent) -> None:
        w = self.width()
        h = self.height()
        if w <= 1 or h <= 1:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Rounded top corners only (bottom sits flush on the dark shelf).
        # We approximate by painting a rounded rect a bit taller than the
        # widget and clipping; simpler: draw the full rounded rect (radius 4)
        # since the shelf overlays the bottom fully.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._tone_color))
        p.drawRoundedRect(0, 0, w, h, 4, 4)

        # 1 px edge hint.
        p.setPen(self._edge)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(0, 0, w - 1, h - 1, 4, 4)

        # Rotated filename down the spine — mono 9.5 px, ink-2.
        p.save()
        p.translate(w / 2, h - 8)
        p.rotate(-90)
        f = mono_font(10)  # 9.5 isn't integer — 10 is the nearest Qt size
        p.setFont(f)
        p.setPen(QColor(tokens.INK_2))
        # Text drawn left-to-right after rotation ⇒ reads bottom-to-top on the
        # page; align to the left of the rotation origin so long names wrap
        # toward the top naturally (Qt will clip silently if needed).
        max_len = h - 16
        text = self._name
        # Cheap ellipsis: trim overly long names so they don't overflow past
        # the spine top. We estimate 6 px per character for mono 10.
        max_chars = max(3, int(max_len / 6))
        if len(text) > max_chars:
            text = text[: max_chars - 1] + "…"
        p.drawText(0, 0, text)
        p.restore()
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# _FolderInput — readonly folder field + Browse suffix button.
#
# Mirrors `_FolderInput` in extract.py byte-for-byte; duplicated here because
# the task constrains us to this file only. Same visual spec as primitives.Input.
# ═════════════════════════════════════════════════════════════════════════════

class _FolderInput(QFrame):
    """Read-only folder field with a Browse suffix button."""

    browse_clicked = Signal()

    def __init__(
        self,
        value: str = "",
        prefix_icon: str = "folder",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("focused", False)

        self.setStyleSheet(
            f"""
            _FolderInput {{
                background: {tokens.PAPER};
                border: 1px solid {tokens.RULE};
                border-radius: 8px;
            }}
            _FolderInput[focused="true"] {{
                border-color: {tokens.INK_3};
            }}
            _FolderInput QLineEdit {{
                border: none;
                background: transparent;
                padding: 8px 12px;
                font-size: {tokens.FS_BUTTON}px;
                color: {tokens.INK};
            }}
            _FolderInput QPushButton#browse {{
                border: none;
                border-left: 1px solid {tokens.RULE};
                background: transparent;
                color: {tokens.INK_3};
                padding: 6px 10px;
                font-size: 12px;
            }}
            _FolderInput QPushButton#browse:hover {{
                color: {tokens.INK};
            }}
            """
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._prefix_label = QLabel(self)
        self._prefix_label.setPixmap(icon_pixmap(prefix_icon, tokens.INK_4, size=14))
        self._prefix_label.setContentsMargins(10, 0, 0, 0)
        row.addWidget(self._prefix_label)

        self.line_edit = QLineEdit(value, self)
        self.line_edit.setReadOnly(True)
        self.line_edit.setFont(ui_font(tokens.FS_BUTTON))
        row.addWidget(self.line_edit, 1)

        self.browse_btn = QPushButton("Browse", self)
        self.browse_btn.setObjectName("browse")
        self.browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_btn.clicked.connect(self.browse_clicked.emit)
        row.addWidget(self.browse_btn)

    def text(self) -> str:
        return self.line_edit.text()

    def set_text(self, v: str) -> None:
        self.line_edit.setText(v)


# ═════════════════════════════════════════════════════════════════════════════
# Worker plumbing — combine job + signal hub. Same pattern as extract.py.
# ═════════════════════════════════════════════════════════════════════════════

class _CombineSignals(QObject):
    """Signals emitted by the combine worker thread."""
    succeeded = Signal(str)   # output path
    failed = Signal(str)      # error message


class _CombineJob(QRunnable):
    """Runs `combine_pdfs` on a worker thread and reports via signals."""

    def __init__(
        self,
        pdf_paths: list[str],
        output_path: str,
        signals: _CombineSignals,
    ) -> None:
        super().__init__()
        self._paths = pdf_paths
        self._dest = output_path
        self._signals = signals

    def run(self) -> None:  # noqa: D401 — Qt override
        try:
            combine_pdfs(self._paths, self._dest)
        except Exception as exc:
            self._signals.failed.emit(str(exc))
            return
        self._signals.succeeded.emit(self._dest)


# ═════════════════════════════════════════════════════════════════════════════
# CombineView
# ═════════════════════════════════════════════════════════════════════════════

class CombineView(QWidget):
    """
    The Combine PDFs tool view.

    Pipeline:
        - Drop zone / Add PDFs → `QFileDialog.getOpenFileNames` → `_add_files`
          appends descriptors, rebuilds the row list, and refreshes the rail.
        - Row actions (up / down / remove) reorder / trim `_files` in place.
        - Combine button → `QFileDialog.getSaveFileName` → `_CombineJob` on the
          shared thread pool → toast on completion.

    All feedback flows through toasts anchored to the left canvas.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # Live state.
        self._files: list[dict] = []
        self._selected_id: Optional[str] = None
        self._filename = "Combined.pdf"
        self._output_dir: str = str(Path.home() / "Documents")

        # Async plumbing — one combine job at a time.
        self._pool = QThreadPool.globalInstance()
        self._combine_signals = _CombineSignals(self)
        self._combine_signals.succeeded.connect(self._on_combine_succeeded)
        self._combine_signals.failed.connect(self._on_combine_failed)
        self._current_job: _CombineJob | None = None

        # Hover-preview (first-page preview of a file row on 700 ms hover).
        self._hover_preview: HoverPreview | None = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._on_hover_timer_fired)
        self._hover_row: "_FileRow | None" = None
        self._hover_file_id: str | None = None
        self._hover_anchor_pos: QPoint | None = None
        self._hover_signals = HoverPreviewSignals(self)
        self._hover_signals.ready.connect(self._on_preview_render_ready)
        self._hover_signals.failed.connect(self._on_preview_render_failed)
        self._hover_request_token = 0
        self._hover_current_job: HoverPreviewJob | None = None

        # Canvas background sits on paper-2 (like Extract).
        self.setStyleSheet(f"CombineView {{ background: {tokens.PAPER_2}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # ── Root vertical: header + body row ─────────────────────────────────
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QWidget(self)
        body_row = QHBoxLayout(body)
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        self._canvas_widget = self._build_canvas()
        body_row.addWidget(self._canvas_widget, 1)
        body_row.addWidget(self._build_rail(), 0)
        root.addWidget(body, 1)

        # Initial render — empty state.
        self._rebuild_rows()
        self._refresh_stack_meta()
        self._rebuild_spines()
        self._update_action_bar()

    # ────────────────────────────────────────────────────────────────────────
    # Header
    # ────────────────────────────────────────────────────────────────────────
    def _build_header(self) -> QWidget:
        """Eyebrow + title + subtitle, bottom 1 px rule. Mirrors ExtractView."""
        bar = QWidget(self)
        bar.setObjectName("CombineHeader")
        bar.setStyleSheet(
            f"""
            QWidget#CombineHeader {{
                background: {tokens.PAPER_2};
                border-bottom: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(bar)
        row.setContentsMargins(40, 24, 40, 22)
        row.setSpacing(20)

        left = QWidget(bar)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        eyebrow = Label("Tool")
        eyebrow.setContentsMargins(0, 0, 0, 6)
        col.addWidget(eyebrow)

        title = QLabel("Combine PDFs", left)
        f = ui_font(tokens.FS_TITLE, QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing,
                           100 + tokens.LS_TITLE_EM * 100)
        title.setFont(f)
        title.setStyleSheet(f"color: {tokens.INK};")
        col.addWidget(title)

        subtitle = QLabel(
            "Merge multiple PDFs into a single file. Drag to reorder "
            "— the first item becomes the cover.",
            left,
        )
        subtitle.setFont(ui_font(13))
        subtitle.setStyleSheet(f"color: {tokens.INK_3};")
        # Deliberately NOT enabling word-wrap — see the subtitle-wrap bug fix
        # noted in ExtractView. The subtitle always fits on one line.
        subtitle.setContentsMargins(0, 4, 0, 0)
        col.addWidget(subtitle)

        row.addWidget(left)
        row.addStretch(1)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Main canvas (drop zone + stack header + rows)
    # ────────────────────────────────────────────────────────────────────────
    def _build_canvas(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"QScrollArea {{ background: {tokens.PAPER_2}; }}")

        inner = QWidget()
        inner.setStyleSheet(f"background: {tokens.PAPER_2};")
        col = QVBoxLayout(inner)
        col.setContentsMargins(40, 22, 40, 28)
        col.setSpacing(0)

        # 1) Drop zone.
        self._drop_zone = _DropZone(inner)
        self._drop_zone.browse_requested.connect(self._on_browse_files)
        self._drop_zone.files_dropped.connect(self._on_files_dropped)
        col.addWidget(self._drop_zone)

        # 2) Stack header (serif title + meta + Sort / Clear).
        col.addWidget(self._build_stack_header())

        # 3) Row container — filled by `_rebuild_rows`.
        self._rows_host = QWidget(inner)
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(6)
        col.addWidget(self._rows_host)

        col.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    def _build_stack_header(self) -> QWidget:
        bar = QWidget(self)
        # 28 top, 14 bottom margin per design spec.
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 28, 0, 14)
        row.setSpacing(8)

        # Left: serif "Your stack" + meta line below.
        left = QWidget(bar)
        lcol = QVBoxLayout(left)
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(2)

        title = QLabel("Your stack", left)
        title.setFont(serif_font(22, italic=True))
        title.setStyleSheet(f"color: {tokens.INK};")
        lcol.addWidget(title)

        self._stack_meta = QLabel("", left)
        self._stack_meta.setFont(mono_font(12))
        self._stack_meta.setStyleSheet(f"color: {tokens.INK_3};")
        lcol.addWidget(self._stack_meta)

        row.addWidget(left, 1, Qt.AlignmentFlag.AlignBottom)

        # Right: two ghost sm buttons.
        right = QWidget(bar)
        rrow = QHBoxLayout(right)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.setSpacing(4)

        self._sort_btn = Button("Sort A–Z", variant="ghost", size="sm")
        self._clear_btn = Button("Clear all", variant="ghost", size="sm")
        self._sort_btn.clicked.connect(self._on_sort_az)
        self._clear_btn.clicked.connect(self._on_clear_all)
        rrow.addWidget(self._sort_btn)
        rrow.addWidget(self._clear_btn)

        row.addWidget(right, 0, Qt.AlignmentFlag.AlignBottom)
        return bar

    # ────────────────────────────────────────────────────────────────────────
    # Right rail
    # ────────────────────────────────────────────────────────────────────────
    def _build_rail(self) -> QWidget:
        rail = QWidget(self)
        rail.setFixedWidth(tokens.RAIL_W_EXTRACT)
        rail.setObjectName("CombineRail")
        rail.setStyleSheet(
            f"""
            QWidget#CombineRail {{
                background: {tokens.PAPER};
                border-left: 1px solid {tokens.RULE};
            }}
            """
        )
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        col = QVBoxLayout(rail)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        col.addWidget(self._build_preview_block())
        col.addWidget(self._build_options_block())
        col.addWidget(self._build_saveas_block(), 1)
        col.addWidget(self._build_action_bar())
        return rail

    # ── Preview spine block ──────────────────────────────────────────────────
    def _build_preview_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("PreviewBlock")
        block.setStyleSheet(
            f"""
            QFrame#PreviewBlock {{
                border-bottom: 1px solid {tokens.RULE};
                background: transparent;
            }}
            """
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Preview spine"))

        # Spine stack — fixed-height band of vertical bars sitting on a dark
        # shelf strip. The bars are rebuilt on every file-list change.
        self._spine_band = QWidget(block)
        self._spine_band.setFixedHeight(120)
        self._spine_layout = QHBoxLayout(self._spine_band)
        self._spine_layout.setContentsMargins(0, 14, 0, 0)
        self._spine_layout.setSpacing(2)
        # Spines align to the bottom so taller ones rise from the shelf.
        self._spine_layout.setAlignment(Qt.AlignmentFlag.AlignBottom)
        col.addWidget(self._spine_band)

        # 6 px dark shelf below the spines — ink at 0.85 alpha.
        self._shelf = QFrame(block)
        self._shelf.setFixedHeight(6)
        shelf_col = QColor(tokens.INK)
        shelf_col.setAlphaF(0.85)
        self._shelf.setStyleSheet(
            f"background: rgba({shelf_col.red()},{shelf_col.green()},"
            f"{shelf_col.blue()},{shelf_col.alphaF()}); border-radius: 0 0 3px 3px;"
        )
        col.addWidget(self._shelf)

        # Caption under the shelf.
        caption = QLabel("Order matches the final document.", block)
        caption.setFont(ui_font(11))
        caption.setStyleSheet(f"color: {tokens.INK_4};")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setContentsMargins(0, 10, 0, 0)
        col.addWidget(caption)

        return block

    # ── Options block — three toggle rows ────────────────────────────────────
    def _build_options_block(self) -> QWidget:
        block = QFrame(self)
        block.setObjectName("OptionsBlock")
        block.setStyleSheet(
            f"""
            QFrame#OptionsBlock {{
                border-bottom: 1px solid {tokens.RULE};
                background: transparent;
            }}
            """
        )
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Options"))
        col.addSpacing(10)

        # Each option row wraps a Toggle + text label; clicking either toggles
        # the switch. Keep handles on the toggles so we can read their state
        # at combine time (state is informational — backend doesn't consume it).
        self._opt_bookmarks = self._make_option_row("Add bookmarks per file", True)
        self._opt_toc = self._make_option_row("Include table of contents", False)
        self._opt_compress = self._make_option_row("Compress output", True)

        col.addWidget(self._opt_bookmarks["row"])
        col.addSpacing(10)
        col.addWidget(self._opt_toc["row"])
        col.addSpacing(10)
        col.addWidget(self._opt_compress["row"])
        return block

    def _make_option_row(self, label_text: str, checked: bool) -> dict:
        """Build a clickable row with a Toggle + text label."""
        row_host = QFrame(self)
        row_host.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(row_host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        label = QLabel(label_text, row_host)
        label.setFont(ui_font(13))
        label.setStyleSheet(f"color: {tokens.INK_2};")
        row.addWidget(label, 1, Qt.AlignmentFlag.AlignVCenter)

        toggle = Toggle(checked=checked, parent=row_host)
        row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)

        # Click-anywhere-on-the-row toggles the switch. We install a custom
        # mousePressEvent on row_host instead of an event filter for simplicity.
        def _toggle_from_row(_event, t=toggle) -> None:
            t.toggle()

        row_host.mousePressEvent = _toggle_from_row  # type: ignore[assignment]
        return {"row": row_host, "toggle": toggle}

    # ── Save-as block ────────────────────────────────────────────────────────
    def _build_saveas_block(self) -> QWidget:
        block = QFrame(self)
        block.setStyleSheet("background: transparent;")
        col = QVBoxLayout(block)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(0)

        col.addWidget(Label("Save as"))
        col.addSpacing(8)

        self._filename_input = Input(prefix_icon="file")
        self._filename_input.set_text(self._filename)
        col.addWidget(self._filename_input)

        col.addSpacing(8)
        self._folder_input = _FolderInput(value=self._output_dir, prefix_icon="folder")
        self._folder_input.browse_clicked.connect(self._on_browse_folder)
        col.addWidget(self._folder_input)

        col.addStretch(1)
        return block

    # ── Action bar ───────────────────────────────────────────────────────────
    def _build_action_bar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("CombineActionBar")
        bar.setStyleSheet(
            f"""
            QFrame#CombineActionBar {{
                background: {tokens.PAPER_2};
                border-top: 1px solid {tokens.RULE};
            }}
            """
        )
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 20, 20, 20)
        row.setSpacing(8)

        self._cancel_btn = Button("Cancel", variant="ghost", size="md")
        self._cancel_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        row.addWidget(self._cancel_btn, 1)

        self._combine_btn = Button(
            "Combine 0 files", variant="accent", size="md", icon_name="combine",
        )
        self._combine_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._combine_btn.clicked.connect(self._on_combine_clicked)
        row.addWidget(self._combine_btn, 2)
        return bar

    # ════════════════════════════════════════════════════════════════════════
    # Row list rebuild + spine rebuild
    # ════════════════════════════════════════════════════════════════════════

    def _rebuild_rows(self) -> None:
        """Tear down every existing _FileRow and rebuild from `_files`."""
        # Clear.
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                # Hide first — setParent(None) on a still-visible widget
                # briefly promotes it to a top-level window before deleteLater
                # destroys it, which causes tiny blank windows to flash during
                # bulk rebuilds.
                w.hide()
                w.setParent(None)
                w.deleteLater()

        # Rebuild.
        last_idx = len(self._files) - 1
        for i, f in enumerate(self._files):
            row = _FileRow(
                file_id=f["id"],
                index=i,
                name=f["name"],
                pages=f["pages"],
                size_bytes=f["size_bytes"],
                modified_text=f["modified"],
                tone=f["tone"],
                is_first=(i == 0),
                is_last=(i == last_idx),
                selected=(f["id"] == self._selected_id),
            )
            row.clicked.connect(self._on_row_clicked)
            row.move_up.connect(lambda fid: self._on_move(fid, -1))
            row.move_down.connect(lambda fid: self._on_move(fid, +1))
            # Watch events so we can arm the hover-preview timer on row enter.
            row.installEventFilter(self)
            row.remove.connect(self._on_row_remove)
            self._rows_layout.addWidget(row)

    def _rebuild_spines(self) -> None:
        """Rebuild the preview-spine mini-rail from `_files`."""
        while self._spine_layout.count():
            item = self._spine_layout.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                # Hide first — see _rebuild_rows note.
                w.hide()
                w.setParent(None)
                w.deleteLater()

        # Empty state — leave the band blank; the shelf + caption still reads.
        for f in self._files:
            pages = max(1, int(f["pages"]))
            # Width and height scale with page count (see spec formulas).
            width_px = int(20 + min(pages, 40) * 2)
            height_px = int(60 + min(pages, 80) * 0.5)
            height_px = min(height_px, 120)  # cap to band height
            # Map tone name to its hex.
            tone_hex = {
                "warm": tokens.TONE_WARM,
                "cool": tokens.TONE_COOL,
                "moss": tokens.TONE_MOSS,
                "plum": tokens.TONE_PLUM,
            }.get(f["tone"], tokens.TONE_WARM)
            spine = _Spine(f["name"], tone_hex, height_px, width_px, self._spine_band)
            # Wider pages → stretch more; matches the JSX flex:pages.
            self._spine_layout.addWidget(spine, pages)
        # If no files, keep the band blank (no stretch) — shelf stays visible.
        self._spine_layout.addStretch(0 if not self._files else 0)

    def _refresh_stack_meta(self) -> None:
        """Update the 'N files · P pages · S MB combined' line under the title."""
        n = len(self._files)
        total_pages = sum(f["pages"] for f in self._files)
        total_bytes = sum(f["size_bytes"] for f in self._files)
        total_mb = total_bytes / (1024 * 1024)
        if n == 0:
            self._stack_meta.setText("No files yet — drop a PDF above to get started.")
        else:
            self._stack_meta.setText(
                f"{n} file{'' if n == 1 else 's'}  ·  {total_pages} pages  "
                f"·  {total_mb:.2f} MB combined"
            )

    # ════════════════════════════════════════════════════════════════════════
    # Interaction handlers
    # ════════════════════════════════════════════════════════════════════════

    def _on_browse_files(self) -> None:
        """Add PDFs / browse link → file picker → _add_files."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add PDFs", "", "PDF files (*.pdf)"
        )
        if not paths:
            return
        self._add_files(paths)

    def _on_files_dropped(self, paths: list[str]) -> None:
        """Handle drops — paths already filtered to .pdf."""
        self._add_files(paths)

    def _add_files(self, paths: list[str]) -> None:
        """Ingest `paths` → append descriptors → rebuild rows + spines + rail."""
        added = 0
        for p in paths:
            if not p.lower().endswith(".pdf") or not os.path.isfile(p):
                continue
            try:
                size_bytes = os.path.getsize(p)
                pages = _count_pages(p)
            except Exception:
                continue
            tone = _TONE_NAMES[(len(self._files)) % len(_TONE_NAMES)]
            self._files.append({
                "id": str(uuid.uuid4()),
                "path": p,
                "name": os.path.basename(p),
                "pages": pages,
                "size_bytes": size_bytes,
                "tone": tone,
                "modified": _relative_modified(p),
            })
            added += 1

        if added:
            self._rebuild_rows()
            self._refresh_stack_meta()
            self._rebuild_spines()
            self._update_action_bar()

    def _on_row_clicked(self, file_id: str) -> None:
        """Single-select row — clicking a different row updates selection."""
        if self._selected_id == file_id:
            return
        self._selected_id = file_id
        # Efficient path: toggle the `selected` flag on every row rather than
        # rebuilding. Iterate children of the rows layout.
        for i in range(self._rows_layout.count()):
            item = self._rows_layout.itemAt(i)
            if item is None:
                continue
            w = item.widget()
            if isinstance(w, _FileRow):
                # _file_id is private but we control both ends of this contract.
                w.set_selected(w._file_id == file_id)  # noqa: SLF001

    def _on_move(self, file_id: str, direction: int) -> None:
        """Swap the file at `file_id` with its neighbour (−1 up / +1 down)."""
        idx = next((i for i, f in enumerate(self._files) if f["id"] == file_id), -1)
        if idx < 0:
            return
        ni = idx + direction
        if ni < 0 or ni >= len(self._files):
            return
        self._files[idx], self._files[ni] = self._files[ni], self._files[idx]
        self._rebuild_rows()
        self._rebuild_spines()
        # Meta doesn't change on reorder — skip refresh.

    def _on_row_remove(self, file_id: str) -> None:
        """Remove a file from the stack by id."""
        self._files = [f for f in self._files if f["id"] != file_id]
        if self._selected_id == file_id:
            self._selected_id = None
        self._rebuild_rows()
        self._refresh_stack_meta()
        self._rebuild_spines()
        self._update_action_bar()

    def _on_sort_az(self) -> None:
        """Alphabetical sort by filename (case-insensitive)."""
        self._files = sorted(self._files, key=lambda f: f["name"].lower())
        self._rebuild_rows()
        self._rebuild_spines()
        # Order changes but totals don't — keep meta as-is.

    def _on_clear_all(self) -> None:
        """Empty the stack."""
        self._files.clear()
        self._selected_id = None
        self._rebuild_rows()
        self._refresh_stack_meta()
        self._rebuild_spines()
        self._update_action_bar()

    # ── Rail handlers ────────────────────────────────────────────────────────
    def _on_browse_folder(self) -> None:
        """Folder picker for the Save-as block."""
        current = self._folder_input.text() or self._output_dir
        folder = QFileDialog.getExistingDirectory(
            self, "Choose output folder", current
        )
        if not folder:
            return
        self._output_dir = folder
        self._folder_input.set_text(folder)

    def _on_cancel_clicked(self) -> None:
        """Cancel — clears selection only (doesn't abort a running combine)."""
        self._selected_id = None
        # Refresh row styles without full rebuild.
        for i in range(self._rows_layout.count()):
            item = self._rows_layout.itemAt(i)
            if item is None:
                continue
            w = item.widget()
            if isinstance(w, _FileRow):
                w.set_selected(False)

    # ════════════════════════════════════════════════════════════════════════
    # Combine job
    # ════════════════════════════════════════════════════════════════════════

    def _update_action_bar(self) -> None:
        """Sync the combine button label + enabled state to current files."""
        n = len(self._files)
        self._combine_btn.setText(f"Combine {n} file{'' if n == 1 else 's'}")
        # Need at least 2 files, and no job already running.
        busy = self._current_job is not None
        self._combine_btn.setEnabled(n >= 2 and not busy)
        self._cancel_btn.setEnabled(not busy)

    def _on_combine_clicked(self) -> None:
        """Combine button → save dialog → dispatch the _CombineJob."""
        if len(self._files) < 2:
            return  # button should already be disabled

        # Save dialog pre-filled with the rail's filename + folder.
        self._filename = self._filename_input.text().strip() or self._filename
        if not self._filename.lower().endswith(".pdf"):
            self._filename += ".pdf"
        default_path = os.path.join(self._folder_input.text(), self._filename)
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save combined PDF", default_path, "PDF files (*.pdf)"
        )
        if not dest:
            return

        paths = [f["path"] for f in self._files]
        job = _CombineJob(paths, dest, self._combine_signals)
        self._current_job = job
        self._combine_btn.setText("Combining…")
        self._combine_btn.setEnabled(False)
        self._cancel_btn.setEnabled(False)
        self._pool.start(job)

    def _on_combine_succeeded(self, dest: str) -> None:
        self._current_job = None
        show_toast(self._canvas_widget, f"Saved {os.path.basename(dest)}",
                   kind="success")
        self._update_action_bar()

    def _on_combine_failed(self, message: str) -> None:
        self._current_job = None
        show_toast(self._canvas_widget, f"Combine failed: {message}",
                   kind="error")
        self._update_action_bar()

    # ════════════════════════════════════════════════════════════════════════
    # Hover-preview (first-page preview of a file row on 700 ms hover)
    # ════════════════════════════════════════════════════════════════════════

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if not isinstance(obj, _FileRow):
            return super().eventFilter(obj, event)
        et = event.type()
        if et == QEvent.Type.Enter:
            self._begin_hover(obj)
        elif et == QEvent.Type.Leave:
            self._cancel_hover_preview()
        elif et == QEvent.Type.MouseMove:
            self._on_hover_move()
        elif et == QEvent.Type.MouseButtonPress:
            self._cancel_hover_preview()
        return super().eventFilter(obj, event)

    def _begin_hover(self, row: "_FileRow") -> None:
        """Enter — arm the 700 ms timer for a first-page preview."""
        if self._hover_row is not row:
            self._cancel_hover_preview()
        self._hover_row = row
        self._hover_file_id = row._file_id
        self._hover_anchor_pos = QCursor.pos()
        self._hover_timer.start(700)

    def _on_hover_move(self) -> None:
        """MouseMove while hovering — restart the timer if the cursor drifted."""
        if self._hover_preview is not None and self._hover_preview.isVisible():
            return
        if self._hover_anchor_pos is None:
            return
        p = QCursor.pos()
        dx = p.x() - self._hover_anchor_pos.x()
        dy = p.y() - self._hover_anchor_pos.y()
        if (dx * dx + dy * dy) > (12 * 12):
            self._hover_anchor_pos = p
            self._hover_timer.start(700)

    def _on_hover_timer_fired(self) -> None:
        """Timer elapsed — render the file's first page at preview resolution."""
        fid = self._hover_file_id
        if fid is None:
            return
        f = next((f for f in self._files if f["id"] == fid), None)
        if f is None:
            return

        if self._hover_preview is None:
            self._hover_preview = HoverPreview(self)

        self._hover_request_token += 1
        token = self._hover_request_token

        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None

        job = HoverPreviewJob(
            f["path"], page_idx=0, rotation=0,
            signals=self._hover_signals, target_w=420,
        )
        job._token = token  # type: ignore[attr-defined]
        self._hover_current_job = job
        self._pool.start(job)

    def _on_preview_render_ready(
        self, src: str, page_idx: int, rotation: int, pix: QPixmap,
    ) -> None:
        if self._hover_row is None or self._hover_preview is None:
            return
        job = self._hover_current_job
        token = getattr(job, "_token", None) if job is not None else None
        if token is not None and token != self._hover_request_token:
            return  # stale
        # Verify the hovered row's file is still the one we rendered.
        fid = self._hover_file_id
        f = next((f for f in self._files if f["id"] == fid), None)
        if f is None or f["path"] != src:
            return
        self._hover_preview.set_pixmap(pix)
        self._hover_preview.show_near(QCursor.pos())
        self._hover_current_job = None

    def _on_preview_render_failed(self, _message: str) -> None:
        """Silent on hover-preview failure — don't spam toasts."""
        self._hover_current_job = None

    def _cancel_hover_preview(self) -> None:
        self._hover_timer.stop()
        self._hover_row = None
        self._hover_file_id = None
        self._hover_anchor_pos = None
        self._hover_request_token += 1
        if self._hover_current_job is not None:
            self._hover_current_job.cancel()
            self._hover_current_job = None
        if self._hover_preview is not None:
            self._hover_preview.hide()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Clean up hover-preview state before teardown."""
        self._cancel_hover_preview()
        if self._hover_preview is not None:
            self._hover_preview.deleteLater()
            self._hover_preview = None
        super().closeEvent(event)
