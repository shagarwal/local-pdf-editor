# Edit PDF — Manual UX Checklist

Run through this checklist before each release that touches the Edit tool.
Automation in `backend/_edit_smoke_test.py` covers the flatten-to-PDF path and
the per-kind dispatch table, but it can't usefully cover the things below —
direct manipulation, mouse-driven gestures, undo/redo across pages, clipboard
behaviour, font appearance, and "does it actually look right when you reopen
the saved file in Adobe Acrobat or Edge."

Run the app from source (`python main.py`) **and** against the frozen build
(`dist/PDF Editor.exe` after `pyinstaller "PDF Editor.spec"`). The frozen run
catches things that only break under PyInstaller: font loading, PyMuPDF
resource paths, bundled-asset resolution, etc.

---

1. **Text tool** — click on canvas → caret appears → type → text shows in
   chosen font/size/colour. After placing a box the palette reverts to
   Select (one-shot tool): clicking empty canvas now deselects instead of
   creating another box; creating a second box requires clicking Text again.
   Click outside → box deselects but persists. Click again → handles
   reappear. Drag corner → box resizes, text re-wraps. Change font in right
   rail with text selected → font updates immediately.

2. **Pen tool** — drag across canvas → line follows cursor smoothly, no
   visible lag at typical speed. Release → stroke becomes a single selectable
   item. Change colour mid-session → next stroke uses new colour, previous
   strokes unchanged.

3. **Shapes** — for each of the 7 shapes: select shape, click+drag on canvas,
   release, verify shape is selected with handles. Drag a corner handle in
   each direction → shape resizes correctly (not flipped or warped). Change
   stroke colour, fill colour, stroke width → shape updates live.

4. **Image** — click "Add Image" → file dialog → select PNG → image appears
   at default size in canvas centre. Drag corner → resizes. Drag rotation
   handle → rotates, snapping to 0/45/90/etc. on Shift-hold (if we add
   snapping). Save and reopen the PDF → image appears at correct position,
   size, rotation.

5. **Multi-page** — edit page 1, click thumbnail of page 3, edit page 3,
   click back to page 1 → page 1's edits are still there. Thumbnail badge
   updates to show edited pages.

6. **Undo / redo** — perform 5 different edits, hit Ctrl+Z 5 times → all
   reverse in order. Hit Ctrl+Y 3 times → first 3 reapply. Make a new edit
   → redo stack clears (Ctrl+Y is now a no-op).

7. **Cross-page undo** — edit on page 3, switch to page 1, hit Ctrl+Z → view
   jumps to page 3 and the edit reverses.

8. **Copy / paste** — select an item, Ctrl+C, Ctrl+V → duplicate appears
   offset down-and-right. Ctrl+V again → another duplicate, further offset.
   Switch pages, Ctrl+V → paste lands on the new page.

9. **Cut** — Ctrl+X removes the item; Ctrl+V restores it (possibly on
   another page).

10. **Save** — Save As → file dialog → save → toast appears → reopen the
    saved PDF in a different viewer (Edge, Acrobat) → all edits visible,
    text searchable in the viewer's find.

11. **Tool switching** — switch to another Folio tool, come back to Edit →
    the open document and edits are preserved.

12. **Zoom + pan** — zoom in via toolbar or Ctrl+scroll, place a text box,
    zoom out → box stays in the right place on the page.

13. **Encrypted PDF** — open a password-protected PDF → friendly toast, no
    stack trace.

14. **Zoom controls** — exercise the zoom-in / zoom-out / fit-to-page
    buttons in the toolbar above the canvas, and Ctrl+scroll inside the
    canvas. Verify the displayed zoom percentage updates, that placing or
    selecting items still hits the right scene coordinates at every zoom
    level, and that the page stays centred (no drift) when zooming back to
    100%.

15. **Hover indicator** — with no tool active and an item already on the
    canvas, hover the cursor over an editable item → a subtle hover ring or
    cursor change appears so the user knows the item is clickable. Move the
    cursor off → indicator disappears. The indicator should not flicker on
    items that are already selected.

16. **Text edit mode** — double-click an existing text box → caret appears
    at the end of the text. Arrow keys move the caret (left/right by
    character, up/down between lines, Home/End to line edges); typing
    inserts at the caret; Backspace deletes before it, Delete after it.
    Escape once → exits edit mode, box stays selected; Escape again →
    deselects. Selecting a box and just typing also enters edit mode
    (caret at end). Ctrl+Z after an edit burst reverses the whole burst.

17. **Arrow-key nudge** — select an item (any kind) WITHOUT entering edit
    mode → arrow keys move it 1px per press, 10px with Shift held. Each
    nudge is undoable. With nothing selected, arrows scroll the canvas as
    before. While a text box is in edit mode, arrows move the caret, not
    the box.

18. **Sticky text style** — set a text box to e.g. Instrument Serif 24pt
    red → click Text and place a new box → the new box uses the same
    family/size/colour instead of resetting to Inter 14 black. Persists
    until changed again; not affected by undo.

19. **Signature (draw)** — Signature tool → "Draw signature…" → sign on
    the pad with the mouse (multiple strokes, including dots) → Clear
    resets the pad → Insert places the signature centred on the page as a
    selectable image with transparent background. Move / resize / rotate /
    delete / undo all work. Save → reopen in another viewer → signature
    renders crisply with no white box behind it.

20. **Signature (type)** — Signature tool → "Type signature…" → type a
    name, switch between the offered script fonts → preview updates live →
    Insert places it on the page. Empty name → Insert does nothing, dialog
    stays open. Cancel inserts nothing. On a machine without any of the
    candidate script fonts, the bundled serif italic fallback is offered.

21. **Save robustness** — save from the frozen .exe AND from a shell whose
    working directory is NOT the repo root → text edits embed their fonts
    correctly (no "font not found"). Force a failure (e.g. save to a
    read-only location) → error toast appears AND the Save button stays
    usable for a retry.

22. **Curated font set** — confirm the Text tool's Font dropdown only
    exposes the three families currently wired into `_FONT_FILE_MAP` in
    `ui/views/edit.py` (Inter, Instrument Serif, JetBrains Mono). Picking
    each family and saving the PDF → reopen in Adobe Acrobat → verify the
    font is embedded and renders correctly. (The original design called for
    six families including Helvetica/Times/Courier clones; those are
    deferred until the corresponding TTFs are bundled under
    `resources/fonts/edit/`.)
