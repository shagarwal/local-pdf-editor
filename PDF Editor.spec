# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the Folio-redesigned PDF Editor.
# Entry point is main.py (PySide6 UI); the legacy CustomTkinter app has been removed.

from PyInstaller.utils.hooks import collect_data_files

datas = []
# PyMuPDF ships fontconfig / cmap resources that must accompany the binary.
datas += collect_data_files('pymupdf')
# Bundle Folio's TTFs + OFL licenses so the frozen .exe can load Inter,
# Instrument Serif, and JetBrains Mono at runtime via QFontDatabase.
datas += [('resources/fonts', 'resources/fonts')]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    # PySide6 modules that Qt may pull in at runtime but PyInstaller's static
    # analysis misses. QtSvg is used by ui.icons for stroke-path icons; ImageQt
    # is used by the thumbnail pipeline to convert PIL Images to QImages.
    hiddenimports=[
        'PySide6.QtSvg',
        'PySide6.QtSvgWidgets',
        'PIL.ImageQt',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # The legacy UI is gone; exclude CustomTkinter and Tk runtime so they
        # don't bloat the bundle via transitive imports in any shared module.
        'customtkinter',
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PDF Editor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
