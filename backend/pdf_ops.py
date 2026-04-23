"""
Pure PDF backend operations — no UI framework dependencies.

This module contains the PDF-manipulation logic extracted from app.py so that
it can be reused by any front-end (CustomTkinter, PySide6, CLI, tests, …).
Every function here takes plain Python arguments (paths, ints, lists, dicts,
PIL images) and either returns a value or raises an exception. There is NO
Tk/Qt/messagebox code anywhere in this file by design.

Behaviour is preserved verbatim from the original methods in `app.py`
(`do_extract`, `do_combine`, `do_custom_combine`, `do_convert`,
`parse_page_range`, `_render_page_pil`, and the `_*_to_pdf_reader` family).
Only UI/state plumbing has been stripped.
"""

import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

from pypdf import PdfReader, PdfWriter
import fitz  # pymupdf
from PIL import Image


# ── Subprocess window suppression (Windows-only) ─────────────────────────────
# When the app is a frozen GUI bundle (`console=False` in the PyInstaller
# spec), a child subprocess like PowerShell still spawns a visible console
# window unless CREATE_NO_WINDOW is passed. Without this, every Word→PDF
# conversion briefly pops up a terminal.
_SUBPROCESS_NO_WINDOW: dict = {}
if sys.platform == "win32":
    _SUBPROCESS_NO_WINDOW["creationflags"] = subprocess.CREATE_NO_WINDOW


# ── Supported conversion formats (exported — callers / UI use these) ────────
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.tif', '.gif', '.webp', '.ico'}
WORD_EXTS  = {'.doc', '.docx'}
FITZ_EXTS  = {'.xps', '.epub', '.cbz', '.fb2', '.svg'}
ALL_CONVERT_EXTS = IMAGE_EXTS | WORD_EXTS | FITZ_EXTS

# ── Render geometry for thumbnails (matches values used in app.py) ──────────
# A "base" canvas the rendered page is composited onto. 420×594 ≈ A4 ratio.
_BASE_W = 420
_BASE_H = int(_BASE_W * 1.414)


# ════════════════════════════════════════════════════════════════════════════
# Page-range parsing
# ════════════════════════════════════════════════════════════════════════════

def parse_page_range(page_str: str, max_pages: int) -> list[int]:
    """
    Parse a human-entered page spec (e.g. "1, 3-5, 8") into a sorted list of
    1-based page numbers.

    NOTE: The ORIGINAL method in app.py returned 0-based indices despite the
    function's name suggesting otherwise. The task spec here requires 1-based
    output, so this implementation returns 1-based page numbers. Callers that
    want to index into `reader.pages` must subtract 1.

    Raises `ValueError` on any malformed input, out-of-range page, or empty
    string.
    """
    pages: set[int] = set()
    page_str = page_str.strip()
    if not page_str:
        raise ValueError("Page range cannot be empty.")

    # Tokens are separated by commas; each token is either "N" or "A-B".
    for token in page_str.split(","):
        token = token.strip()
        if not token:
            raise ValueError(f"Empty segment in page range '{page_str}'.")

        if "-" in token:
            parts = token.split("-")
            if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
                raise ValueError(f"Invalid range: '{token}'")
            s_str, e_str = parts[0].strip(), parts[1].strip()
            if not s_str.isdigit() or not e_str.isdigit():
                raise ValueError(f"Non-numeric values in range: '{token}'")
            start, end = int(s_str), int(e_str)
            if start > end:
                raise ValueError(
                    f"Range start ({start}) must not be greater than end ({end}).")
            if start < 1 or end > max_pages:
                raise ValueError(
                    f"Pages must be between 1 and {max_pages}. Got {start}–{end}.")
            for p in range(start, end + 1):
                pages.add(p)  # store 1-based
        else:
            if not token.isdigit():
                raise ValueError(f"'{token}' is not a valid page number.")
            p = int(token)
            if p < 1 or p > max_pages:
                raise ValueError(f"Page {p} is out of range (1–{max_pages}).")
            pages.add(p)  # store 1-based

    return sorted(pages)


# ════════════════════════════════════════════════════════════════════════════
# Core PDF operations
# ════════════════════════════════════════════════════════════════════════════

