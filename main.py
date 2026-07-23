"""
Folio PDF editor — application entry point.

Launches the PySide6 Qt app, loads bundled fonts, applies the global UI font
and surface colour, then hands off to `ui.shell.MainWindow`.

Replaces the original CustomTkinter UI — the legacy module has been removed.
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from ui import fonts, tokens
from ui.primitives import ui_font
from ui.shell import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    # Organization + application names are what QSettings keys off of when we
    # persist the active tool id. Match the values in ui/shell.py.
    app.setApplicationName("Folio")
    app.setOrganizationName("Folio")

    # Load bundled fonts BEFORE constructing any widgets so Inter/Instrument
    # Serif/JetBrains Mono are available to QSS and QFont lookups.
    resolved = fonts.load_fonts()
    print(f"[fonts] loaded: {resolved}", file=sys.stderr)

    # Default app font — Inter @ 14px. Individual widgets override as needed
    # via ui.primitives.ui_font()/mono_font()/serif_font(). The helper sets
    # PreferNoHinting + PreferAntialias for Inter-class crispness at small sizes.
    app.setFont(ui_font(tokens.FS_BODY, QFont.Weight.Normal))

    # Fallback QSS — gives every unpainted surface the paper-2 canvas colour
    # and paints a dark tooltip. Kept deliberately minimal so per-widget
    # setFont() calls (via ui_font / mono_font / serif_font in primitives.py)
    # aren't overridden by a global QSS font rule.
    app.setStyleSheet(
        f"""
        QMainWindow {{ background: {tokens.PAPER_2}; }}
        QToolTip {{
            background: {tokens.INK};
            color: {tokens.PAPER};
            border: 1px solid {tokens.INK_2};
            padding: 4px 8px;
            font-size: {tokens.FS_META}px;
        }}
        """
    )

    win = MainWindow()
    # Launch maximized — the editor's three-column Edit layout (and the
    # thumbnail grids elsewhere) benefit from every pixel available. The
    # 1280×840 default set in MainWindow.__init__ remains the size the
    # window returns to when the user un-maximizes it.
    win.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
