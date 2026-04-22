# Local PDF Editor

A fast, free, and fully offline PDF toolkit for Windows. Split, merge, rearrange, and convert files to PDF — all without uploading a single page to the internet.

![Extract Pages](screenshots/extract-pages.png)

## Why This Exists

Every time you upload a PDF to a "free online PDF tool," that file passes through someone else's server. Maybe it's a tax return, a signed contract, medical records, or your company's internal docs. **Local PDF Editor runs entirely on your machine** — your files never leave your computer.

- No accounts, no uploads, no internet required
- No watermarks, no page limits, no "premium" upsells
- Single portable `.exe` — no installation needed

## Features

### Extract Pages
Pull specific pages out of a PDF. Supports individual pages and ranges (e.g. `1, 3, 5-8`).

![Extract Pages tab](screenshots/extract-pages.png)

### Combine PDFs
Merge multiple PDFs into one file. Add files, reorder them, and save.

![Combine PDFs tab](screenshots/combine-pdfs.png)

### Custom Combine
Build a PDF page-by-page with full visual control. Every page from every source PDF appears as a draggable thumbnail. Rotate, duplicate, delete, or reorder individual pages with drag-and-drop.

![Custom Combine tab](screenshots/custom-combine.png)

### Convert to PDF
Turn images and documents into PDFs. Add multiple files and they merge into a single output.

**Supported formats:**
| Category | Formats |
|----------|---------|
| Images | PNG, JPG, JPEG, BMP, TIFF, GIF, WebP, ICO |
| Word | DOC, DOCX (requires Microsoft Word) |
| Other | XPS, EPUB, CBZ, FB2, SVG |

![Convert to PDF tab](screenshots/convert-to-pdf.png)

## Download

Grab the latest `PDF Editor.exe` from the [Releases](https://github.com/shagarwal/local-pdf-editor/releases) page. No installation — just run it.

## Building from Source

**Requirements:** Python 3.10+

```bash
# Install dependencies
pip install -r requirements.txt

# Run directly
python app.py

# Build standalone .exe
pip install pyinstaller
pyinstaller "PDF Editor.spec"
# Output: dist/PDF Editor.exe
```

### Dependencies

| Package | Purpose |
|---------|---------|
| [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) | Modern UI widgets |
| [pypdf](https://github.com/py-pdf/pypdf) | PDF reading and writing |
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF) | PDF rendering, thumbnails, and format conversion |
| [Pillow](https://github.com/python-pillow/Pillow) | Image processing |

### Note on Word Document Conversion

Converting `.doc` and `.docx` files uses Microsoft Word's COM automation via PowerShell. This means **Microsoft Word must be installed** on the machine for Word conversion to work. All other conversions (images, XPS, EPUB, SVG, etc.) work without any external software.

## License

[MIT](LICENSE)
