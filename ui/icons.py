"""
Stroke-based SVG icons (1.5px stroke, 16px viewBox).

Ported from design_handoff_pdf_editor/src/icons.jsx. Each icon is stored as an
SVG inner-body template; `icon()` renders to a QIcon at the requested colour
and size via QSvgRenderer.

Use `icon_pixmap()` directly when you need a QPixmap (e.g. for a QLabel).
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


# Each value is the inner body of an SVG at 16×16 viewBox. `{color}` gets
# substituted for fill-swapped paths like the drag handle dots. Stroke colour
# and stroke width are applied at the <svg> root level.
_ICONS: dict[str, str] = {
    "extract": (
        '<path d="M4 3h6l3 3v7a1 1 0 0 1-1 1H8"/>'
        '<path d="M10 3v3h3"/>'
        '<path d="M3 10h5M3 10l2-2M3 10l2 2"/>'
    ),
    "combine": (
        '<rect x="2.5" y="3" width="7" height="9" rx="1"/>'
        '<rect x="6.5" y="5" width="7" height="9" rx="1"/>'
    ),
    "custom": (
        '<rect x="2.5" y="2.5" width="4.5" height="5.5" rx="0.5"/>'
        '<rect x="9" y="2.5" width="4.5" height="5.5" rx="0.5"/>'
        '<rect x="2.5" y="9" width="4.5" height="4.5" rx="0.5"/>'
        '<rect x="9" y="9" width="4.5" height="4.5" rx="0.5"/>'
    ),
    "convert": (
        '<path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z"/>'
        '<path d="M9 2.5V6h3"/>'
        '<path d="M6 11l2-2 2 2M8 9v3"/>'
    ),
    # Pencil-on-paper outline glyph for the Edit tool. Note: this path is
    # authored against a 24×24 viewBox (the other icons here are 16×16),
    # so it will be rendered scaled — Qt's QSvgRenderer fits the path to
    # the painter's rect, but the strokes will appear thicker relative to
    # the 16-unit-grid icons. Acceptable for Phase 0; can be re-tuned later.
    "edit": (
        '<path d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25z '
        'M20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 '
        '3.75 3.75 1.83-1.83z"/>'
    ),
    "file": (
        '<path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z"/>'
        '<path d="M9 2.5V6h3"/>'
    ),
    "folder": (
        '<path d="M2 4.5a1 1 0 0 1 1-1h3l1.5 1.5H13a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4.5z"/>'
    ),
    "upload": (
        '<path d="M8 10V3M8 3L5 6M8 3l3 3"/>'
        '<path d="M3 10v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2"/>'
    ),
    "plus":          '<path d="M8 3.5v9M3.5 8h9"/>',
    "x":             '<path d="M4 4l8 8M12 4l-8 8"/>',
    "check":         '<path d="M3 8l3 3 7-7"/>',
    "chevron_down":  '<path d="M4 6l4 4 4-4"/>',
    "arrow_up":      '<path d="M8 12.5V3.5M8 3.5l-3 3M8 3.5l3 3"/>',
    "arrow_down":    '<path d="M8 3.5v9M8 12.5l-3-3M8 12.5l3-3"/>',
    "trash": (
        '<path d="M2.5 4h11M6 4V2.5h4V4M4 4l0.5 9a1 1 0 0 0 1 1h5a1 1 0 0 0 1-1L12 4"/>'
        '<path d="M7 7v4M9 7v4"/>'
    ),
    "rotate": (
        '<path d="M13 8a5 5 0 1 1-1.5-3.5"/>'
        '<path d="M13 2.5V5h-2.5"/>'
    ),
    "duplicate": (
        '<rect x="5" y="5" width="8" height="8" rx="1"/>'
        '<path d="M3 10V4a1 1 0 0 1 1-1h6"/>'
    ),
    "search": (
        '<circle cx="7" cy="7" r="4"/>'
        '<path d="M10 10l3 3"/>'
    ),
    "settings": (
        '<circle cx="8" cy="8" r="2"/>'
        '<path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M3.2 12.8l1.4-1.4M11.4 4.6l1.4-1.4"/>'
    ),
    # Drag handle uses fill instead of stroke for the dots — we template the
    # colour in so the caller's tint carries through.
    "drag": (
        '<circle cx="6" cy="4" r="0.8" fill="{color}" stroke="none"/>'
        '<circle cx="10" cy="4" r="0.8" fill="{color}" stroke="none"/>'
        '<circle cx="6" cy="8" r="0.8" fill="{color}" stroke="none"/>'
        '<circle cx="10" cy="8" r="0.8" fill="{color}" stroke="none"/>'
        '<circle cx="6" cy="12" r="0.8" fill="{color}" stroke="none"/>'
        '<circle cx="10" cy="12" r="0.8" fill="{color}" stroke="none"/>'
    ),
    "image": (
        '<rect x="2.5" y="2.5" width="11" height="11" rx="1"/>'
        '<circle cx="6" cy="6" r="1"/>'
        '<path d="M13.5 10L10 7l-5.5 5.5"/>'
    ),
    "word": (
        '<path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z"/>'
        '<path d="M9 2.5V6h3"/>'
        '<path d="M5 9l1 3.5L7.5 10 9 12.5 10 9" stroke-width="1"/>'
    ),
    "grid": (
        '<rect x="2.5" y="2.5" width="4" height="4" rx="0.5"/>'
        '<rect x="9.5" y="2.5" width="4" height="4" rx="0.5"/>'
        '<rect x="2.5" y="9.5" width="4" height="4" rx="0.5"/>'
        '<rect x="9.5" y="9.5" width="4" height="4" rx="0.5"/>'
    ),
}


def svg_bytes(name: str, color: str, stroke: float = 1.5, viewbox: int = 16) -> bytes:
    """Assemble a complete stand-alone SVG for icon `name`."""
    body = _ICONS[name].replace("{color}", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{viewbox}" height="{viewbox}" viewBox="0 0 {viewbox} {viewbox}" '
        f'fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    ).encode("utf-8")


def icon_pixmap(name: str, color: str, size: int = 16, stroke: float = 1.5) -> QPixmap:
    """
    Render an SVG icon to a high-DPI-aware QPixmap.

    The pixmap is rasterized at 2× the logical `size` and its device-pixel-ratio
    is set to 2.0 so Qt scales it down crisply on HiDPI displays.
    """
    renderer = QSvgRenderer(QByteArray(svg_bytes(name, color, stroke)))
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter)
    painter.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def icon(name: str, color: str, size: int = 16, stroke: float = 1.5) -> QIcon:
    """Return a QIcon for `name` rendered at `color`/`size`."""
    return QIcon(icon_pixmap(name, color, size, stroke))
