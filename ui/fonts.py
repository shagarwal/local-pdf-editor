"""
Font loader — registers bundled TTFs with Qt's font database.

Must be called ONCE after `QApplication(...)` has been instantiated. After
`load_fonts()` returns, use the module-level `UI_FAMILY`, `SERIF_FAMILY`, and
`MONO_FAMILY` constants in QFont / QSS / stylesheet interpolation.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterable

from PySide6.QtGui import QFontDatabase


def _resource_base() -> Path:
    """
    Resolve the base directory for bundled resources.

    When frozen by PyInstaller, `sys._MEIPASS` points to the temp dir where
    the bundle's `datas` entries have been extracted. In a normal dev run,
    the bundle root is the project root (two levels up from this file).
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


_FONT_DIR = _resource_base() / "resources" / "fonts"

# Populated by load_fonts(); readable after startup.
UI_FAMILY: str    = "Inter"              # canonical fallback if load fails
SERIF_FAMILY: str = "Instrument Serif"
MONO_FAMILY: str  = "JetBrains Mono"


def _pick(loaded: Iterable[str], *candidates: str) -> str | None:
    """Pick the first candidate that appears in `loaded` (exact or substring)."""
    loaded_lower = {f.lower(): f for f in loaded}
    for c in candidates:
        if c.lower() in loaded_lower:
            return loaded_lower[c.lower()]
    # Substring fallback — Inter-Variable may register as "Inter" or "Inter 18pt".
    for c in candidates:
        needle = c.split()[0].lower()
        for k, v in loaded_lower.items():
            if needle in k:
                return v
    return None


def load_fonts() -> dict[str, str]:
    """
    Register all TTFs under resources/fonts/.

    Returns a dict {ui, serif, mono} of the resolved family names so callers
    can log what actually loaded.
    """
    global UI_FAMILY, SERIF_FAMILY, MONO_FAMILY

    loaded_families: set[str] = set()

    if _FONT_DIR.exists():
        for ttf in sorted(_FONT_DIR.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(ttf))
            if font_id >= 0:
                for fam in QFontDatabase.applicationFontFamilies(font_id):
                    loaded_families.add(fam)

    ui    = _pick(loaded_families, "Inter")
    serif = _pick(loaded_families, "Instrument Serif")
    mono  = _pick(loaded_families, "JetBrains Mono")

    # If any lookup failed, fall back to Qt's system family resolver — it'll
    # pick whatever is closest (e.g. "Arial" if Inter isn't installed).
    if ui:
        UI_FAMILY = ui
    if serif:
        SERIF_FAMILY = serif
    if mono:
        MONO_FAMILY = mono

    return {"ui": UI_FAMILY, "serif": SERIF_FAMILY, "mono": MONO_FAMILY}
