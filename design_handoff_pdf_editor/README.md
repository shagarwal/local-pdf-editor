# Handoff: Folio PDF Editor Redesign

## Overview

A full redesign of a desktop PDF editing application ("Folio") that modernizes a dated, stepped-form interface into a contemporary editorial workspace. Covers four tools: **Extract Pages**, **Combine PDFs**, **Custom Combine**, and **Convert to PDF**.

## About the Design Files

The files in this bundle are **design references created in HTML/JSX** — interactive prototypes showing the intended look and behavior. They are NOT production code to copy directly.

Your task is to **recreate these designs in the target codebase's existing environment** (React, Vue, Electron, native desktop, SwiftUI, etc.) using its established component library, routing, state, and styling patterns. If no frontend exists yet, choose the most appropriate framework for a desktop PDF tool and implement these designs there.

The prototypes use inline React via Babel Standalone + inline style objects for rapid iteration — do not replicate that setup. Translate to the project's real component primitives, design tokens, and CSS approach (CSS Modules, Tailwind, styled-components, etc.).

## Fidelity

**High-fidelity.** All colors, typography, spacing, radii, shadows, and interaction states are specified at production fidelity. Pixel-perfect recreation is the goal, but the implementation should bind to the target codebase's existing tokens/components where any overlap.

---

## Screens / Views

### 0. App Shell

- **Layout:** Full-viewport flex row. Left: fixed 240px sidebar. Right: main content area that fills remaining width. Height: 100vh, `overflow: hidden`.
- **Sidebar** (`src/sidebar.jsx`): dark surface (`--sidebar: oklch(0.20 0.010 60)`). Contains, top-to-bottom:
  - **Brand block** — 26×26 rounded square logo mark (`ƒ` glyph, gradient from accent to deeper accent), brand name "Folio" + uppercase plan tag "PDF Workshop", settings icon button.
  - **Search field** — dark inset pill, 6/9 padding, `IconSearch` + "Search tools, files…" placeholder + `⌘K` keyboard hint.
  - **Tools section** — uppercase label "Tools" + 4 nav items. Active item: white-alpha background `oklch(1 0 0 / 0.08)`, terracotta accent bar on the left edge (2px wide, inset -12px from label). Hover: `oklch(1 0 0 / 0.04)`.
  - **Recent section** — scrollable list of recent files, each row with `IconFile`, truncated name, mono-font relative timestamp.
  - **User chip** (bottom, top border `oklch(1 0 0 / 0.06)`) — circular avatar with blue gradient, "Alex Gardner" + "Local workspace" subtitle, chevron down.

- **Main area** — `background: var(--paper-2)`. Each view: header row + split body (canvas + right rail).

### 1. Extract Pages view

- **Purpose:** pick specific pages from a source PDF and save as new file.
- **Header:** uppercase eyebrow "Tool", 22px/600 title "Extract Pages", 13px subtitle "Pull specific pages from a PDF and save them as a new file.".
- **Canvas (left, flex:1, padding 0 40px 28px):**
  - **Source file card** — rounded 12px, 1px rule border, shadow-sm. 42px PDF thumbnail + `PDF` badge + filename (14px/550) + metadata mono row ("24 pages · 3.2 MB · Opened 2m ago") + ghost "Replace" button.
  - **Section heading** — 24px italic serif "Select the pages to keep" + 12.5px subtitle ("Click to toggle · Shift-click for a range…"). Right-aligned "Select all" and "Clear" ghost buttons.
  - **Page grid** — CSS grid, `repeat(auto-fill, minmax(112px, 1fr))`, 14px gap. Each page card:
    - `aspect-ratio: 0.77`, white bg, 4px radius, soft shadow.
    - Interior: 8 thin lines simulating text + accented header block. Lines tinted terracotta when selected.
    - Footer strip: mono page number `01`, `02`, … + checkmark when selected.
    - Selected state: 2px terracotta border + drop shadow `oklch(0.55 0.17 30 / 0.3)`.
    - Hover (not selected): `translateY(-1px)`.
- **Right rail (320px, border-left, bg var(--paper)):**
  - **Selection pattern** — `Input` with value like "1, 3, 5-8". Helper text and 3 preset chips (mono, small rounded tags).
  - **Summary** — stat rows: "Pages selected X / 24", "Est. output size X.X MB", "Est. processing < 1s". Label left, mono value right.
  - **Save as** — filename `Input` with file icon prefix, folder `Input` with folder icon prefix and "Browse" action in a right-bordered button.
  - **Action bar** (bottom, sticky, bg var(--paper-2), top rule) — "Cancel" ghost (flex:1) + "Extract N pages" accent button (flex:2) with extract icon.