def extract_pages(source_path: str,
                  page_numbers: list[int],
                  output_path: str) -> None:
    """
    Write a new PDF at `output_path` containing only the pages listed in
    `page_numbers` (1-based) from `source_path`, preserving their order.

    Raises the underlying I/O / PDF exceptions on failure — callers are
    responsible for translating them into UI messages.
    """
    reader = PdfReader(source_path)
    writer = PdfWriter()

    # page_numbers is 1-based; pypdf's .pages is 0-based.
    for p in page_numbers:
        writer.add_page(reader.pages[p - 1])

    with open(output_path, "wb") as f:
        writer.write(f)


def combine_pdfs(pdf_paths: list[str], output_path: str) -> None:
    """
    Concatenate every page of every PDF in `pdf_paths` (in list order) into a
    single PDF at `output_path`.
    """
    writer = PdfWriter()
    for pdf_path in pdf_paths:
        reader = PdfReader(pdf_path)
        for page in reader.pages:
            writer.add_page(page)

    with open(output_path, "wb") as f:
        writer.write(f)


def custom_combine(pages: list[dict], output_path: str) -> None:
    """
    Build a PDF from an arbitrary ordered list of page descriptors.

    Each dict in `pages` must have:
        - "src": str           — path to a source PDF
        - "page": int          — 0-based index into that PDF
        - "rot":  int          — rotation in degrees (0, 90, 180, or 270)

    PdfReader instances are cached per source path so we only open each file
    once, matching the original `do_custom_combine` behaviour.
    """
    writer = PdfWriter()
    open_readers: dict[str, PdfReader] = {}

    for page_data in pages:
        src = page_data["src"]
        if src not in open_readers:
            open_readers[src] = PdfReader(src)

        writer.add_page(open_readers[src].pages[page_data["page"]])
        rot = page_data.get("rot", 0)
        if rot:
            writer.pages[-1].rotate(rot)

    with open(output_path, "wb") as f:
        writer.write(f)


ProgressCb = Callable[[int, int, str], None]


def convert_to_pdf(
    file_paths: list[str],
    output_path: str,
    on_progress: Optional[ProgressCb] = None,
) -> None:
    """
    Convert a mixed bag of images / Word / XPS / EPUB / etc. files into a
    single combined PDF at `output_path`. Each input file is passed through
    the appropriate `_*_to_pdf_reader` helper based on its extension, then
    all resulting pages are concatenated in list order.

    If `on_progress` is given, it is called as `on_progress(i, total, name)`
    BEFORE each file begins converting (`i` is 0-based, `name` is the file's
    basename), and once more with `(total, total, "")` when the write
    completes. Callers running on a worker thread should marshal the UI
    update through a Qt signal (or equivalent) rather than touching widgets
    directly.
    """
    writer = PdfWriter()
    total = len(file_paths)
    for i, file_path in enumerate(file_paths):
        if on_progress is not None:
            on_progress(i, total, os.path.basename(file_path))
        reader = _file_to_pdf_reader(file_path)
        for page in reader.pages:
            writer.add_page(page)

    with open(output_path, "wb") as f:
        writer.write(f)

    if on_progress is not None:
        on_progress(total, total, "")


# ════════════════════════════════════════════════════════════════════════════
# Rendering helper (for thumbnails / previews)
# ════════════════════════════════════════════════════════════════════════════

