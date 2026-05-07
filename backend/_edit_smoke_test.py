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

        # ── 5. Image — inserted image renders into the saved PDF ───────────
        src5 = tmp / "src5.pdf"
        out5 = tmp / "out5.pdf"
        _make_blank_pdf(str(src5), n_pages=1)
        # Synthetic 100×100 red PNG → bytes (so the test never depends on
        # an external image file existing on disk).
        red = Image.new("RGB", (100, 100), (200, 0, 0))
        buf = io.BytesIO()
        red.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        edits = {0: [{
            "kind": "image",
            "rect": [120, 120, 200, 200],
            "image_bytes": png_bytes,
            "rotation_deg": 30.0,
        }]}
        pdf_edit.apply_edits(str(src5), edits, str(out5))
        doc = fitz.open(str(out5))
        pix = doc[0].get_pixmap(dpi=144)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
        # Image rect (scene-px) (120,120)-(320,320) → PDF-pts (60,60)-(160,160)
        # → image-px at 144 DPI (120,120)-(320,320). Crop generously.
        crop = img.crop((100, 100, 340, 340))
        red_pixels = sum(
            1 for px in crop.getdata()
            if px[0] > 150 and px[1] < 50 and px[2] < 50
        )
        assert red_pixels > 50, f"image edit: only {red_pixels} red pixels found"

        # ── 5b. Image — arbitrary-angle rotation actually rotates ─────────
        # Use a tall red rectangle (50 wide × 200 tall) and rotate 90°.
        # Without real rotation the rendered red region stays taller than
        # wide; with rotation it becomes wider than tall.
        src5b = tmp / "src5b.pdf"
        out5b = tmp / "out5b.pdf"
        _make_blank_pdf(str(src5b), n_pages=1)
        tall = Image.new("RGB", (50, 200), (200, 0, 0))
        buf = io.BytesIO(); tall.save(buf, format="PNG")
        edits = {0: [{
            "kind": "image",
            "rect": [200, 100, 50, 200],
            "image_bytes": buf.getvalue(),
            "rotation_deg": 90.0,
        }]}
        pdf_edit.apply_edits(str(src5b), edits, str(out5b))
        doc = fitz.open(str(out5b))
        pix = doc[0].get_pixmap(dpi=144)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
        # Find red pixel bbox in the full rendered page.
        red_xs = []; red_ys = []
        for y in range(0, img.height, 2):
            for x in range(0, img.width, 2):
                px = img.getpixel((x, y))
                if px[0] > 150 and px[1] < 50 and px[2] < 50:
                    red_xs.append(x); red_ys.append(y)
        assert red_xs, "image rotate: no red pixels found at all"
        red_w = max(red_xs) - min(red_xs)
        red_h = max(red_ys) - min(red_ys)
        assert red_w > red_h, (
            f"image rotate: expected rotated red region wider than tall, "
            f"got w={red_w} h={red_h}")

        # ── 6. Multi-page — page 1 unchanged, page 0 + page 2 each edited ──
        src6 = tmp / "src6.pdf"
        out6 = tmp / "out6.pdf"
        _make_blank_pdf(str(src6), n_pages=3)
        edits = {
            0: [{
                "kind": "text", "rect": [50, 50, 300, 80], "text": "P0",
                "font_path": "resources/fonts/Inter-Variable.ttf",
                "font_name": "Inter", "font_size_pt": 24, "color": [0, 0, 0],
            }],
            2: [{
                "kind": "text", "rect": [50, 50, 300, 80], "text": "P2",
                "font_path": "resources/fonts/Inter-Variable.ttf",
                "font_name": "Inter", "font_size_pt": 24, "color": [0, 0, 0],
            }],
        }
        pdf_edit.apply_edits(str(src6), edits, str(out6))
        reader = PdfReader(str(out6))
        assert "P0" in (reader.pages[0].extract_text() or ""), "multi-page: P0 missing on page 0"
        assert "P2" in (reader.pages[2].extract_text() or ""), "multi-page: P2 missing on page 2"
        # Middle page should NOT have either marker — confirms we didn't
        # apply edits to pages outside the dict.
        mid = reader.pages[1].extract_text() or ""
        assert "P0" not in mid, "multi-page: P0 leaked onto page 1"
        assert "P2" not in mid, "multi-page: P2 leaked onto page 1"

        # ── 7. Unknown kind raises clearly ─────────────────────────────────
        src7 = tmp / "src7.pdf"
        out7 = tmp / "out7.pdf"
        _make_blank_pdf(str(src7), n_pages=1)
        try:
            pdf_edit.apply_edits(str(src7), {0: [{"kind": "wat"}]}, str(out7))
            assert False, "expected NotImplementedError"
        except NotImplementedError:
            pass

    print("ALL EDIT SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
