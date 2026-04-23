"""
Minimal end-to-end smoke test for `backend.pdf_ops`.

Creates a throwaway 3-page PDF in a temp directory, exercises the public API
(`parse_page_range`, `extract_pages`, `combine_pdfs`, `render_page_pil`), and
asserts that each call behaves correctly.

Run directly:  python backend/_smoke_test.py
"""

import os
import sys
import tempfile
from pathlib import Path

# Allow running as `python backend/_smoke_test.py` from the repo root.
# Adds the parent directory so `backend.pdf_ops` resolves.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PdfReader
from PIL import Image

from backend import pdf_ops


def _make_3page_pdf(path: str) -> None:
    """Build a throwaway 3-page PDF using PyMuPDF (fitz)."""
    import fitz
    doc = fitz.open()
    for i in range(3):
        # Each page labelled so we can eyeball renders if we ever want to.
        page = doc.new_page(width=595, height=842)  # A4
        page.insert_text((72, 120), f"Page {i + 1}", fontsize=48)
    doc.save(path)
    doc.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src_pdf = tmp / "src.pdf"
        _make_3page_pdf(str(src_pdf))

        # ── 1. parse_page_range ─────────────────────────────────────────────
        result = pdf_ops.parse_page_range("1, 3", 3)
        assert result == [1, 3], f"parse_page_range: expected [1, 3], got {result}"

        # ── 2. extract_pages: pages 1 & 3 → 2-page output ───────────────────
        extracted = tmp / "extracted.pdf"
        pdf_ops.extract_pages(str(src_pdf), [1, 3], str(extracted))
        assert extracted.exists(), "extract_pages: output file was not created"
        ext_reader = PdfReader(str(extracted))
        assert len(ext_reader.pages) == 2, (
            f"extract_pages: expected 2 pages, got {len(ext_reader.pages)}")

        # ── 3. combine_pdfs: two copies of the 3-pager → 6-page output ──────
        combined = tmp / "combined.pdf"
        pdf_ops.combine_pdfs([str(src_pdf), str(src_pdf)], str(combined))
        assert combined.exists(), "combine_pdfs: output file was not created"
        comb_reader = PdfReader(str(combined))
        assert len(comb_reader.pages) == 6, (
            f"combine_pdfs: expected 6 pages, got {len(comb_reader.pages)}")

        # ── 4. render_page_pil: should return a non-empty PIL Image ─────────
        img = pdf_ops.render_page_pil(str(src_pdf), page_idx=0)
        assert isinstance(img, Image.Image), (
            f"render_page_pil: expected PIL.Image, got {type(img).__name__}")
        assert img.size[0] > 0 and img.size[1] > 0, (
            f"render_page_pil: returned image has zero-sized dim {img.size}")
        # Sanity-check: not a blank all-background canvas. The background fill
        # colour is (245, 248, 255); if any pixel differs, content was drawn.
        extrema = img.convert("L").getextrema()  # (min, max) luminance
        assert extrema[0] != extrema[1], (
            "render_page_pil: image appears entirely uniform — probably blank")

    print("ALL SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
