"""
End-to-end smoke tests for `backend.pdf_edit`.

Run directly:  python backend/_edit_smoke_test.py
"""
import io
import sys
import tempfile
from pathlib import Path

# Allow running as `python backend/_edit_smoke_test.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz
from pypdf import PdfReader
from PIL import Image

from backend import pdf_edit


def _make_blank_pdf(path: str, n_pages: int = 1, w: float = 595, h: float = 842) -> None:
    """Build a throwaway blank PDF using PyMuPDF (fitz)."""
    doc = fitz.open()
    for _ in range(n_pages):
        doc.new_page(width=w, height=h)
    doc.save(path)
    doc.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "src.pdf"
        out = tmp / "out.pdf"
        _make_blank_pdf(str(src), n_pages=2)

        # ── 1. No edits — empty edit dict yields a valid 2-page PDF ────────
        pdf_edit.apply_edits(str(src), {}, str(out))
        assert out.exists(), "no-edits: output not created"
        assert len(PdfReader(str(out)).pages) == 2, "no-edits: page count drifted"

        # ── 2. Text — inserted text is extractable from the saved PDF ──────
        src2 = tmp / "src2.pdf"
        out2 = tmp / "out2.pdf"
        _make_blank_pdf(str(src2), n_pages=1)
        edits = {0: [{
            "kind": "text",
            "rect": [50, 50, 400, 80],     # scene-px (x, y, w, h)
            "text": "HELLO FOLIO",
            "font_path": "resources/fonts/Inter-Variable.ttf",
            "font_name": "Inter",
            "font_size_pt": 18,
            "color": [0.0, 0.0, 0.0],
        }]}
        pdf_edit.apply_edits(str(src2), edits, str(out2))
        text = PdfReader(str(out2)).pages[0].extract_text() or ""
        assert "HELLO FOLIO" in text, f"text edit: extracted text was {text!r}"

        # ── 3. Stroke — visible (non-uniform) pixels in the stroke bbox ────
        src3 = tmp / "src3.pdf"
        out3 = tmp / "out3.pdf"
        _make_blank_pdf(str(src3), n_pages=1)
        edits = {0: [{
            "kind": "stroke",
            "points": [[100, 100], [150, 120], [200, 140], [250, 130], [300, 160]],
            "color": [1.0, 0.0, 0.0],
            "width_pt": 2.0,
        }]}
        pdf_edit.apply_edits(str(src3), edits, str(out3))
        doc = fitz.open(str(out3))
        pix = doc[0].get_pixmap(dpi=144)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
        # Stroke spans scene-px ~(100,100)-(300,160). After SCENE_TO_PDF (×0.5)
        # we land at PDF pts ~(50,50)-(150,80). Rendering at 144 DPI doubles
        # those coordinates back to image-pixels ~(100,100)-(300,160), so we
        # crop a generous box around that range.
        crop = img.crop((80, 80, 320, 180))
        extrema = crop.convert("L").getextrema()
        assert extrema[0] != extrema[1], "stroke: bbox is uniform — stroke not drawn"

        # ── 4. Shapes — every kind draws something visible ─────────────────
        shape_kinds = ["rectangle", "ellipse", "rounded_rect", "line",
                       "arrow", "triangle", "star"]
        for k in shape_kinds:
            srcs = tmp / f"src_{k}.pdf"
            outs = tmp / f"out_{k}.pdf"
            _make_blank_pdf(str(srcs), n_pages=1)
            edits = {0: [{
                "kind": "shape",
                "shape": k,
                "rect": [100, 100, 200, 150],
                "stroke_color": [0.0, 0.0, 1.0],
                "stroke_width_pt": 2.0,
                "fill_color": None,
            }]}
            pdf_edit.apply_edits(str(srcs), edits, str(outs))
            doc = fitz.open(str(outs))
            pix = doc[0].get_pixmap(dpi=144)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc.close()
            # Shape rect (scene-px) (100,100)-(300,250) → PDF-pts (50,50)-(150,125)
            # → image-px at 144 DPI (100,100)-(300,250). Crop generously.
            crop = img.crop((80, 80, 320, 270))
            extrema = crop.convert("L").getextrema()
            assert extrema[0] != extrema[1], f"shape {k}: bbox uniform"

    print("ALL EDIT SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
