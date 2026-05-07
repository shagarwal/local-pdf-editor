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

1. **Text tool** — click on canvas → cursor appears → type → text shows in
   chosen font/size/colour. Click outside → box deselects but persists. Click
   again → handles reappear. Drag corner → box resizes, text re-wraps. Change
   font in right rail with text selected → font updates immediately.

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

16. **Curated font set** — confirm the Text tool's Font dropdown only
    exposes the three families currently wired into `_FONT_FILE_MAP` in
    `ui/views/edit.py` (Inter, Instrument Serif, JetBrains Mono). Picking
    each family and saving the PDF → reopen in Adobe Acrobat → verify the
    font is embedded and renders correctly. (The original design called for
    six families including Helvetica/Times/Courier clones; those are
    deferred until the corresponding TTFs are bundled under
    `resources/fonts/edit/`.)
