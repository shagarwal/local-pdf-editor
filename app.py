import os
import io
import subprocess
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

import customtkinter as ctk
from pypdf import PdfReader, PdfWriter
import fitz  # pymupdf
from PIL import Image, ImageTk

# ── Light / airy global palette ───────────────────────────────────────────────
_APP_BG      = "#eaecf3"    # main window + all tabs
_STEP_BG     = "#f0f3fa"    # step / section frame background
_INSTR_BG    = "#dce3f0"    # instruction bar background
_INSTR_FG    = "#3a4870"    # instruction bar text
_BTN_PRI     = "#7c3aed"    # primary button  (keep purple accent)
_BTN_PRI_H   = "#6d28d9"    # primary hover
_BTN_SEC     = "#e2e6f2"    # secondary button
_BTN_SEC_H   = "#d0d6e6"    # secondary hover
_TEXT        = "#1e2740"    # primary text
_TEXT_DIM    = "#6b7a9a"    # muted / hint text
_STATUS_BG   = "#dde2ef"    # status bar

# ── Custom Combine accent palette ─────────────────────────────────────────────
_CC_BG       = "#eaecf3"    # scrollable area background
_CC_CARD     = "#d4e2f5"    # card background
_CC_CARD_BRD = "#b8cfe8"    # card border (normal)
_CC_CARD_DIM = "#bccade"    # card background while dragging (dimmed)
_CC_THUMB    = "#f5f8ff"    # thumbnail background
_CC_THUMB_BD = "#c8d8e8"    # thumbnail border
_CC_PLUS     = "#a8b8cc"    # "+" separators + empty-state text
_CC_BTN_FG   = "#546a80"    # icon-button foreground
_CC_NUM      = "#8892a4"    # page-number color

# Per-PDF chip colors (cycling)
_CHIP_PALETTE = [
    "#f48fb1",   # pink / salmon
    "#ffb74d",   # orange
    "#4db6ac",   # teal
    "#81c784",   # green
    "#64b5f6",   # blue
    "#ba68c8",   # purple
    "#ff8a65",   # deep orange
]

# ── Supported conversion formats ────────────────────────────────────────────
_IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.tif', '.gif', '.webp', '.ico'}
_WORD_EXTS  = {'.doc', '.docx'}
_FITZ_EXTS  = {'.xps', '.epub', '.cbz', '.fb2', '.svg'}
_ALL_CONVERT_EXTS = _IMAGE_EXTS | _WORD_EXTS | _FITZ_EXTS

# ── Card / thumbnail geometry ─────────────────────────────────────────────────
_THUMB_W  = 140
_THUMB_H  = int(_THUMB_W * 1.414)   # ≈198 — A4 ratio
_CARD_W   = _THUMB_W + 24           # 164
_CARD_H   = _THUMB_H + 96           # ≈294

# ── place()-based strip layout ────────────────────────────────────────────────
_SLOT_W   = _CARD_W + 44            # 208 — one card slot (card + gap/separator)
_STRIP_X  = 18                      # left padding
_STRIP_Y  = 20                      # top padding

# PDF render quality
_BASE_W   = 420
_BASE_H   = int(_BASE_W * 1.414)

# Drag animation
_LERP_K   = 0.35   # lerp strength per frame (0 = frozen, 1 = instant snap)
_ANIM_MS  = 16     # ms per frame (~60 fps)


class PDFEditorApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("PDF Editor")
        self.geometry("1050x800")
        self.minsize(720, 580)
        self.configure(fg_color=_APP_BG)

        # ── Extract tab state
        self.extract_source_path = tk.StringVar()
        self.extract_output_dir  = tk.StringVar()
        self.extract_output_name = tk.StringVar()
        self.extract_pages_var   = tk.StringVar()
        self.extract_page_count  = 0

        # ── Combine tab state
        self.pdf_paths: list[str] = []
        self.combine_output_dir  = tk.StringVar()
        self.combine_output_name = tk.StringVar()

        # ── Custom Combine state
        self.custom_pages: list[dict]      = []
        self.custom_card_widgets: list     = []
        self._pdf_color_map: dict[str,int] = {}
        self._next_color_idx: int          = 0

        self.custom_output_dir  = tk.StringVar()
        self.custom_output_name = tk.StringVar()

        # ── Convert to PDF tab state
        self.convert_paths: list[str] = []
        self.convert_output_dir  = tk.StringVar()
        self.convert_output_name = tk.StringVar()

        # ── Strip layout state (place-based)
        self._card_x_pos: list[float]     = []   # current x of each card widget
        self._plus_labels: list           = []   # "+" separator Label widgets
        self._add_btn_frame               = None # "Add PDF" button frame
        self._placeholder                 = None # dashed Canvas drop target
        self._reposition_id               = None # after() handle for lerp anim
        self._reposition_targets: list[float] = []

        # ── Drag state
        self.drag_source_idx      : int | None         = None
        self.drag_ghost           : tk.Toplevel | None = None
        self.drag_hover_insert_idx: int | None         = None

        self._build_ui()

        self.bind_all("<B1-Motion>",       self._on_drag)
        self.bind_all("<ButtonRelease-1>", self._end_drag)

    def _get_chip_color(self, pdf_path: str) -> str:
        if pdf_path not in self._pdf_color_map:
            self._pdf_color_map[pdf_path] = self._next_color_idx % len(_CHIP_PALETTE)
            self._next_color_idx += 1
        return _CHIP_PALETTE[self._pdf_color_map[pdf_path]]

    # ──────────────────────────────────────────────────────────────────────────
    # UI Construction
    # ──────────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)

        self.tabview = ctk.CTkTabview(self, corner_radius=8, fg_color=_APP_BG)
        self.tabview.grid(row=0, column=0, sticky="nsew", padx=16, pady=(16, 0))

        for name in ("Extract Pages", "Combine PDFs", "Custom Combine", "Convert to PDF"):
            self.tabview.add(name)
            self.tabview.tab(name).grid_columnconfigure(0, weight=1)
            self.tabview.tab(name).configure(fg_color=_APP_BG)

        self._build_extract_tab(self.tabview.tab("Extract Pages"))
        self._build_combine_tab(self.tabview.tab("Combine PDFs"))
        self._build_custom_tab( self.tabview.tab("Custom Combine"))
        self._build_convert_tab(self.tabview.tab("Convert to PDF"))

        # Status bar
        status_frame = tk.Frame(self, height=28, bg=_STATUS_BG)
        status_frame.grid(row=1, column=0, sticky="ew")
        status_frame.grid_columnconfigure(0, weight=1)
        self.status_label = tk.Label(
            status_frame, text="Ready.", anchor="w", bg=_STATUS_BG,
            fg=_TEXT_DIM, font=("Segoe UI", 15))
        self.status_label.grid(row=0, column=0, sticky="ew", padx=12, pady=4)

    # ── Shared layout helpers ─────────────────────────────────────────────────

    def _make_instruction_bar(self, parent, row: int, text: str) -> None:
        frame = tk.Frame(parent, bg=_INSTR_BG)
        frame.grid(row=row, column=0, sticky="ew", padx=8, pady=(8, 4))
        frame.grid_columnconfigure(0, weight=1)
        tk.Label(frame, text=text, anchor="w", bg=_INSTR_BG, fg=_INSTR_FG,
                 font=("Segoe UI", 15), wraplength=850, justify="left",
                 pady=8, padx=12).grid(row=0, column=0, sticky="ew")

    def _make_step_frame(self, parent, row: int,
                         step_label: str, description: str) -> tk.Frame:
        frame = tk.Frame(parent, bg=_STEP_BG, highlightbackground="#d4daea",
                         highlightthickness=1)
        frame.grid(row=row, column=0, sticky="ew", padx=8, pady=4)
        frame.grid_columnconfigure(0, weight=1)

        hdr = tk.Frame(frame, bg="#e6eaf4")
        hdr.grid(row=0, column=0, sticky="ew", padx=0, pady=0)
        hdr.grid_columnconfigure(1, weight=1)
        tk.Label(hdr, text=f"  {step_label.upper()}",
                 font=("Segoe UI", 15, "bold"),
                 bg="#e6eaf4", fg=_TEXT_DIM, pady=6
                 ).grid(row=0, column=0, sticky="w", padx=(10, 4))
        tk.Label(hdr, text=description,
                 font=("Segoe UI", 14, "bold"),
                 bg="#e6eaf4", fg=_TEXT
                 ).grid(row=0, column=1, sticky="w", padx=(0, 10))
        return frame

    def _pri_btn(self, parent, text, command, width=90, height=32) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command,
            bg=_BTN_PRI, fg="white", relief="flat", bd=0,
            activebackground=_BTN_PRI_H, activeforeground="white",
            font=("Segoe UI", 15), cursor="hand2",
            padx=10, pady=4, width=width // 8)

    def _sec_btn(self, parent, text, command, width=90) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command,
            bg=_BTN_SEC, fg=_TEXT, relief="flat", bd=0,
            activebackground=_BTN_SEC_H, activeforeground=_TEXT,
            font=("Segoe UI", 15), cursor="hand2",
            padx=10, pady=4, width=width // 8)

    def _entry(self, parent, textvariable, placeholder="", state="normal",
               width=None) -> tk.Entry:
        e = tk.Entry(parent, textvariable=textvariable, state=state,
                     bg="#f7f9fd", fg=_TEXT, relief="flat",
                     font=("Segoe UI", 15), insertbackground=_TEXT,
                     highlightbackground="#c8d0e0", highlightthickness=1)
        if width:
            e.configure(width=width)
        return e

    # ── Extract tab ───────────────────────────────────────────────────────────

    def _build_extract_tab(self, parent):
        parent.grid_rowconfigure(3, weight=0)

        self._make_instruction_bar(
            parent, row=0,
            text="Pull specific pages out of a PDF and save them as a new file. "
                 "Pick individual pages or ranges — e.g.  1, 3, 5–8."
        )

        # Step 1
        step1 = self._make_step_frame(parent, row=1, step_label="Step 1",
                                      description="Select the PDF to extract pages from")
        step1.grid_columnconfigure(0, weight=1)

        row1 = tk.Frame(step1, bg=_STEP_BG)
        row1.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 4))
        row1.grid_columnconfigure(0, weight=1)
        self._entry(row1, self.extract_source_path, state="readonly").grid(
            row=0, column=0, sticky="ew", padx=(0, 8), ipady=4)
        self._pri_btn(row1, "Browse…", self.browse_source).grid(row=0, column=1)

        self.extract_page_count_label = tk.Label(
            step1, text="", anchor="w", bg=_STEP_BG,
            fg=_TEXT_DIM, font=("Segoe UI", 16))
        self.extract_page_count_label.grid(row=2, column=0, sticky="w",
                                           padx=12, pady=(0, 8))

        # Step 2
        step2 = self._make_step_frame(parent, row=2, step_label="Step 2",
                                      description="Enter the page numbers you want to keep")
        step2.grid_columnconfigure(0, weight=1)

        row2 = tk.Frame(step2, bg=_STEP_BG)
        row2.grid(row=1, column=0, sticky="w", padx=12, pady=(8, 4))
        tk.Label(row2, text="Pages:", bg=_STEP_BG, fg=_TEXT,
                 font=("Segoe UI", 15)).grid(row=0, column=0, padx=(0, 8))
        self._entry(row2, self.extract_pages_var, width=22).grid(
            row=0, column=1, ipady=4)
        tk.Label(step2, text="Separate with commas; use a hyphen for a range — e.g.  2, 5, 8-12",
                 anchor="w", bg=_STEP_BG, fg=_TEXT_DIM,
                 font=("Segoe UI", 16)).grid(row=2, column=0, sticky="w",
                                              padx=12, pady=(0, 8))

        # Step 3
        step3 = self._make_step_frame(parent, row=3, step_label="Step 3",
                                      description="Choose where to save the new PDF")
        step3.grid_columnconfigure(0, weight=1)

        folder_row = tk.Frame(step3, bg=_STEP_BG)
        folder_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 4))
        folder_row.grid_columnconfigure(1, weight=1)
        tk.Label(folder_row, text="Folder:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(folder_row, self.extract_output_dir, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=(0, 8), ipady=4)
        self._pri_btn(folder_row, "Browse…", self.browse_extract_output).grid(row=0, column=2)

        name_row = tk.Frame(step3, bg=_STEP_BG)
        name_row.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 4))
        name_row.grid_columnconfigure(1, weight=1)
        tk.Label(name_row, text="File name:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(name_row, self.extract_output_name).grid(
            row=0, column=1, sticky="ew", ipady=4)

        btn_row3 = tk.Frame(step3, bg=_STEP_BG)
        btn_row3.grid(row=3, column=0, pady=(10, 8))
        self._pri_btn(btn_row3, "Extract Pages", self.do_extract,
                      width=160).pack(padx=4, pady=4, ipadx=18, ipady=4)

        # Result row
        self.extract_result_frame = tk.Frame(step3, bg=_STEP_BG)
        self.extract_result_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.extract_result_frame.grid_remove()

        self.extract_result_label = tk.Label(
            self.extract_result_frame, text="", anchor="w",
            bg=_STEP_BG, fg="#2a7a2a", font=("Segoe UI", 15))
        self.extract_result_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))

        self.extract_open_file_btn = tk.Button(
            self.extract_result_frame, text="Open file",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.extract_open_file_btn.grid(row=1, column=0, sticky="w", padx=(0, 12))

        self.extract_open_folder_btn = tk.Button(
            self.extract_result_frame, text="Open folder",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.extract_open_folder_btn.grid(row=1, column=1, sticky="w")

    # ── Combine tab ───────────────────────────────────────────────────────────

    def _build_combine_tab(self, parent):
        parent.grid_rowconfigure(1, weight=1)

        self._make_instruction_bar(
            parent, row=0,
            text="Merge multiple PDFs into one file. "
                 "Add files, arrange them with Move Up / Move Down, then save."
        )

        # Step 1 — file list
        step1 = self._make_step_frame(parent, row=1, step_label="Step 1",
                                      description="Add your PDFs and arrange them in order")
        step1.grid_columnconfigure(0, weight=1)
        step1.grid_rowconfigure(1, weight=1)

        content = tk.Frame(step1, bg=_STEP_BG)
        content.grid(row=1, column=0, sticky="nsew", padx=12, pady=(8, 10))
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        # Listbox with scrollbar
        list_host = tk.Frame(content, bg="#f7f9fd",
                             highlightbackground="#c8d0e0", highlightthickness=1)
        list_host.grid(row=0, column=0, sticky="nsew")
        list_host.grid_rowconfigure(0, weight=1)
        list_host.grid_columnconfigure(0, weight=1)

        self.listbox = tk.Listbox(
            list_host, selectmode=tk.SINGLE,
            font=("Segoe UI", 15), relief="flat", bd=0,
            bg="#f7f9fd", fg=_TEXT,
            selectbackground=_BTN_PRI, selectforeground="white",
            activestyle="none", selectborderwidth=0, highlightthickness=0)
        scrollbar = tk.Scrollbar(list_host, command=self.listbox.yview,
                                 bg=_BTN_SEC, troughcolor=_STEP_BG, relief="flat")
        self.listbox.configure(yscrollcommand=scrollbar.set)
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=4)

        # Sidebar buttons
        btn_col = tk.Frame(content, bg=_STEP_BG)
        btn_col.grid(row=0, column=1, sticky="n", padx=(10, 0))

        self._pri_btn(btn_col, "Add PDF…",  self.add_pdfs,       width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Remove",    self.remove_selected, width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Move Up",   self.move_up,         width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Move Down", self.move_down,       width=110).pack(fill="x", pady=(0, 18))
        self._sec_btn(btn_col, "Clear All", self.clear_all,       width=110).pack(fill="x")

        # Step 2 — output
        step2 = self._make_step_frame(parent, row=2, step_label="Step 2",
                                      description="Choose where to save the combined PDF")
        step2.grid_columnconfigure(0, weight=1)

        folder_row = tk.Frame(step2, bg=_STEP_BG)
        folder_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 4))
        folder_row.grid_columnconfigure(1, weight=1)
        tk.Label(folder_row, text="Folder:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(folder_row, self.combine_output_dir, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=(0, 8), ipady=4)
        self._pri_btn(folder_row, "Browse…", self.browse_combine_output).grid(row=0, column=2)

        name_row = tk.Frame(step2, bg=_STEP_BG)
        name_row.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 4))
        name_row.grid_columnconfigure(1, weight=1)
        tk.Label(name_row, text="File name:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(name_row, self.combine_output_name).grid(
            row=0, column=1, sticky="ew", ipady=4)

        btn_row2 = tk.Frame(step2, bg=_STEP_BG)
        btn_row2.grid(row=3, column=0, pady=(10, 8))
        self._pri_btn(btn_row2, "Combine PDFs", self.do_combine,
                      width=160).pack(padx=4, pady=4, ipadx=18, ipady=4)

        # Result row
        self.combine_result_frame = tk.Frame(step2, bg=_STEP_BG)
        self.combine_result_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.combine_result_frame.grid_remove()

        self.combine_result_label = tk.Label(
            self.combine_result_frame, text="", anchor="w",
            bg=_STEP_BG, fg="#2a7a2a", font=("Segoe UI", 15))
        self.combine_result_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))

        self.combine_open_file_btn = tk.Button(
            self.combine_result_frame, text="Open file",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.combine_open_file_btn.grid(row=1, column=0, sticky="w", padx=(0, 12))

        self.combine_open_folder_btn = tk.Button(
            self.combine_result_frame, text="Open folder",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.combine_open_folder_btn.grid(row=1, column=1, sticky="w")

    # ── Custom Combine tab ────────────────────────────────────────────────────

    def _build_custom_tab(self, parent):
        parent.grid_rowconfigure(2, weight=1)
        parent.configure(fg_color=_CC_BG)

        # Instruction bar
        instr = tk.Frame(parent, bg=_INSTR_BG)
        instr.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        instr.grid_columnconfigure(0, weight=1)
        tk.Label(instr, bg=_INSTR_BG, fg=_INSTR_FG, font=("Segoe UI", 15),
                 anchor="w", justify="left", pady=8, padx=12, wraplength=900,
                 text="Build a completely custom PDF page-by-page.  "
                      "Add PDFs — every page becomes a thumbnail.  "
                      "Drag to reorder  ·  ↻ to rotate  ·  ⧉ to duplicate  ·  🗑 to delete."
                 ).grid(row=0, column=0, sticky="ew")

        # Control bar
        ctrl = tk.Frame(parent, bg=_CC_BG)
        ctrl.grid(row=1, column=0, sticky="ew", padx=8, pady=(4, 2))
        self._pri_btn(ctrl, "  Add PDFs…  ", self.add_pdfs_custom).pack(side="left", padx=(0, 8))
        self._sec_btn(ctrl, "  Clear All  ", self.clear_custom).pack(side="left")
        self.custom_count_label = tk.Label(ctrl, text="", bg=_CC_BG,
                                           fg=_CC_NUM, font=("Segoe UI", 15))
        self.custom_count_label.pack(side="left", padx=(14, 0))

        # ── Horizontal scroll area ─────────────────────────────────────────
        scroll_host = tk.Frame(parent, bg=_CC_BG, bd=0)
        scroll_host.grid(row=2, column=0, sticky="nsew")
        scroll_host.grid_rowconfigure(0, weight=1)
        scroll_host.grid_columnconfigure(0, weight=1)

        self.custom_canvas = tk.Canvas(
            scroll_host, bg=_CC_BG, highlightthickness=0, height=_CARD_H + 60)
        self.custom_canvas.grid(row=0, column=0, sticky="nsew")

        h_scroll = ttk.Scrollbar(scroll_host, orient="horizontal",
                                  command=self.custom_canvas.xview)
        h_scroll.grid(row=1, column=0, sticky="ew")
        self.custom_canvas.configure(xscrollcommand=h_scroll.set)

        style = ttk.Style()
        style.configure("Horizontal.TScrollbar", background=_CC_BG,
                        troughcolor=_CC_BG, bordercolor=_CC_BG, arrowcolor=_CC_PLUS)

        self.custom_inner = tk.Frame(self.custom_canvas, bg=_CC_BG)
        self.custom_canvas.create_window((0, 0), window=self.custom_inner, anchor="nw")

        self.custom_canvas.bind("<MouseWheel>",
            lambda e: self.custom_canvas.xview_scroll(
                -1 if e.delta > 0 else 1, "units"))

        # ── Output strip ───────────────────────────────────────────────────
        out = tk.Frame(parent, bg=_STEP_BG,
                       highlightbackground="#d4daea", highlightthickness=1)
        out.grid(row=3, column=0, sticky="ew", padx=8, pady=(6, 8))
        out.grid_columnconfigure(0, weight=1)

        # Header
        out_hdr = tk.Frame(out, bg="#e6eaf4")
        out_hdr.grid(row=0, column=0, sticky="ew")
        out_hdr.grid_columnconfigure(1, weight=1)
        tk.Label(out_hdr, text="  SAVE", font=("Segoe UI", 15, "bold"),
                 bg="#e6eaf4", fg=_TEXT_DIM, pady=6
                 ).grid(row=0, column=0, sticky="w", padx=(10, 4))
        tk.Label(out_hdr, text="Choose where to save your custom PDF",
                 font=("Segoe UI", 14, "bold"),
                 bg="#e6eaf4", fg=_TEXT
                 ).grid(row=0, column=1, sticky="w", padx=(0, 10))

        fr = tk.Frame(out, bg=_STEP_BG)
        fr.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 4))
        fr.grid_columnconfigure(1, weight=1)
        tk.Label(fr, text="Folder:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(fr, self.custom_output_dir, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=(0, 8), ipady=4)
        self._pri_btn(fr, "Browse…", self.browse_custom_output).grid(row=0, column=2)

        nr = tk.Frame(out, bg=_STEP_BG)
        nr.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 4))
        nr.grid_columnconfigure(1, weight=1)
        tk.Label(nr, text="File name:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(nr, self.custom_output_name).grid(
            row=0, column=1, sticky="ew", ipady=4)

        btn_row_c = tk.Frame(out, bg=_STEP_BG)
        btn_row_c.grid(row=3, column=0, pady=(10, 8))
        self._pri_btn(btn_row_c, "Save Custom PDF", self.do_custom_combine,
                      width=180).pack(padx=4, pady=4, ipadx=18, ipady=4)

        # Result row
        self.custom_result_frame = tk.Frame(out, bg=_STEP_BG)
        self.custom_result_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.custom_result_frame.grid_remove()

        self.custom_result_label = tk.Label(
            self.custom_result_frame, text="", anchor="w",
            bg=_STEP_BG, fg="#2a7a2a", font=("Segoe UI", 15))
        self.custom_result_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))

        self.custom_open_file_btn = tk.Button(
            self.custom_result_frame, text="Open file",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.custom_open_file_btn.grid(row=1, column=0, sticky="w", padx=(0, 12))

        self.custom_open_folder_btn = tk.Button(
            self.custom_result_frame, text="Open folder",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.custom_open_folder_btn.grid(row=1, column=1, sticky="w")

    # ── Convert to PDF tab ─────────────────────────────────────────────────

    def _build_convert_tab(self, parent):
        parent.grid_rowconfigure(1, weight=1)

        self._make_instruction_bar(
            parent, row=0,
            text="Convert images, Word documents, and other files to PDF.  "
                 "Add one or more files — all pages merge into a single output PDF.  "
                 "Supported: PNG, JPG, BMP, TIFF, GIF, WebP, DOC, DOCX, XPS, EPUB, SVG."
        )

        # Step 1 — file list
        step1 = self._make_step_frame(parent, row=1, step_label="Step 1",
                                      description="Add files to convert")
        step1.grid_columnconfigure(0, weight=1)
        step1.grid_rowconfigure(1, weight=1)

        content = tk.Frame(step1, bg=_STEP_BG)
        content.grid(row=1, column=0, sticky="nsew", padx=12, pady=(8, 10))
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        # Listbox with scrollbar
        list_host = tk.Frame(content, bg="#f7f9fd",
                             highlightbackground="#c8d0e0", highlightthickness=1)
        list_host.grid(row=0, column=0, sticky="nsew")
        list_host.grid_rowconfigure(0, weight=1)
        list_host.grid_columnconfigure(0, weight=1)

        self.convert_listbox = tk.Listbox(
            list_host, selectmode=tk.SINGLE,
            font=("Segoe UI", 15), relief="flat", bd=0,
            bg="#f7f9fd", fg=_TEXT,
            selectbackground=_BTN_PRI, selectforeground="white",
            activestyle="none", selectborderwidth=0, highlightthickness=0)
        scrollbar = tk.Scrollbar(list_host, command=self.convert_listbox.yview,
                                 bg=_BTN_SEC, troughcolor=_STEP_BG, relief="flat")
        self.convert_listbox.configure(yscrollcommand=scrollbar.set)
        self.convert_listbox.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=4)

        # Sidebar buttons
        btn_col = tk.Frame(content, bg=_STEP_BG)
        btn_col.grid(row=0, column=1, sticky="n", padx=(10, 0))

        self._pri_btn(btn_col, "Add Files…",  self.add_convert_files,    width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Remove",      self.remove_convert_selected, width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Move Up",     self.move_convert_up,      width=110).pack(fill="x", pady=(0, 6))
        self._sec_btn(btn_col, "Move Down",   self.move_convert_down,    width=110).pack(fill="x", pady=(0, 18))
        self._sec_btn(btn_col, "Clear All",   self.clear_convert_all,    width=110).pack(fill="x")

        # Step 2 — output
        step2 = self._make_step_frame(parent, row=2, step_label="Step 2",
                                      description="Choose where to save the PDF")
        step2.grid_columnconfigure(0, weight=1)

        folder_row = tk.Frame(step2, bg=_STEP_BG)
        folder_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 4))
        folder_row.grid_columnconfigure(1, weight=1)
        tk.Label(folder_row, text="Folder:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(folder_row, self.convert_output_dir, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=(0, 8), ipady=4)
        self._pri_btn(folder_row, "Browse…", self.browse_convert_output).grid(row=0, column=2)

        name_row = tk.Frame(step2, bg=_STEP_BG)
        name_row.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 4))
        name_row.grid_columnconfigure(1, weight=1)
        tk.Label(name_row, text="File name:", width=8, anchor="w",
                 bg=_STEP_BG, fg=_TEXT, font=("Segoe UI", 15)).grid(row=0, column=0)
        self._entry(name_row, self.convert_output_name).grid(
            row=0, column=1, sticky="ew", ipady=4)

        btn_row2 = tk.Frame(step2, bg=_STEP_BG)
        btn_row2.grid(row=3, column=0, pady=(10, 8))
        self._pri_btn(btn_row2, "Convert to PDF", self.do_convert,
                      width=160).pack(padx=4, pady=4, ipadx=18, ipady=4)

        # Result row
        self.convert_result_frame = tk.Frame(step2, bg=_STEP_BG)
        self.convert_result_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.convert_result_frame.grid_remove()

        self.convert_result_label = tk.Label(
            self.convert_result_frame, text="", anchor="w",
            bg=_STEP_BG, fg="#2a7a2a", font=("Segoe UI", 15))
        self.convert_result_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))

        self.convert_open_file_btn = tk.Button(
            self.convert_result_frame, text="Open file",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.convert_open_file_btn.grid(row=1, column=0, sticky="w", padx=(0, 12))

        self.convert_open_folder_btn = tk.Button(
            self.convert_result_frame, text="Open folder",
            bg=_STEP_BG, fg=_BTN_PRI, relief="flat", bd=0,
            activebackground=_BTN_SEC, activeforeground=_BTN_PRI,
            font=("Segoe UI", 12, "underline"), cursor="hand2")
        self.convert_open_folder_btn.grid(row=1, column=1, sticky="w")

    # ──────────────────────────────────────────────────────────────────────────
    # Custom Combine — card widget
    # ──────────────────────────────────────────────────────────────────────────

    def _make_page_card(self, page: dict) -> tk.Frame:
        """Create a card widget parented to custom_inner. Not yet placed."""
        chip_color = self._get_chip_color(page["pdf_path"])

        card = tk.Frame(self.custom_inner, bg=_CC_CARD,
                        highlightbackground=_CC_CARD_BRD,
                        highlightthickness=2,
                        width=_CARD_W, height=_CARD_H)
        card.pack_propagate(False)

        def get_idx():
            try:
                return self.custom_card_widgets.index(card)
            except ValueError:
                return -1

        # ── Button row ──────────────────────────────────────────────────
        btn_row = tk.Frame(card, bg=_CC_CARD)
        btn_row.pack(fill="x", padx=2, pady=(6, 2))

        _bkw = dict(bg=_CC_CARD, fg=_CC_BTN_FG, relief="flat", bd=0,
                    activebackground="#c8d8ec", activeforeground="#2a3a50",
                    cursor="hand2", font=("Segoe UI", 16), width=3)

        tk.Button(btn_row, text="⊕",
                  command=lambda: self.zoom_custom_page(get_idx()), **_bkw
                  ).pack(side="left", expand=True)
        tk.Button(btn_row, text="↻",
                  command=lambda: self.rotate_custom_page(get_idx()), **_bkw
                  ).pack(side="left", expand=True)
        tk.Button(btn_row, text="⧉",
                  command=lambda: self.duplicate_custom_page(get_idx()), **_bkw
                  ).pack(side="left", expand=True)
        tk.Button(btn_row, text="🗑",
                  command=lambda: self.delete_custom_page(get_idx()), **_bkw
                  ).pack(side="left", expand=True)

        # ── Thumbnail ───────────────────────────────────────────────────
        thumb_frame = tk.Frame(card, bg=_CC_THUMB,
                               highlightbackground=_CC_THUMB_BD, highlightthickness=1)
        thumb_frame.pack(padx=8, pady=(2, 4))

        img_lbl = tk.Label(thumb_frame, image=page["thumb"],
                           bg=_CC_THUMB, bd=0, cursor="fleur")
        img_lbl.pack()
        img_lbl.bind("<ButtonPress-1>", lambda e: self._start_drag(e, get_idx()))
        img_lbl._img_ref = page["thumb"]
        card._img_label  = img_lbl

        # ── Chip label ──────────────────────────────────────────────────
        stem = Path(page["pdf_path"]).stem
        display_name = stem if len(stem) <= 16 else stem[:14] + "…"

        chip_outer = tk.Frame(card, bg=chip_color)
        chip_outer.pack(padx=10, pady=(0, 2), fill="x")
        tk.Label(chip_outer, text=display_name,
                 bg=chip_color, fg="white",
                 font=("Segoe UI", 15, "bold"), anchor="center"
                 ).pack(padx=6, pady=3, fill="x")

        # ── Page number ─────────────────────────────────────────────────
        tk.Label(card, text=str(page["page_idx"] + 1),
                 bg=_CC_CARD, fg=_CC_NUM, font=("Segoe UI", 15)
                 ).pack(pady=(0, 6))

        return card

    # ──────────────────────────────────────────────────────────────────────────
    # Custom Combine — place()-based strip management
    # ──────────────────────────────────────────────────────────────────────────

    def _normal_card_x(self, idx: int) -> float:
        """x-coordinate for card at list position idx (no drag)."""
        return float(_STRIP_X + idx * _SLOT_W)

    def _full_rebuild(self):
        """
        Destroy all strip widgets and recreate them from scratch using place().
        Call only on add / delete / clear — NOT during drag reorder.
        """
        # Cancel any in-flight animation
        if self._reposition_id:
            self.after_cancel(self._reposition_id)
            self._reposition_id = None

        # Clean up drag state that might linger
        self._destroy_placeholder()
        if self.drag_ghost:
            try:
                self.drag_ghost.destroy()
            except tk.TclError:
                pass
            self.drag_ghost = None
        self.drag_source_idx       = None
        self.drag_hover_insert_idx = None

        # Destroy all children
        for w in self.custom_inner.winfo_children():
            w.destroy()
        self.custom_card_widgets.clear()
        self._plus_labels.clear()
        self._add_btn_frame = None
        self._card_x_pos.clear()
        self._reposition_targets.clear()

        n = len(self.custom_pages)
        self.custom_count_label.configure(
            text=f"{n} page{'s' if n != 1 else ''}" if n > 0 else "")

        if n == 0:
            # Empty state: just show help text (packed, not placed)
            self.custom_inner.configure(width=900, height=_STRIP_Y + _CARD_H + _STRIP_Y)
            tk.Label(
                self.custom_inner,
                text="Click  'Add PDFs…'  to get started.\n\n"
                     "Every page from every PDF you add will appear here as a thumbnail.\n"
                     "Drag to reorder  ·  ↻ to rotate  ·  ⧉ to duplicate  ·  🗑 to delete.",
                bg=_CC_BG, fg=_CC_PLUS, font=("Segoe UI", 15), justify="center"
            ).place(relx=0.5, rely=0.5, anchor="center")
            self._update_scrollregion()
            return

        # Set inner frame size explicitly (place() doesn't auto-resize parent)
        inner_w = _STRIP_X + n * _SLOT_W + 90
        inner_h = _STRIP_Y + _CARD_H + _STRIP_Y + 10
        self.custom_inner.configure(width=inner_w, height=inner_h)

        # Create and place each card
        for i, page in enumerate(self.custom_pages):
            card = self._make_page_card(page)
            x = self._normal_card_x(i)
            card.place(x=int(x), y=_STRIP_Y, width=_CARD_W, height=_CARD_H)
            self.custom_card_widgets.append(card)
            self._card_x_pos.append(x)

        # Initialize animation target list
        self._reposition_targets = list(self._card_x_pos)

        # Create separators and add button
        self._rebuild_separators()
        self._update_scrollregion()

    def _rebuild_separators(self):
        """Recreate the '+' labels and the 'Add PDF' button at their correct positions."""
        for lbl in self._plus_labels:
            try:
                lbl.destroy()
            except tk.TclError:
                pass
        self._plus_labels.clear()
        if self._add_btn_frame:
            try:
                self._add_btn_frame.destroy()
            except tk.TclError:
                pass
            self._add_btn_frame = None

        n = len(self.custom_card_widgets)
        if n == 0:
            return

        mid_y = _STRIP_Y + _CARD_H // 2

        # One "+" after each card (including after the last card)
        for i in range(n):
            sep_x = int(_STRIP_X + (i + 1) * _SLOT_W - 22)
            lbl = tk.Label(self.custom_inner, text="+", bg=_CC_BG, fg=_CC_PLUS,
                           font=("Segoe UI", 30, "bold"))
            lbl.place(x=sep_x, y=mid_y, anchor="center")
            self._plus_labels.append(lbl)

        # "Add PDF" circle button after the last "+"
        add_x = _STRIP_X + n * _SLOT_W
        add_y = _STRIP_Y + (_CARD_H - 72) // 2   # vertically centered

        add_frame = tk.Frame(self.custom_inner, bg=_CC_BG)
        add_frame.place(x=add_x, y=add_y)

        add_circle = tk.Frame(add_frame, bg=_CC_BG,
                               highlightbackground=_CC_PLUS, highlightthickness=2,
                               width=52, height=52)
        add_circle.pack()
        add_circle.pack_propagate(False)
        tk.Button(add_circle, text="+", bg=_CC_BG, fg=_CC_PLUS, relief="flat", bd=0,
                  activebackground=_CC_BG, activeforeground=_CC_BTN_FG,
                  font=("Segoe UI", 22), cursor="hand2",
                  command=self.add_pdfs_custom
                  ).place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(add_frame, text="Add PDF", bg=_CC_BG, fg=_CC_PLUS,
                 font=("Segoe UI", 11)).pack(pady=(4, 0))

        self._add_btn_frame = add_frame

    def _hide_separators(self):
        """Hide all '+' labels and the add button during drag."""
        for lbl in self._plus_labels:
            try:
                lbl.place_forget()
            except tk.TclError:
                pass
        if self._add_btn_frame:
            try:
                self._add_btn_frame.place_forget()
            except tk.TclError:
                pass

    def _update_scrollregion(self):
        self.custom_inner.update_idletasks()
        self.custom_canvas.configure(scrollregion=self.custom_canvas.bbox("all"))

    def _make_placeholder(self, x: int) -> tk.Canvas:
        """Create a dashed-border canvas at the given x position."""
        self._destroy_placeholder()
        c = tk.Canvas(self.custom_inner, width=_CARD_W, height=_CARD_H,
                      bg=_CC_BG, highlightthickness=0)
        # Dashed rounded rectangle
        c.create_rectangle(4, 4, _CARD_W - 4, _CARD_H - 4,
                           outline=_CC_PLUS, width=2, dash=(8, 5))
        c.place(x=x, y=_STRIP_Y)
        self._placeholder = c
        return c

    def _destroy_placeholder(self):
        if self._placeholder:
            try:
                self._placeholder.destroy()
            except tk.TclError:
                pass
            self._placeholder = None

    # ──────────────────────────────────────────────────────────────────────────
    # Custom Combine — page operations
    # ──────────────────────────────────────────────────────────────────────────

    def add_pdfs_custom(self):
        paths = filedialog.askopenfilenames(
            title="Select PDF files",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        if not paths:
            return
        for pdf_path in paths:
            try:
                doc     = fitz.open(pdf_path)
                n_pages = len(doc)
                self.set_status(f"Loading {n_pages} pages from {Path(pdf_path).name}…")
                self.update_idletasks()
                for page_idx in range(n_pages):
                    pil_img = self._render_page_pil(pdf_path, page_idx, 0, doc=doc)
                    thumb   = self._pil_to_thumb(pil_img, _THUMB_W, _THUMB_H)
                    self.custom_pages.append({
                        "pdf_path": pdf_path,
                        "page_idx": page_idx,
                        "rotation": 0,
                        "pil_img":  pil_img,
                        "thumb":    thumb,
                    })
                doc.close()
            except Exception as e:
                messagebox.showerror("Error loading PDF",
                                     f"Could not load:\n{pdf_path}\n\n{e}")
        self._full_rebuild()
        n = len(self.custom_pages)
        self.set_status(f"{n} page{'s' if n != 1 else ''} loaded.")

    def clear_custom(self):
        if not self.custom_pages:
            return
        self.custom_pages.clear()
        self._pdf_color_map.clear()
        self._next_color_idx = 0
        self._full_rebuild()
        self.set_status("Cleared.")

    def rotate_custom_page(self, idx: int):
        if idx < 0:
            return
        page             = self.custom_pages[idx]
        page["rotation"] = (page["rotation"] + 90) % 360
        page["pil_img"]  = self._render_page_pil(
            page["pdf_path"], page["page_idx"], page["rotation"])
        page["thumb"]    = self._pil_to_thumb(page["pil_img"], _THUMB_W, _THUMB_H)
        card = self.custom_card_widgets[idx]
        card._img_label.configure(image=page["thumb"])
        card._img_label._img_ref = page["thumb"]

    def duplicate_custom_page(self, idx: int):
        if idx < 0:
            return
        orig = self.custom_pages[idx]
        dupl = {
            "pdf_path": orig["pdf_path"],
            "page_idx": orig["page_idx"],
            "rotation": orig["rotation"],
            "pil_img":  orig["pil_img"],
            "thumb":    self._pil_to_thumb(orig["pil_img"], _THUMB_W, _THUMB_H),
        }
        self.custom_pages.insert(idx + 1, dupl)
        self._full_rebuild()
        self.set_status(f"Page duplicated. {len(self.custom_pages)} pages total.")

    def zoom_custom_page(self, idx: int):
        if idx < 0:
            return
        page = self.custom_pages[idx]
        try:
            doc  = fitz.open(page["pdf_path"])
            p    = doc[page["page_idx"]]
            zoom = min(600 / p.rect.width, 800 / p.rect.height)
            mat  = fitz.Matrix(zoom, zoom).prerotate(page["rotation"])
            pix  = p.get_pixmap(matrix=mat, alpha=False)
            img  = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc.close()
        except Exception as e:
            messagebox.showerror("Preview Error", str(e))
            return

        popup = tk.Toplevel(self)
        popup.title(f"Preview — {Path(page['pdf_path']).name}, page {page['page_idx'] + 1}")
        popup.resizable(False, False)
        photo = ImageTk.PhotoImage(img)
        lbl   = tk.Label(popup, image=photo, bd=0)
        lbl.image = photo
        lbl.pack()

    def delete_custom_page(self, idx: int):
        if idx < 0:
            return
        self.custom_pages.pop(idx)
        self._full_rebuild()
        n = len(self.custom_pages)
        self.set_status(f"{n} page{'s' if n != 1 else ''} remaining.")

    # ──────────────────────────────────────────────────────────────────────────
    # Custom Combine — drag-and-drop  (place()-based with dashed placeholder)
    # ──────────────────────────────────────────────────────────────────────────

    def _start_drag(self, _event, idx: int):
        if idx < 0 or self.drag_ghost is not None:
            return
        self.drag_source_idx = idx
        page = self.custom_pages[idx]

        # Dim the source card
        self.custom_card_widgets[idx].configure(
            bg=_CC_CARD_DIM, highlightbackground=_CC_CARD_DIM)

        # Hide separators so only the placeholder shows the target
        self._hide_separators()

        # Ghost thumbnail that follows the cursor
        self.drag_ghost = tk.Toplevel(self)
        self.drag_ghost.overrideredirect(True)
        self.drag_ghost.attributes("-alpha", 0.72)
        self.drag_ghost.attributes("-topmost", True)
        ghost_lbl = tk.Label(self.drag_ghost, image=page["thumb"], bd=2, relief="solid")
        ghost_lbl.pack()
        ghost_lbl._img_ref = page["thumb"]

        x = self.winfo_pointerx() - _THUMB_W // 2
        y = self.winfo_pointery() - _THUMB_H // 2
        self.drag_ghost.geometry(f"+{x}+{y}")

    def _on_drag(self, _event):
        if self.drag_ghost is None:
            return

        # Move ghost
        px = self.winfo_pointerx()
        py = self.winfo_pointery()
        self.drag_ghost.geometry(
            f"+{px - _THUMB_W // 2}+{py - _THUMB_H // 2}")

        # Determine insertion point
        new_insert = self._find_insert_point(px)
        if new_insert != self.drag_hover_insert_idx:
            self.drag_hover_insert_idx = new_insert
            self._update_drag_layout(new_insert)

    def _end_drag(self, _event):
        if self.drag_source_idx is None:
            return

        src    = self.drag_source_idx
        insert = self.drag_hover_insert_idx

        # Clear drag tracking before any widget ops
        self.drag_source_idx       = None
        self.drag_hover_insert_idx = None

        # Destroy ghost immediately
        if self.drag_ghost:
            try:
                self.drag_ghost.destroy()
            except tk.TclError:
                pass
            self.drag_ghost = None

        if insert is not None:
            self._complete_drop(src, insert)
        else:
            self._cancel_drag(src)

    # ── Insert-point detection ─────────────────────────────────────────────────

    def _find_insert_point(self, px: int) -> int:
        """
        Given a screen x-coordinate, return the insert_idx (0..n) where the
        dragged card should be inserted.
        """
        n   = len(self.custom_card_widgets)
        src = self.drag_source_idx
        if n == 0:
            return 0

        n_remaining = n - 1
        if n_remaining == 0:
            return 0

        # Convert screen x to canvas-relative x (accounting for scroll)
        try:
            canvas_x = px - self.custom_canvas.winfo_rootx() + self.custom_canvas.canvasx(0)
        except tk.TclError:
            return 0

        # The n_remaining non-src cards fill n_remaining visual slots (0..n_remaining-1)
        # Visual insert position is determined by which gap the cursor is in:
        # boundary between visual slot v and v+1 is at x = _STRIP_X + (v+1)*_SLOT_W - _SLOT_W/2
        raw = (canvas_x - _STRIP_X) / _SLOT_W
        visual_insert = max(0, min(n_remaining, round(raw)))

        # Convert visual_insert → insert_idx (accounting for the src card's slot)
        if visual_insert >= n_remaining:
            insert_idx = n            # append after all
        elif visual_insert < src:
            insert_idx = visual_insert
        else:
            # visual_insert >= src: the slot before us in the remaining list
            # maps to original index visual_insert + 1 (we skip src's slot)
            insert_idx = visual_insert + 1

        return insert_idx

    # ── Drag layout (placeholder + card animation) ─────────────────────────────

    def _drag_target_x(self, card_idx: int, src_idx: int, insert_idx: int) -> float:
        """
        Where should card[card_idx] sit during a drag with the given insert point?
        The src card stays put (we return its current x so it doesn't animate).
        All others slide to make room for the placeholder.
        """
        if card_idx == src_idx:
            return self._card_x_pos[card_idx]

        n = len(self.custom_card_widgets)
        remaining_idx = card_idx if card_idx < src_idx else card_idx - 1

        # visual_insert: which visual slot the placeholder occupies
        visual_insert = insert_idx if insert_idx <= src_idx else insert_idx - 1

        slot = remaining_idx if remaining_idx < visual_insert else remaining_idx + 1
        return float(_STRIP_X + slot * _SLOT_W)

    def _update_drag_layout(self, insert_idx: int):
        """
        Update the placeholder position and start animating cards to their
        target positions for the given insert_idx.
        """
        src = self.drag_source_idx
        if src is None:
            return

        n = len(self.custom_card_widgets)

        # Compute placeholder position
        visual_insert    = insert_idx if insert_idx <= src else insert_idx - 1
        placeholder_x    = _STRIP_X + visual_insert * _SLOT_W

        # Show/move placeholder
        self._make_placeholder(placeholder_x)

        # Compute target x for each card
        targets = [
            self._drag_target_x(i, src, insert_idx)
            for i in range(n)
        ]
        self._animate_to_targets(targets)

    def _animate_to_targets(self, targets: list[float]):
        """Start (or restart) a lerp animation toward the given x targets."""
        if self._reposition_id:
            self.after_cancel(self._reposition_id)
            self._reposition_id = None
        self._reposition_targets = targets
        self._do_animate_step()

    def _do_animate_step(self):
        """One lerp animation frame: move each card 35% of remaining distance."""
        src  = self.drag_source_idx   # may be None if drop already completed
        done = True

        for i, card in enumerate(self.custom_card_widgets):
            if i == src:
                continue
            target  = self._reposition_targets[i]
            curr    = self._card_x_pos[i]
            delta   = target - curr
            if abs(delta) < 0.5:
                self._card_x_pos[i] = target
                card.place(x=int(target), y=_STRIP_Y)
            else:
                new_x = curr + delta * _LERP_K
                self._card_x_pos[i] = new_x
                card.place(x=int(new_x), y=_STRIP_Y)
                done = False

        if not done:
            self._reposition_id = self.after(_ANIM_MS, self._do_animate_step)
        else:
            self._reposition_id = None

    # ── Drop / cancel ─────────────────────────────────────────────────────────

    def _complete_drop(self, src_idx: int, insert_idx: int):
        """
        Finalize the drop without destroying any card widgets.
        Cards are already at (or near) their final positions from the animation.
        """
        # Cancel ongoing animation, snap all non-src cards to exact targets
        if self._reposition_id:
            self.after_cancel(self._reposition_id)
            self._reposition_id = None

        n = len(self.custom_card_widgets)
        for i in range(n):
            if i == src_idx:
                continue
            target = self._reposition_targets[i] if i < len(self._reposition_targets) else self._normal_card_x(i)
            self._card_x_pos[i] = target
            self.custom_card_widgets[i].place(x=int(target), y=_STRIP_Y)

        # Destroy placeholder
        self._destroy_placeholder()

        # Compute actual destination index in the list
        dst_idx = insert_idx if insert_idx <= src_idx else insert_idx - 1

        if dst_idx != src_idx:
            # Reorder data and widget lists in memory (no widget destruction)
            page_data = self.custom_pages.pop(src_idx)
            src_card  = self.custom_card_widgets.pop(src_idx)
            x_pos     = self._card_x_pos.pop(src_idx)

            self.custom_pages.insert(dst_idx, page_data)
            self.custom_card_widgets.insert(dst_idx, src_card)
            self._card_x_pos.insert(dst_idx, x_pos)

        # Place the src card at its final slot (placeholder position)
        visual_insert = insert_idx if insert_idx <= src_idx else insert_idx - 1
        final_x = _STRIP_X + visual_insert * _SLOT_W
        src_card = self.custom_card_widgets[dst_idx]
        src_card.configure(bg=_CC_CARD, highlightbackground=_CC_CARD_BRD)
        src_card.place(x=final_x, y=_STRIP_Y, width=_CARD_W, height=_CARD_H)
        self._card_x_pos[dst_idx] = float(final_x)

        # Snap all positions to normal (they should already be there)
        for i in range(len(self.custom_card_widgets)):
            self._card_x_pos[i] = self._normal_card_x(i)
            self.custom_card_widgets[i].place(x=int(self._normal_card_x(i)), y=_STRIP_Y)

        self._reposition_targets = list(self._card_x_pos)

        # Rebuild separators at their correct positions
        self._rebuild_separators()

    def _cancel_drag(self, src_idx: int):
        """Restore everything to normal positions (drop was cancelled)."""
        if self._reposition_id:
            self.after_cancel(self._reposition_id)
            self._reposition_id = None

        self._destroy_placeholder()

        n = len(self.custom_card_widgets)
        for i in range(n):
            x = self._normal_card_x(i)
            self._card_x_pos[i] = x
            self.custom_card_widgets[i].place(x=int(x), y=_STRIP_Y)

        if 0 <= src_idx < len(self.custom_card_widgets):
            self.custom_card_widgets[src_idx].configure(
                bg=_CC_CARD, highlightbackground=_CC_CARD_BRD)

        self._reposition_targets = list(self._card_x_pos)
        self._rebuild_separators()

    # ──────────────────────────────────────────────────────────────────────────
    # Custom Combine — output
    # ──────────────────────────────────────────────────────────────────────────

    def browse_custom_output(self):
        folder = filedialog.askdirectory(title="Choose folder to save the custom PDF")
        if folder:
            self.custom_output_dir.set(folder)

    def do_custom_combine(self):
        if not self.custom_pages:
            messagebox.showerror("No Pages", "Add at least one PDF first.")
            return
        out_dir  = self.custom_output_dir.get()
        out_name = self.custom_output_name.get().strip()
        if not out_dir:
            messagebox.showerror("Missing Folder", "Please choose an output folder.")
            return
        if not out_name:
            messagebox.showerror("Missing File Name", "Please enter a file name.")
            return

        output_path = Path(out_dir) / out_name
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        try:
            writer       = PdfWriter()
            open_readers : dict[str, PdfReader] = {}
            for page_data in self.custom_pages:
                pp = page_data["pdf_path"]
                if pp not in open_readers:
                    open_readers[pp] = PdfReader(pp)
                writer.add_page(open_readers[pp].pages[page_data["page_idx"]])
                if page_data["rotation"]:
                    writer.pages[-1].rotate(page_data["rotation"])
            with open(output_path, "wb") as f:
                writer.write(f)
        except PermissionError:
            messagebox.showerror("Permission Denied",
                                 f"Cannot write to:\n{output_path}\n\nClose the file first.")
            return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save PDF:\n{e}")
            return

        n = len(self.custom_pages)
        self.set_status(f"Saved {n} page{'s' if n != 1 else ''} → {output_path.name}")
        self.custom_result_label.configure(
            text=f"✓  Saved {n} page{'s' if n != 1 else ''} → {output_path.name}")
        self.custom_open_file_btn.configure(command=lambda p=output_path: os.startfile(p))
        self.custom_open_folder_btn.configure(
            command=lambda d=output_path.parent: os.startfile(d))
        self.custom_result_frame.grid()

    # ──────────────────────────────────────────────────────────────────────────
    # PDF rendering helpers
    # ──────────────────────────────────────────────────────────────────────────

    def _render_page_pil(self, pdf_path: str, page_idx: int, rotation: int,
                         doc=None) -> Image.Image:
        close_after = doc is None
        if doc is None:
            doc = fitz.open(pdf_path)
        page = doc[page_idx]
        rect = page.rect
        zoom = min(_BASE_W / rect.width, _BASE_H / rect.height)
        mat  = fitz.Matrix(zoom, zoom).prerotate(rotation)
        pix  = page.get_pixmap(matrix=mat, alpha=False)
        img  = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        base = Image.new("RGB", (_BASE_W, _BASE_H), (245, 248, 255))
        base.paste(img, ((_BASE_W - img.width) // 2, (_BASE_H - img.height) // 2))
        if close_after:
            doc.close()
        return base

    def _pil_to_thumb(self, pil_img: Image.Image,
                      tw: int, th: int) -> ImageTk.PhotoImage:
        scaled = pil_img.resize((tw, th), Image.LANCZOS)
        return ImageTk.PhotoImage(scaled)

    # ──────────────────────────────────────────────────────────────────────────
    # Extract tab — event handlers
    # ──────────────────────────────────────────────────────────────────────────

    def browse_source(self):
        path = filedialog.askopenfilename(
            title="Select source PDF",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        if not path:
            return
        try:
            reader = PdfReader(path)
            self.extract_page_count = len(reader.pages)
        except Exception as e:
            messagebox.showerror("Error reading PDF", str(e))
            return
        self.extract_source_path.set(path)
        self.extract_page_count_label.configure(
            text=f"PDF has {self.extract_page_count} page(s).")
        self.set_status(f"Loaded: {Path(path).name}  ({self.extract_page_count} pages)")

    def browse_extract_output(self):
        folder = filedialog.askdirectory(title="Choose folder to save the extracted PDF")
        if folder:
            self.extract_output_dir.set(folder)

    def do_extract(self):
        source   = self.extract_source_path.get()
        out_dir  = self.extract_output_dir.get()
        out_name = self.extract_output_name.get().strip()
        page_str = self.extract_pages_var.get()

        if not source or not os.path.isfile(source):
            messagebox.showerror("Missing Input", "Please select a source PDF first (Step 1).")
            return
        if not out_dir:
            messagebox.showerror("Missing Folder", "Please choose an output folder (Step 3).")
            return
        if not out_name:
            messagebox.showerror("Missing File Name", "Please enter a file name (Step 3).")
            return
        if not page_str.strip():
            messagebox.showerror("Missing Pages", "Please enter which pages to extract (Step 2).")
            return

        output_path = Path(out_dir) / out_name
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        try:
            reader     = PdfReader(source)
            page_count = len(reader.pages)
        except Exception as e:
            messagebox.showerror("Error reading PDF", str(e))
            return

        try:
            indices = self.parse_page_range(page_str, page_count)
        except ValueError as e:
            messagebox.showerror("Invalid Page Range", str(e))
            return

        try:
            writer = PdfWriter()
            for idx in indices:
                writer.add_page(reader.pages[idx])
            with open(output_path, "wb") as f:
                writer.write(f)
        except PermissionError:
            messagebox.showerror("Permission Denied",
                                 f"Cannot write to:\n{output_path}\n\nClose the file first.")
            return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to extract pages:\n{e}")
            return

        n = len(indices)
        self.set_status(f"Extracted {n} page(s) → {output_path.name}")
        self.extract_result_label.configure(
            text=f"✓  Extracted {n} page{'s' if n != 1 else ''} → {output_path.name}")
        self.extract_open_file_btn.configure(command=lambda p=output_path: os.startfile(p))
        self.extract_open_folder_btn.configure(
            command=lambda d=output_path.parent: os.startfile(d))
        self.extract_result_frame.grid()

    # ──────────────────────────────────────────────────────────────────────────
    # Combine tab — event handlers
    # ──────────────────────────────────────────────────────────────────────────

    def add_pdfs(self):
        paths = filedialog.askopenfilenames(
            title="Select PDF files to add",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        added = 0
        for p in paths:
            if p not in self.pdf_paths:
                self.pdf_paths.append(p)
                added += 1
        self._refresh_listbox()
        if added:
            self.set_status(f"Added {added} file(s). Total: {len(self.pdf_paths)}")

    def remove_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        idx     = sel[0]
        removed = Path(self.pdf_paths[idx]).name
        del self.pdf_paths[idx]
        self._refresh_listbox()
        new_idx = min(idx, len(self.pdf_paths) - 1)
        if new_idx >= 0:
            self.listbox.selection_set(new_idx)
        self.set_status(f"Removed: {removed}")

    def move_up(self):
        sel = self.listbox.curselection()
        if not sel or sel[0] == 0:
            return
        idx = sel[0]
        self.pdf_paths[idx - 1], self.pdf_paths[idx] = (
            self.pdf_paths[idx], self.pdf_paths[idx - 1])
        self._refresh_listbox()
        self.listbox.selection_set(idx - 1)

    def move_down(self):
        sel = self.listbox.curselection()
        if not sel or sel[0] == len(self.pdf_paths) - 1:
            return
        idx = sel[0]
        self.pdf_paths[idx + 1], self.pdf_paths[idx] = (
            self.pdf_paths[idx], self.pdf_paths[idx + 1])
        self._refresh_listbox()
        self.listbox.selection_set(idx + 1)

    def clear_all(self):
        if not self.pdf_paths:
            return
        self.pdf_paths.clear()
        self._refresh_listbox()
        self.set_status("List cleared.")

    def browse_combine_output(self):
        folder = filedialog.askdirectory(title="Choose folder to save the combined PDF")
        if folder:
            self.combine_output_dir.set(folder)

    def do_combine(self):
        if len(self.pdf_paths) < 2:
            messagebox.showerror("Not Enough Files", "Add at least 2 PDFs to the list (Step 1).")
            return
        out_dir  = self.combine_output_dir.get()
        out_name = self.combine_output_name.get().strip()
        if not out_dir:
            messagebox.showerror("Missing Folder", "Please choose an output folder (Step 2).")
            return
        if not out_name:
            messagebox.showerror("Missing File Name", "Please enter a file name (Step 2).")
            return

        output_path = Path(out_dir) / out_name
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        for p in self.pdf_paths:
            if Path(p).resolve() == output_path.resolve():
                messagebox.showerror("Invalid Output",
                                     "Output file cannot be the same as an input file.")
                return

        try:
            writer      = PdfWriter()
            total_pages = 0
            for pdf_path in self.pdf_paths:
                reader = PdfReader(pdf_path)
                for page in reader.pages:
                    writer.add_page(page)
                total_pages += len(reader.pages)
            with open(output_path, "wb") as f:
                writer.write(f)
        except PermissionError:
            messagebox.showerror("Permission Denied",
                                 f"Cannot write to:\n{output_path}\n\nClose the file first.")
            return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to combine PDFs:\n{e}")
            return

        n = len(self.pdf_paths)
        self.set_status(f"Combined {n} PDFs ({total_pages} pages) → {output_path.name}")
        self.combine_result_label.configure(
            text=f"✓  Combined {n} files ({total_pages} pages total) → {output_path.name}")
        self.combine_open_file_btn.configure(command=lambda p=output_path: os.startfile(p))
        self.combine_open_folder_btn.configure(
            command=lambda d=output_path.parent: os.startfile(d))
        self.combine_result_frame.grid()

    # ──────────────────────────────────────────────────────────────────────────
    # Convert to PDF tab — event handlers
    # ──────────────────────────────────────────────────────────────────────────

    def add_convert_files(self):
        # Build the filter string for all supported formats
        all_exts = " ".join(f"*{e}" for e in sorted(_ALL_CONVERT_EXTS))
        img_exts = " ".join(f"*{e}" for e in sorted(_IMAGE_EXTS))
        word_exts = " ".join(f"*{e}" for e in sorted(_WORD_EXTS))
        other_exts = " ".join(f"*{e}" for e in sorted(_FITZ_EXTS))

        paths = filedialog.askopenfilenames(
            title="Select files to convert",
            filetypes=[
                ("All supported", all_exts),
                ("Images", img_exts),
                ("Word documents", word_exts),
                ("Other documents", other_exts),
                ("All files", "*.*"),
            ])
        added = 0
        for p in paths:
            if p not in self.convert_paths:
                self.convert_paths.append(p)
                added += 1
        self._refresh_convert_listbox()
        if added:
            self.set_status(f"Added {added} file(s). Total: {len(self.convert_paths)}")

    def remove_convert_selected(self):
        sel = self.convert_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        removed = Path(self.convert_paths[idx]).name
        del self.convert_paths[idx]
        self._refresh_convert_listbox()
        new_idx = min(idx, len(self.convert_paths) - 1)
        if new_idx >= 0:
            self.convert_listbox.selection_set(new_idx)
        self.set_status(f"Removed: {removed}")

    def move_convert_up(self):
        sel = self.convert_listbox.curselection()
        if not sel or sel[0] == 0:
            return
        idx = sel[0]
        self.convert_paths[idx - 1], self.convert_paths[idx] = (
            self.convert_paths[idx], self.convert_paths[idx - 1])
        self._refresh_convert_listbox()
        self.convert_listbox.selection_set(idx - 1)

    def move_convert_down(self):
        sel = self.convert_listbox.curselection()
        if not sel or sel[0] == len(self.convert_paths) - 1:
            return
        idx = sel[0]
        self.convert_paths[idx + 1], self.convert_paths[idx] = (
            self.convert_paths[idx], self.convert_paths[idx + 1])
        self._refresh_convert_listbox()
        self.convert_listbox.selection_set(idx + 1)

    def clear_convert_all(self):
        if not self.convert_paths:
            return
        self.convert_paths.clear()
        self._refresh_convert_listbox()
        self.set_status("List cleared.")

    def browse_convert_output(self):
        folder = filedialog.askdirectory(title="Choose folder to save the converted PDF")
        if folder:
            self.convert_output_dir.set(folder)

    def _file_to_pdf_reader(self, file_path: str) -> PdfReader:
        """Convert any supported file to a PdfReader with one or more pages."""
        ext = Path(file_path).suffix.lower()

        if ext in _IMAGE_EXTS:
            return self._image_to_pdf_reader(file_path)
        elif ext in _WORD_EXTS:
            return self._word_to_pdf_reader(file_path)
        elif ext in _FITZ_EXTS:
            return self._fitz_to_pdf_reader(file_path)
        else:
            raise ValueError(f"Unsupported file format: {ext}")

    def _image_to_pdf_reader(self, file_path: str) -> PdfReader:
        """Convert an image to a PDF page fitted to A4, auto-orienting."""
        a4_w, a4_h = 595.28, 841.89
        margin = 36  # 0.5-inch margins

        img = Image.open(file_path)
        img_w, img_h = img.size
        img.close()

        # Landscape image → landscape page
        if img_w > img_h:
            pw, ph = a4_h, a4_w
        else:
            pw, ph = a4_w, a4_h

        doc = fitz.open()
        page = doc.new_page(width=pw, height=ph)

        # Scale image to fit within margins, don't upscale small images
        avail_w, avail_h = pw - 2 * margin, ph - 2 * margin
        scale = min(avail_w / img_w, avail_h / img_h, 1.0)
        fw, fh = img_w * scale, img_h * scale

        # Center on page
        x0 = (pw - fw) / 2
        y0 = (ph - fh) / 2
        page.insert_image(fitz.Rect(x0, y0, x0 + fw, y0 + fh), filename=file_path)

        pdf_data = doc.tobytes()
        doc.close()
        return PdfReader(io.BytesIO(pdf_data))

    def _word_to_pdf_reader(self, file_path: str) -> PdfReader:
        """Convert a .doc/.docx to PDF via Microsoft Word (PowerShell COM)."""
        word_abs = str(Path(file_path).resolve()).replace("/", "\\")

        # Create a temp file for the PDF output
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".pdf")
        os.close(tmp_fd)
        pdf_abs = str(Path(tmp_path).resolve()).replace("/", "\\")

        try:
            # Drive Word via PowerShell COM automation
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
                capture_output=True, text=True, timeout=120)

            if result.returncode != 0 or not Path(tmp_path).exists():
                err = result.stderr.strip() or "Unknown error"
                raise RuntimeError(
                    f"Word conversion failed.\n\n"
                    f"Make sure Microsoft Word is installed.\n\n"
                    f"Details: {err}")

            # Read the converted PDF into memory so we can delete the temp file
            with open(tmp_path, "rb") as f:
                pdf_data = io.BytesIO(f.read())
            return PdfReader(pdf_data)

        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _fitz_to_pdf_reader(self, file_path: str) -> PdfReader:
        """Convert an XPS/EPUB/CBZ/FB2/SVG to PDF via PyMuPDF."""
        doc = fitz.open(file_path)
        pdf_bytes = doc.convert_to_pdf()
        doc.close()
        return PdfReader(io.BytesIO(pdf_bytes))

    def do_convert(self):
        if not self.convert_paths:
            messagebox.showerror("No Files", "Add at least one file to convert.")
            return
        out_dir  = self.convert_output_dir.get()
        out_name = self.convert_output_name.get().strip()
        if not out_dir:
            messagebox.showerror("Missing Folder", "Please choose an output folder (Step 2).")
            return
        if not out_name:
            messagebox.showerror("Missing File Name", "Please enter a file name (Step 2).")
            return

        output_path = Path(out_dir) / out_name
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        try:
            writer = PdfWriter()
            total_pages = 0
            for i, file_path in enumerate(self.convert_paths):
                self.set_status(
                    f"Converting {i + 1}/{len(self.convert_paths)}: "
                    f"{Path(file_path).name}…")
                self.update_idletasks()

                reader = self._file_to_pdf_reader(file_path)
                for page in reader.pages:
                    writer.add_page(page)
                total_pages += len(reader.pages)

            with open(output_path, "wb") as f:
                writer.write(f)
        except PermissionError:
            messagebox.showerror("Permission Denied",
                                 f"Cannot write to:\n{output_path}\n\nClose the file first.")
            return
        except Exception as e:
            messagebox.showerror("Conversion Error",
                                 f"Failed to convert:\n{e}")
            return

        n = len(self.convert_paths)
        self.set_status(
            f"Converted {n} file(s) ({total_pages} pages) → {output_path.name}")
        self.convert_result_label.configure(
            text=f"✓  Converted {n} file(s) ({total_pages} pages) → {output_path.name}")
        self.convert_open_file_btn.configure(
            command=lambda p=output_path: os.startfile(p))
        self.convert_open_folder_btn.configure(
            command=lambda d=output_path.parent: os.startfile(d))
        self.convert_result_frame.grid()

    def _refresh_convert_listbox(self):
        self.convert_listbox.delete(0, tk.END)
        for i, path in enumerate(self.convert_paths):
            ext = Path(path).suffix.lower()
            # Show format tag for clarity
            if ext in _IMAGE_EXTS:
                tag = "IMG"
            elif ext in _WORD_EXTS:
                tag = "DOC"
            else:
                tag = ext.upper().lstrip(".")
            self.convert_listbox.insert(
                tk.END, f"  {i + 1}.  [{tag}]  {Path(path).name}")

    # ──────────────────────────────────────────────────────────────────────────
    # Shared helpers
    # ──────────────────────────────────────────────────────────────────────────

    def parse_page_range(self, page_str: str, max_pages: int) -> list:
        pages: set = set()
        page_str = page_str.strip()
        if not page_str:
            raise ValueError("Page range cannot be empty.")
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
                    pages.add(p - 1)
            else:
                if not token.isdigit():
                    raise ValueError(f"'{token}' is not a valid page number.")
                p = int(token)
                if p < 1 or p > max_pages:
                    raise ValueError(f"Page {p} is out of range (1–{max_pages}).")
                pages.add(p - 1)
        return sorted(pages)

    def _refresh_listbox(self):
        self.listbox.delete(0, tk.END)
        for i, path in enumerate(self.pdf_paths):
            self.listbox.insert(tk.END, f"  {i + 1}.  {Path(path).name}")

    def set_status(self, message: str):
        self.status_label.configure(text=message)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")
    app = PDFEditorApp()
    app.mainloop()
