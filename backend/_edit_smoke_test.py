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
    # Tests will be added in subsequent tasks.
    print("ALL EDIT SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