### 2. Combine PDFs view

- **Header:** eyebrow "Tool", title "Combine PDFs", subtitle "Merge multiple PDFs into a single file. Drag to reorder — the first item becomes the cover.".
- **Canvas:**
  - **Drop zone** — 1.5px dashed border (`--rule-2`, or `--accent` when drag-over), 12px radius, 28/24 padding, horizontal flex. Upload icon block (48px, paper-2 bg) + text "Drop PDFs here, or [browse your files]" + "Add PDFs" secondary button. Drag-over bg: `oklch(0.58 0.17 30 / 0.04)`.
  - **Stack header** — "Your stack" (22px italic serif) + meta "N files · N pages · N.NN MB combined" + "Sort A–Z" / "Clear all" ghost buttons.
  - **File rows** — `FileRow` component. Horizontal flex: drag handle (fades in on hover) + mono index + `PdfThumb` 34px + name block (`PDF` badge + filename + mono meta "pages · size · Modified X") + action cluster (move up, move down, remove). Selected row: `--ink-2` border, 3px ink-alpha focus ring. `cursor: grab`.
- **Right rail:**
  - **Preview spine** — visual representation where each file is a vertical "book spine" bar with height scaled to page count and width scaled to page count (`flex: pages`). Bar color from tone (warm/cool/moss/plum). Label written bottom-up inside spine, mono 9.5px. Below: 6px dark base "shelf" bar.
  - **Options** — three toggles: "Add bookmarks per file" (default on), "Include table of contents" (off), "Compress output" (default on). Toggle is a 28×16 pill, `--ink` when on.
  - **Save as** — same pattern as Extract.
  - **Action bar** — "Cancel" + "Combine N files" accent.

### 3. Custom Combine view

- **Header:** title "Custom Combine", subtitle "Build a PDF page-by-page. Drag to reorder, rotate, duplicate, or remove any page.". Right side of header: keyboard hints — `⌘` kbd "click to multi-select" · `R` kbd "rotate".
- **Secondary toolbar** (40px tall, white bg, 1px bottom rule): "Add PDFs" secondary button, vertical divider, then Rotate / Duplicate / Remove ghost buttons (opacity 0.4 when nothing selected, otherwise 1). Right-aligned selection counter + page count mono.
- **Left rail (220px, bg var(--paper), right rule):**
  - "Sources" label + list of source PDFs in use. Each row: 24px thumbnail + name + "N pages in use" mono caption. Hover: paper-2 bg.
  - "Add another PDF" dashed full-width button.
  - Separate "Tips" section with short guidance and inline `Kbd` components.
- **Canvas (flex:1, overflow auto, 24/32/40 padding):**
  - Background: subtle diagonal hatch pattern `repeating-linear-gradient(135deg, var(--paper-2) 0 10px, oklch(0.95 0.005 80) 10px 11px)`.
  - Grid `repeat(auto-fill, minmax(130px, 1fr))`, 18px gap.
  - **Page card** — 0.77 aspect, white, 4px radius. Thick tone-colored 3px strip at top. Interior lines (rotated by `page.rot` with 250ms ease transition). Bottom mono footer: page index + "source·page" text fading behind a white gradient. Hover reveals three 20×20 quick actions (rotate/duplicate/X) top-right.
  - Selected: 2px terracotta ring + drop shadow.
  - Drag reorder: gap indicator `DropGap` — dashed terracotta box in the drop slot.
- **Right rail (300px):**
  - Document stats (Total pages / Sources / Est. size).
  - **Page size** 2×2 chip grid (A4, Letter, A3, Match source). Active chip: `--ink-2` border + paper-2 bg.
  - Save as block + action bar ("Save N pages").

### 4. Convert to PDF view

- **Header:** title "Convert to PDF", subtitle "Turn images, Word documents, and other files into a single PDF.".
- **Canvas:**
  - **Drop zone** — larger version (56px icon block, 15px title). Subtitle lists accepted types.
  - **Queue** section header "Queue" (italic serif).
  - **Card grid** `repeat(auto-fill, minmax(180px, 1fr))`, 14px gap.
    - **ConvertCard** — 10px radius, 1px rule. Top half: 1.1 aspect ratio tone-colored background at 0.6 opacity; inset 14px "sheet" with semi-transparent white bg and center-aligned type icon (Image/Word/File). Dark mono index chip top-left. Remove (X) button top-right fades in on hover. Lower half: filename + mono metadata ("1.8 MB · 2480 × 3508").
    - Final grid cell: dashed "Add file" placeholder button, 1:1 aspect.
