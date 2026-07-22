# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for AZ P4110 / AZ400K Process Window Simulator  v2.0.0
# Build:  build_exe.bat   (or:  pyinstaller ProcessWindowSim.spec --noconfirm)

a = Analysis(
    ['app_gui.py'],
    pathex=['.'],
    binaries=[],
    datas=[],
    hiddenimports=[
        # ── Core app modules (v2.0.0) ─────────────────────────────────────────
        'resist_sim',
        'mask_usaf',
        'mask_squares',
        'mask_gds',
        'analysis_panels',
        'experiment_engine',
        'experiment_tab',
        'pdf_report',
        'quiz_mode',
        # ── PyQt6 ─────────────────────────────────────────────────────────────
        'PyQt6.sip',
        'PyQt6.QtPrintSupport',
        # ── matplotlib ────────────────────────────────────────────────────────
        'matplotlib.backends.backend_qtagg',
        'matplotlib.backends.backend_qt',
        'matplotlib.backends.backend_pdf',
        'matplotlib.backends.backend_agg',
        'matplotlib.backends.backend_svg',
        'matplotlib.collections',
        'mpl_toolkits.mplot3d',
        'mpl_toolkits.mplot3d.axes3d',
        # ── scipy ─────────────────────────────────────────────────────────────
        'scipy.ndimage',
        'scipy.ndimage._filters',
        'scipy.optimize',
        'scipy.optimize._minpack',
        'scipy._lib.messagestream',
        'scipy.special._ufuncs_cxx',
        # ── scikit-learn (GP fitting) ─────────────────────────────────────────
        'sklearn',
        'sklearn.gaussian_process',
        'sklearn.gaussian_process.kernels',
        'sklearn.preprocessing',
        'sklearn.utils',
        'sklearn.utils._bunch',
        'sklearn.utils.validation',
        # ── gdstk and Pillow (GDS/OASIS import) ──────────────────────────────
        'gdstk',
        'PIL',
        'PIL.Image',
        'PIL.ImageDraw',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'wx', 'gi', 'PySide2', 'PySide6'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='ProcessWindowSim',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,           # strip debug symbols — smaller file, less metadata
    upx=False,            # UPX off: avoids false-positive AV alerts in lab
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,        # no black console window for a GUI app
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    icon=None,
)