def render_page_pil(pdf_path: str,
                    page_idx: int,
                    rotation: int = 0,
                    target_w: int = 420) -> Image.Image:
    """
    Rasterise one page of a PDF to a PIL Image.

    - `page_idx` is 0-based.
    - `rotation` is a pre-rotation applied while rasterising (0/90/180/270).
    - `target_w` is the width of the output canvas in pixels. The rendered
      page is scaled to fit within `target_w × target_w*1.414` (A4 ratio)
      and then centred on a light-blue background so every thumbnail has
      identical dimensions — this matches the original UI behaviour.

    Opens & closes its own fitz document each call (the original method
    supported an externally-managed `doc=` argument; we keep the behaviour
    simple for the pure backend).
    """
    base_w = target_w
    base_h = int(target_w * 1.414)

    doc = fitz.open(pdf_path)
    try:
        page = doc[page_idx]
        rect = page.rect
        # Fit the page inside (base_w × base_h) preserving aspect ratio.
        zoom = min(base_w / rect.width, base_h / rect.height)
        mat = fitz.Matrix(zoom, zoom).prerotate(rotation)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        # Centre on a uniform canvas so all thumbnails share a size.
        base = Image.new("RGB", (base_w, base_h), (245, 248, 255))
        base.paste(img, ((base_w - img.width) // 2,
                        (base_h - img.height) // 2))
        return base
    finally:
        doc.close()


# ════════════════════════════════════════════════════════════════════════════
# Private per-format "to PdfReader" helpers
# ════════════════════════════════════════════════════════════════════════════

def _file_to_pdf_reader(file_path: str) -> PdfReader:
    """Dispatch to the right converter based on file extension."""
    ext = Path(file_path).suffix.lower()

    if ext in IMAGE_EXTS:
        return _image_to_pdf_reader(file_path)
    elif ext in WORD_EXTS:
        return _word_to_pdf_reader(file_path)
    elif ext in FITZ_EXTS:
        return _fitz_to_pdf_reader(file_path)
    else:
        raise ValueError(f"Unsupported file format: {ext}")


def _image_to_pdf_reader(file_path: str) -> PdfReader:
    """Render an image onto an A4 page (auto-oriented) and return a PdfReader."""
    a4_w, a4_h = 595.28, 841.89
    margin = 36  # 0.5-inch margins

    img = Image.open(file_path)
    img_w, img_h = img.size
    img.close()

    # Landscape image → landscape page; portrait → portrait.
    if img_w > img_h:
        pw, ph = a4_h, a4_w
    else:
        pw, ph = a4_w, a4_h

    doc = fitz.open()
    page = doc.new_page(width=pw, height=ph)

    # Scale image to fit within margins; never upscale a small image.
    avail_w, avail_h = pw - 2 * margin, ph - 2 * margin
    scale = min(avail_w / img_w, avail_h / img_h, 1.0)
    fw, fh = img_w * scale, img_h * scale

    # Centre on page.
    x0 = (pw - fw) / 2
    y0 = (ph - fh) / 2
    page.insert_image(fitz.Rect(x0, y0, x0 + fw, y0 + fh), filename=file_path)

    pdf_data = doc.tobytes()
    doc.close()
    return PdfReader(io.BytesIO(pdf_data))


def _word_to_pdf_reader(file_path: str) -> PdfReader:
    """
    Convert a .doc/.docx to PDF via Microsoft Word using PowerShell COM
    automation. Windows-only (preserved verbatim from app.py).
    """
    word_abs = str(Path(file_path).resolve()).replace("/", "\\")

    # Temp file the COM call writes the PDF to.
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".pdf")
    os.close(tmp_fd)
    pdf_abs = str(Path(tmp_path).resolve()).replace("/", "\\")

    try:
        # Drive Word via PowerShell COM automation. SaveAs fileFormat 17 = PDF.
        ps_script = (
            '$ErrorActionPreference = "Stop"; '
            '$word = New-Object -ComObject Word.Application; '
            '$word.Visible = $false; '
            f'$doc = $word.Documents.Open("{word_abs}"); '
            f'$doc.SaveAs([ref]"{pdf_abs}", [ref]17); '
            '$doc.Close([ref]$false); '
            '$word.Quit()'
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, timeout=120,
            **_SUBPROCESS_NO_WINDOW,
        )

        if result.returncode != 0 or not Path(tmp_path).exists():
            err = result.stderr.strip() or "Unknown error"
            raise RuntimeError(
                f"Word conversion failed.\n\n"
                f"Make sure Microsoft Word is installed.\n\n"
                f"Details: {err}")

        # Read the converted PDF into memory so we can delete the temp file.
        with open(tmp_path, "rb") as f:
            pdf_data = io.BytesIO(f.read())
        return PdfReader(pdf_data)

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _fitz_to_pdf_reader(file_path: str) -> PdfReader:
    """Convert an XPS/EPUB/CBZ/FB2/SVG to PDF via PyMuPDF."""
    doc = fitz.open(file_path)
    pdf_bytes = doc.convert_to_pdf()
    doc.close()
    return PdfReader(io.BytesIO(pdf_bytes))
