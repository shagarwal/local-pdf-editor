"""
Design tokens for Folio.

The source of truth is the OKLCH spec in
`design_handoff_pdf_editor/README.md`. Colors are declared here in OKLCH and
converted to sRGB hex at import time so the design file and the code stay in
sync — if the design spec changes an OKLCH value, just update it here.

QSS doesn't understand oklch() (as of Qt 6.6), so we bake the sRGB conversion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


# ─── OKLCH → sRGB conversion ──────────────────────────────────────────────────
# Reference: Björn Ottosson's Oklab/Oklch definition.
# https://bottosson.github.io/posts/oklab/

def _oklch_to_linear_rgb(L: float, C: float, h_deg: float) -> tuple[float, float, float]:
    """OKLCH → linear sRGB (unclamped, in 0..1 range for in-gamut colors)."""
    h_rad = math.radians(h_deg)
    a = C * math.cos(h_rad)
    b = C * math.sin(h_rad)

    # OKLab → LMS (linear cone response)
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b

    l = l_ ** 3
    m = m_ ** 3
    s = s_ ** 3

    # LMS → linear sRGB
    r =  4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return r, g, b


def _linear_to_srgb(u: float) -> float:
    """Gamma-companding for a single linear-light channel → sRGB (0..1)."""
    if u <= 0.0031308:
        return 12.92 * u
    return 1.055 * (u ** (1 / 2.4)) - 0.055


def oklch_rgb(L: float, C: float, h_deg: float) -> tuple[int, int, int]:
    """Convert OKLCH (L: 0..1, C: ~0..0.4, h: 0..360°) to an sRGB 0..255 tuple."""
    r_lin, g_lin, b_lin = _oklch_to_linear_rgb(L, C, h_deg)
    r = max(0.0, min(1.0, _linear_to_srgb(r_lin)))
    g = max(0.0, min(1.0, _linear_to_srgb(g_lin)))
    b = max(0.0, min(1.0, _linear_to_srgb(b_lin)))
    return round(r * 255), round(g * 255), round(b * 255)


def oklch_hex(L: float, C: float, h_deg: float) -> str:
    """OKLCH → `#rrggbb`. Convenient for QSS."""
    r, g, b = oklch_rgb(L, C, h_deg)
    return f"#{r:02x}{g:02x}{b:02x}"


def oklch_rgba_str(L: float, C: float, h_deg: float, alpha: float) -> str:
    """OKLCH → `rgba(r, g, b, a)` QSS string. Use when you need transparency."""
    r, g, b = oklch_rgb(L, C, h_deg)
    return f"rgba({r}, {g}, {b}, {alpha})"


# ─── Base tokens (direct from design README) ──────────────────────────────────

# Ink — text on light surfaces
INK    = oklch_hex(0.18, 0.012, 60)   # primary text, active dark surfaces
INK_2  = oklch_hex(0.30, 0.010, 60)   # secondary text, buttons
INK_3  = oklch_hex(0.48, 0.008, 60)   # tertiary / muted
INK_4  = oklch_hex(0.62, 0.006, 60)   # quaternary / meta

# Paper — light surfaces
PAPER   = oklch_hex(0.985, 0.004, 80)  # cards, primary surface
PAPER_2 = oklch_hex(0.965, 0.005, 80)  # canvas background
PAPER_3 = oklch_hex(0.935, 0.005, 80)  # subtle fill

# Rules — borders
RULE   = oklch_hex(0.90, 0.005, 80)   # 1px borders
RULE_2 = oklch_hex(0.82, 0.006, 80)   # stronger borders, dashed drop zones

# Accent — terracotta primary + moss confirm
ACCENT     = oklch_hex(0.58, 0.17, 30)   # terracotta primary accent
ACCENT_INK = oklch_hex(0.98, 0.02, 30)   # text on accent
ACCENT_2   = oklch_hex(0.55, 0.12, 150)  # moss — reserved for positive/confirm

# Sidebar — dark surface palette
SIDEBAR      = oklch_hex(0.20, 0.010, 60)
SIDEBAR_2    = oklch_hex(0.26, 0.010, 60)
SIDEBAR_INK  = oklch_hex(0.88, 0.005, 60)
SIDEBAR_MUTE = oklch_hex(0.62, 0.008, 60)

# Tone palette — thumbnails, card accents, spine preview
TONE_WARM = oklch_hex(0.88, 0.06,  60)
TONE_COOL = oklch_hex(0.85, 0.05, 220)
TONE_MOSS = oklch_hex(0.84, 0.06, 150)
TONE_PLUM = oklch_hex(0.84, 0.06, 330)

TONES: tuple[str, str, str, str] = (TONE_WARM, TONE_COOL, TONE_MOSS, TONE_PLUM)

# Edit-canvas selection-handle blue. Chosen for high contrast against typical
# page content (which is usually black text on white) so resize/rotate handles
# remain visible without clashing with the terracotta ACCENT.
HANDLE_BLUE = oklch_hex(0.62, 0.18, 245)


# ─── Alpha overlays (sidebar active/hover, drag-over tint, etc.) ──────────────
# These are alpha-tinted whites / accents that QSS needs as rgba strings.

WHITE_A_ACTIVE = "rgba(255, 255, 255, 0.08)"  # sidebar active tile bg
WHITE_A_HOVER  = "rgba(255, 255, 255, 0.04)"  # sidebar hover
WHITE_A_RULE   = "rgba(255, 255, 255, 0.06)"  # sidebar top-border

# Drag-over tint on the combine/convert drop zone (accent at 0.04)
ACCENT_A_DROP = oklch_rgba_str(0.58, 0.17, 30, 0.04)

# Focus ring on selected file row (ink at 0.15-ish — design says "3px ink-alpha")
INK_A_RING = oklch_rgba_str(0.18, 0.012, 60, 0.12)

# Selected-card drop shadow (design: accent at 0.3)
ACCENT_A_SHADOW = oklch_rgba_str(0.58, 0.17, 30, 0.30)


# ─── Shadows ──────────────────────────────────────────────────────────────────
# Qt uses QGraphicsDropShadowEffect — these constants feed into it.
# The design defines:
#   --shadow-sm: 0 1px 0 rgba(ink, .04), 0 1px 2px rgba(ink, .04)
#   --shadow-md: 0 1px 0 rgba(ink, .04), 0 8px 24px -8px rgba(ink, .12)
# We approximate with a single QGraphicsDropShadowEffect per element.

@dataclass(frozen=True)
class Shadow:
    blur: int
    dx: int
    dy: int
    color_alpha: float  # alpha in 0..1 over INK


SHADOW_SM = Shadow(blur=2,  dx=0, dy=1, color_alpha=0.08)
SHADOW_MD = Shadow(blur=24, dx=0, dy=8, color_alpha=0.12)


# ─── Radii ────────────────────────────────────────────────────────────────────
RADIUS_SM = 6
RADIUS    = 10
RADIUS_LG = 14

# The design also uses 4px radius on page cards — that's tiny enough to just
# inline, but we name it for clarity.
RADIUS_PAGE = 4

# 12px radius on cards (source-file card, stat card)
RADIUS_CARD = 12


# ─── Spacing (4px grid — not a formal scale) ──────────────────────────────────
# Commonly-used values in the design. Import by name, e.g. `tokens.SPACE_14`.
SPACE_4  = 4
SPACE_6  = 6
SPACE_8  = 8
SPACE_10 = 10
SPACE_12 = 12
SPACE_14 = 14
SPACE_18 = 18
SPACE_20 = 20
SPACE_24 = 24
SPACE_26 = 26
SPACE_28 = 28
SPACE_32 = 32
SPACE_40 = 40


# ─── Typography scale (pixels) ────────────────────────────────────────────────
FS_BODY   = 14   # 14/1.45 body
FS_BUTTON = 13
FS_META   = 12   # 11–12.5 caption/meta
FS_LABEL  = 11   # uppercase labels
FS_TITLE  = 22   # view title (600)
FS_SERIF  = 24   # italic serif section titles (22–24)

# Font-feature-settings for Inter (design spec: cv11, ss01, ss03).
# Qt 6 exposes this via QFont.setFeatures() on newer builds, but QSS doesn't
# support it. For now we rely on variable-font defaults; keeping the list here
# so the shell can apply it programmatically.
INTER_FEATURES = ("cv11", "ss01", "ss03")

# Letter-spacing in em (Qt uses QFont.setLetterSpacing in percentage/absolute).
LS_BODY_EM  = -0.005
LS_TITLE_EM = -0.02
LS_LABEL_EM =  0.04


# ─── Layout constants ─────────────────────────────────────────────────────────
SIDEBAR_W = 240
RAIL_W_EXTRACT = 320  # extract + combine + convert right rail width
RAIL_W_CUSTOM  = 300  # custom combine right rail
SOURCES_RAIL_W = 220  # custom combine left sources rail

# Page-card grid min column widths (design spec)
PAGE_CARD_MIN_EXTRACT = 112
PAGE_CARD_MIN_CUSTOM  = 130
CONVERT_CARD_MIN      = 180

# Aspect ratios
PAGE_CARD_ASPECT = 0.77   # width/height (a page is taller than it is wide)