- **Right rail:**
  - **Page size** 3-column chip grid (Letter/A4/A3/Legal/A5/Custom).
  - **Orientation** 2-column. Each button has a tiny border-only rectangle glyph (portrait vs landscape).
  - **Margins** 3-column (None/Narrow/Normal/Wide).
  - **Options** toggles: Fit image to page (on), OCR scanned images (off), Compress output (on).
  - Save as + action bar.

---

## Interactions & Behavior

- **Tool switching** — clicking a sidebar item changes the active view. Persist to `localStorage` under key `folio:tool`. View transition: 250ms fade-in (`fadeIn` keyframes, `opacity 0 + translateY(4px) → opacity 1`). Achieved by `key={active}` on `<main>`.
- **Extract Pages — selection:**
  - Click page → toggle membership in selection `Set`.
  - Shift-click → range-select from last clicked index to current index (adds, never removes).
  - Typing into the pattern input parses `1, 3, 5-8` into a page-index `Set`. Edits to selection propagate back to the text via a `setToRange` compressor that collapses consecutive indices into ranges.
  - Preset chips overwrite the pattern.
- **Combine — row interactions:**
  - Move up/down: array swap at the clicked index.
  - Remove: filter by id.
  - Selection: single active row by id (ring + highlight).
  - (Full drag & drop reorder was stubbed — see "Expand for production" below.)
- **Custom Combine:**
  - Click page → replace selection with just that page (unless it was already the single selection, in which case clear).
  - ⌘/Ctrl-click → additive toggle.
  - Hover → reveal quick actions (rotate, duplicate, remove).
  - Rotate → `(rot + 90) % 360`, CSS `transform: rotate()` with 250ms ease on the inner content layer (outer card retains aspect).
  - Duplicate → insert a copy with new id right after the source.
  - Drag & drop reorder → HTML5 DnD, `DropGap` placeholder rendered in the insertion slot (`dragOverIdx`). On drop, splice source out and re-insert at adjusted index.
  - Toolbar batch actions operate on the current selection Set.
- **Convert:**
  - Drop zone highlights on drag-over.
  - Card remove: filter by id.
  - Options chips are single-select per category; chips write to local state and restyle immediately.
- **Toggle** — 160ms linear animation of the knob (`left: 2px ↔ 14px`) and background color.
- **Buttons** — all hover states are inline handlers: secondary brightens to `--paper-2`, primary/accent darken or filter-brighten, ghost gets an ink-alpha tint.

## State Management

Per-view local React state:

**Extract:** `file` (object), `selected` (`Set<number>` of 0-based page indices), `rangeText` (string), `lastClicked` (number), `fileName` (string).

**Combine:** `files` (array of `{id, name, pages, size, tone, modified}`), `selected` (id), `dragOver` (bool), `fileName` (string).

**Custom:** `pages` (array of `{id, src, page, rot, tone}`), `selectedIds` (`Set<string>`), `dragOverIdx` (number|null), `dragIdxRef` (ref to dragged index), `fileName` (string).

**Convert:** `items` (array of `{id, name, type, size, dim}`), `pageSize`, `orientation`, `margin`, `fileName`, `dragOver`.

**App-level:** `active` (which tool — persisted to localStorage).

For production, replace the hard-coded sample data with real document/file models from the PDF backend and persist sessions.

## Design Tokens

All colors in oklch. Paste directly into your token file.

```
--ink:        oklch(0.18 0.012 60)    /* primary text, active dark surfaces */
--ink-2:      oklch(0.30 0.010 60)    /* secondary text, buttons */
--ink-3:      oklch(0.48 0.008 60)    /* tertiary / muted */
--ink-4:      oklch(0.62 0.006 60)    /* quaternary / meta */
--paper:      oklch(0.985 0.004 80)   /* cards, primary surface */
--paper-2:    oklch(0.965 0.005 80)   /* canvas background */
--paper-3:    oklch(0.935 0.005 80)   /* subtle fill */
--rule:       oklch(0.90 0.005 80)    /* 1px borders */
--rule-2:     oklch(0.82 0.006 80)    /* stronger borders, dashed drop zones */
--accent:     oklch(0.58 0.17 30)     /* terracotta primary accent */
--accent-ink: oklch(0.98 0.02 30)     /* text on accent */
--accent-2:   oklch(0.55 0.12 150)    /* moss — reserved for positive/confirm */
--sidebar:    oklch(0.20 0.010 60)    /* sidebar surface */
--sidebar-2:  oklch(0.26 0.010 60)    /* sidebar hover */
--sidebar-ink:  oklch(0.88 0.005 60)  /* sidebar text */
--sidebar-mute: oklch(0.62 0.008 60)  /* sidebar secondary text */
```

Tone colors (used on thumbnails, card accents, spine preview):
- warm: `oklch(0.88 0.06 60)`
- cool: `oklch(0.85 0.05 220)`
- moss: `oklch(0.84 0.06 150)`
- plum: `oklch(0.84 0.06 330)`

Shadows:
- `--shadow-sm`: `0 1px 0 oklch(0.20 0.01 60 / 0.04), 0 1px 2px oklch(0.20 0.01 60 / 0.04)`
- `--shadow-md`: `0 1px 0 oklch(0.20 0.01 60 / 0.04), 0 8px 24px -8px oklch(0.20 0.01 60 / 0.12)`

Radii: `--radius-sm: 6px`, `--radius: 10px`, `--radius-lg: 14px`.

Spacing: common values used — 4, 6, 8, 10, 12, 14, 18, 20, 24, 26, 28, 32, 40 (px). No formal scale; follow 4px grid.

## Typography

Three Google fonts loaded:

- **Inter** — UI body. Weights: 400, 450, 500, 600, 700. `font-feature-settings: "cv11", "ss01", "ss03"`. Base letter-spacing: -0.005em.
- **Instrument Serif** — display/accents, used in italic for section titles (e.g. "Select the pages to keep", "Your stack", "Queue"). Sizes: 22–24px.
- **JetBrains Mono** — filenames, stats, timestamps, page numbers, keyboard hints. Sizes: 9.5–12.5px.

Page type scale:
- Body: 14px / 1.45
- Button: 13px
- Caption / meta: 11–12.5px
- Section title (italic serif): 22–24px
- View title: 22px / 600 / letter-spacing -0.02em
- Label (uppercase): 11px / 500 / letter-spacing 0.04em / --ink-3

## Assets

- No bitmap assets. All icons are inline SVG stroke icons (1.5px stroke, 16px viewBox) — see `src/icons.jsx`. A developer should swap to the target codebase's icon library (Lucide, Heroicons, Phosphor, etc.) matching 1.5px stroke style.
- The "PDF page" thumbnails are CSS/SVG-drawn placeholders. In production, render real page rasters from the PDF engine (PDF.js, PDFium, etc.).
- The brand mark "ƒ" glyph is text only; a real brand system should replace with a proper logo.

## Expand for production

- Wire real file I/O (Electron `dialog`, web `File System Access`, native).
- Hook page grids to a PDF renderer (PDF.js recommended on web; PDFium on desktop).
- Implement real drag & drop reordering for Combine file rows (the Custom Combine page grid already demonstrates the pattern).
- Add keyboard shortcuts: ⌘A select all, Delete/Backspace remove, R rotate, arrow keys move selection, Esc clear.
- Internationalization.
- Actual progress/error states during export — currently the "Cancel / Extract" bar is static.
- Accessibility audit: all interactive elements currently use `<button>`, but focus-visible styling, ARIA roles on the page grids (`role="listbox"` + `aria-selected`), and live-region announcements for batch actions are not yet implemented.

## Files

The HTML prototype is split into modules for readability:

- `PDF Editor.html` — shell, tokens, font loading, script includes.
- `src/icons.jsx` — all SVG icons + `Icon` wrapper.
- `src/primitives.jsx` — `Button`, `IconButton`, `Kbd`, `Label`, `Input`, `PdfThumb`, `PdfBadge`.
- `src/sidebar.jsx` — `Sidebar`, `NavItem`, `TOOLS` array.
- `src/view-extract.jsx` — Extract Pages view + `ToolHeader`, `Stat` helpers.
- `src/view-combine.jsx` — Combine view + `FileRow`, `Toggle`, `toneColor`.
- `src/view-custom.jsx` — Custom Combine view + `PageCard`, `DropGap`, `QuickAction`.
- `src/view-convert.jsx` — Convert view + `ConvertCard`.
- `src/app.jsx` — top-level `App` component with localStorage-backed routing.

Open `PDF Editor.html` in a browser to explore the prototype live.
