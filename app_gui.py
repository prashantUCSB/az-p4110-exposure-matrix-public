"""
AZ P4110 / AZ400K Process Window Simulator — PyQt6 GUI
Run:  python app_gui.py   (or F5 in VS Code)
"""

VERSION = "2.0.0"

import sys
import math
import numpy as np
import matplotlib.cm as mcm
import matplotlib.colors as mcolors

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGroupBox, QLabel, QSpinBox, QDoubleSpinBox,
    QComboBox, QPushButton, QRadioButton, QButtonGroup,
    QSizePolicy, QSplitter, QStatusBar, QFileDialog,
    QDialog, QSlider, QScrollArea, QTabWidget, QTextBrowser, QCheckBox,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QAction

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.patches as mpatches
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec

import resist_sim as sim
from mask_usaf import make_usaf_mask, usaf_groups_for_mfs, usaf_bar_um
from mask_squares import make_squares_mask, squares_sizes_um
try:
    import mask_gds
    GDS_OK = True
except ImportError:
    GDS_OK = False

from analysis_panels import AnalysisPanel, ContourPanel, TornadoPanel
from experiment_tab import ExperimentTab
from quiz_mode import QuizPanel
import pdf_report

# ── Simulation mode presets ───────────────────────────────────────────────────
#   diffusion_px   : penumbra floor (px).  Larger = more visible edge effects.
#   corner_sens    : mouse-bite strength.
#   sharpness      : resist sigmoid γ.  Lower = softer edges, more CD loss.
#   annotate       : draw defect label badge on each cell.
#   pw_overlay     : color cell border by defect severity (green/yellow/red).
#   profile_bar    : waterfall fill_between in the profile strip.

MODES = ["Realistic", "Pedagogical — Lab", "Pedagogical — Demo"]

PRESETS = {
    "Realistic": dict(
        diffusion_px=2.0, corner_sens=0.65, sharpness=12.0,
        annotate=False, pw_overlay=False, profile_bar=False,
    ),
    "Pedagogical — Lab": dict(
        diffusion_px=4.0, corner_sens=1.0,  sharpness=8.0,
        annotate=True,  pw_overlay=True,  profile_bar=False,
    ),
    "Pedagogical — Demo": dict(
        diffusion_px=6.0, corner_sens=1.5,  sharpness=5.0,
        annotate=True,  pw_overlay=True,  profile_bar=True,
    ),
}

# Border/badge colour per defect class
DEFECT_COLORS = {
    "nominal":    "#22CC55",
    "marginal":   "#FFCC00",
    "CD loss":    "#FF8800",
    "bridging":   "#FF5500",
    "scum":       "#FF44AA",
    "collapsed":  "#FF2222",
    "no pattern": "#888888",
}


# ── Widget helpers ────────────────────────────────────────────────────────────

def linspace_int(lo, hi, n):
    return [int(round(v)) for v in np.linspace(lo, hi, n)]


def _hrow(*widgets):
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    for w in widgets:
        lay.addWidget(w)
    return lay


def _ispin(lo, hi, val, suffix=""):
    sb = QSpinBox()
    sb.setRange(int(lo), int(hi))
    sb.setValue(int(val))
    if suffix:
        sb.setSuffix(f" {suffix}")
    sb.setFixedWidth(110)
    return sb


def _dspin(lo, hi, val, decimals=2, suffix="", step=0.05):
    sb = QDoubleSpinBox()
    sb.setRange(lo, hi)
    sb.setValue(val)
    sb.setDecimals(decimals)
    sb.setSingleStep(step)
    if suffix:
        sb.setSuffix(f" {suffix}")
    sb.setFixedWidth(110)
    return sb


# ── Main window ───────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(
            f"AZ P4110 / AZ400K — Process Window Simulator  v{VERSION}")
        self.setMinimumSize(1500, 880)

        self._debounce = QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._render)

        self._rng        = np.random.default_rng(42)
        self._mask_cache: dict = {}
        self._cell_ax_map: dict = {}   # ax → (dose, develop) for click-to-profile
        self._mode_idx   = 0           # index into MODES list

        # Animation state
        self._anim_timer  = QTimer()
        self._anim_timer.timeout.connect(self._advance_animation)
        self._anim_frames: list = []   # list of (dose, resist_grid, cd_nm)
        self._anim_idx    = 0

        # Last render data for analysis panels / quiz
        self._last_resist_grids: dict = {}
        self._last_nom_resist   = None
        self._panel_dirty       = {1: True, 2: True, 3: True}

        self._build_ui()
        self._update_res_label()
        self._update_mask_subwidgets()
        self._update_spectral_label()
        self._schedule()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # ── Scrollable control panel ──────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setMinimumWidth(240)
        scroll.setMaximumWidth(520)
        scroll.setStyleSheet("QScrollArea { border: none; }")

        ctrl_inner = QWidget()
        ctrl_lay = QVBoxLayout(ctrl_inner)
        ctrl_lay.setContentsMargins(4, 4, 4, 6)
        ctrl_lay.setSpacing(8)
        scroll.setWidget(ctrl_inner)
        splitter.addWidget(scroll)

        # ── Right panel: 6-tab QTabWidget ────────────────────────────────────
        self._fig    = Figure(tight_layout=False)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Expanding)

        # Matrix tab wrapper (animation toolbar + canvas)
        matrix_tab = QWidget()
        mtab_lay   = QVBoxLayout(matrix_tab)
        mtab_lay.setContentsMargins(0, 0, 0, 0)
        mtab_lay.setSpacing(2)

        anim_bar = QHBoxLayout()
        anim_bar.setContentsMargins(4, 2, 4, 2)
        self._play_btn = QPushButton("▶ Play")
        self._play_btn.setFixedHeight(26)
        self._play_btn.setCheckable(True)
        self._play_btn.toggled.connect(self._toggle_animation)
        anim_bar.addWidget(self._play_btn)
        anim_bar.addWidget(QLabel("fps:"))
        self._fps_spin = QSpinBox()
        self._fps_spin.setRange(1, 30)
        self._fps_spin.setValue(4)
        self._fps_spin.setFixedWidth(52)
        anim_bar.addWidget(self._fps_spin)
        self._anim_lbl = QLabel("")
        self._anim_lbl.setStyleSheet("color:#88CCFF; font-size:10px;")
        anim_bar.addWidget(self._anim_lbl)
        anim_bar.addStretch()
        mtab_lay.addLayout(anim_bar)
        mtab_lay.addWidget(self._canvas, 1)

        # Analysis panels (instantiated once, reused)
        self._analysis_panel = AnalysisPanel()
        self._contour_panel  = ContourPanel()
        self._tornado_panel  = TornadoPanel()
        self._experiment_tab = ExperimentTab()
        self._quiz_panel     = QuizPanel()

        # Wire experiment "apply" signal → update main spinboxes
        self._experiment_tab.params_fitted.connect(self._on_params_fitted)

        self._right_tabs = QTabWidget()
        self._right_tabs.addTab(matrix_tab,             "Matrix")       # 0
        self._right_tabs.addTab(self._analysis_panel,   "Analysis")     # 1
        self._right_tabs.addTab(self._contour_panel,    "Contour")      # 2
        self._right_tabs.addTab(self._tornado_panel,    "Tornado")      # 3
        self._right_tabs.addTab(self._experiment_tab,   "Experiment")   # 4
        self._right_tabs.addTab(self._quiz_panel,       "Quiz")         # 5

        splitter.addWidget(self._right_tabs)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        self._right_tabs.currentChanged.connect(self._on_tab_changed)

        # ── Layout helpers ────────────────────────────────────────────────────
        def _grp(title):
            """Group box with consistent padding."""
            g = QGroupBox(title)
            v = QVBoxLayout(g)
            v.setContentsMargins(9, 6, 9, 9)
            v.setSpacing(5)
            return g, v

        def _form(parent_lay):
            """Right-aligned form layout attached to parent."""
            f = QFormLayout()
            f.setLabelAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f.setHorizontalSpacing(8)
            f.setVerticalSpacing(6)
            f.setContentsMargins(0, 2, 0, 2)
            parent_lay.addLayout(f)
            return f

        def _note(text):
            lbl = QLabel(text)
            lbl.setStyleSheet(
                "color: #888888; font-size: 10px; padding-left: 2px;")
            lbl.setWordWrap(True)
            return lbl

        # ── 1. Mask Pattern ───────────────────────────────────────────────────
        mask_grp, mask_lay = _grp("Mask Pattern")

        self._rb_mixed   = QRadioButton("Mixed L/S + Contacts")
        self._rb_usaf    = QRadioButton("USAF 1951 Resolution Chart")
        self._rb_squares = QRadioButton("Squares Grid")
        self._rb_gds     = QRadioButton("GDS / OASIS File")
        if not GDS_OK:
            self._rb_gds.setEnabled(False)
            self._rb_gds.setToolTip("Install gdstk to enable:  pip install gdstk")
        self._rb_mixed.setChecked(True)
        _mask_bg = QButtonGroup(self)
        for rb in (self._rb_mixed, self._rb_usaf, self._rb_squares, self._rb_gds):
            _mask_bg.addButton(rb)
            mask_lay.addWidget(rb)
            rb.toggled.connect(self._on_mask_type_change)

        # ── Squares sub-widget ────────────────────────────────────────────────
        self._sq_widget = QWidget()
        sq_lay = QVBoxLayout(self._sq_widget)
        sq_lay.setContentsMargins(16, 2, 0, 2)
        sq_lay.setSpacing(3)
        sq_form = _form(sq_lay)
        self._sq_n   = _ispin(2, 5, 3)
        self._sq_min = _dspin(0.05, 20.0, 0.5, suffix=" µm")
        self._sq_max = _dspin(0.05, 20.0, 4.0, suffix=" µm")
        sq_form.addRow("Grid N×N:", self._sq_n)
        sq_form.addRow("Min size:",  self._sq_min)
        sq_form.addRow("Max size:",  self._sq_max)
        for w in (self._sq_n, self._sq_min, self._sq_max):
            w.valueChanged.connect(self._schedule)
        mask_lay.addWidget(self._sq_widget)

        # ── GDS sub-widget ────────────────────────────────────────────────────
        self._gds_info = None           # mask_gds.GdsInfo or None
        self._gds_widget = QWidget()
        gds_lay = QVBoxLayout(self._gds_widget)
        gds_lay.setContentsMargins(16, 2, 0, 4)
        gds_lay.setSpacing(4)

        # File row
        gds_file_row = QHBoxLayout()
        gds_file_row.setContentsMargins(0, 0, 0, 0)
        gds_browse_btn = QPushButton("Browse GDS…")
        gds_browse_btn.setFixedHeight(26)
        gds_browse_btn.clicked.connect(self._on_gds_browse)
        gds_stats_btn = QPushButton("Stats")
        gds_stats_btn.setFixedHeight(26)
        gds_stats_btn.setFixedWidth(46)
        gds_stats_btn.setToolTip("Show file info and OASIS compression ratio")
        gds_stats_btn.clicked.connect(self._on_gds_stats)
        self._gds_path_lbl = QLabel("(no file)")
        self._gds_path_lbl.setStyleSheet("color:#888;font-size:9px;")
        self._gds_path_lbl.setWordWrap(True)
        gds_file_row.addWidget(gds_browse_btn)
        gds_file_row.addWidget(gds_stats_btn)
        gds_lay.addLayout(gds_file_row)
        gds_lay.addWidget(self._gds_path_lbl)

        # Cell / layer combos
        gds_sel_form = _form(gds_lay)
        self._gds_cell_combo  = QComboBox()
        self._gds_layer_combo = QComboBox()
        self._gds_cell_combo.setToolTip("Top-level cell to simulate")
        self._gds_layer_combo.setToolTip("Layer : datatype pair to simulate")
        gds_sel_form.addRow("Cell:",  self._gds_cell_combo)
        gds_sel_form.addRow("Layer:", self._gds_layer_combo)
        self._gds_cell_combo.currentTextChanged.connect(self._on_gds_cell_change)
        self._gds_layer_combo.currentTextChanged.connect(self._on_gds_layer_change)

        # Polarity
        gds_lay.addWidget(QLabel("Polarity:"))
        gds_pol_row = QHBoxLayout()
        gds_pol_row.setContentsMargins(0, 0, 0, 0)
        self._gds_dark_rb  = QRadioButton("Dark-field")
        self._gds_light_rb = QRadioButton("Light-field")
        self._gds_dark_rb.setChecked(True)
        self._gds_dark_rb.setToolTip(
            "Dark-field: drawn polygons = clear openings, the rest chrome\n"
            "For files drawn as the openings (UCSB TCR plates: drawn = clear)")
        self._gds_light_rb.setToolTip(
            "Light-field: drawn polygons = chrome, the rest clear\n"
            "For files drawn as the chrome (e.g. generate_test_gds.py)")
        pol_bg = QButtonGroup(self)
        pol_bg.addButton(self._gds_dark_rb)
        pol_bg.addButton(self._gds_light_rb)
        gds_pol_row.addWidget(self._gds_dark_rb)
        gds_pol_row.addWidget(self._gds_light_rb)
        gds_lay.addLayout(gds_pol_row)
        self._gds_dark_rb.toggled.connect(self._schedule)

        # Crop mode
        gds_lay.addWidget(QLabel("Crop window:"))
        gds_crop_row = QHBoxLayout()
        gds_crop_row.setContentsMargins(0, 0, 0, 0)
        self._gds_fixed_rb  = QRadioButton(f"Fixed  ({sim.CELL_UM:.1f} µm)")
        self._gds_custom_rb = QRadioButton("Custom")
        self._gds_fixed_rb.setChecked(True)
        self._gds_fixed_rb.setToolTip(
            f"Crop a {sim.CELL_UM:.1f}×{sim.CELL_UM:.1f} µm window.\n"
            f"Pixel scale = {sim.PIXEL_UM*1000:.0f} nm/px — fully calibrated.")
        self._gds_custom_rb.setToolTip(
            "Enter any window width.  Pattern is rescaled to fit the\n"
            "simulation cell; effective nm/px is shown below.")
        crop_bg = QButtonGroup(self)
        crop_bg.addButton(self._gds_fixed_rb)
        crop_bg.addButton(self._gds_custom_rb)
        gds_crop_row.addWidget(self._gds_fixed_rb)
        gds_crop_row.addWidget(self._gds_custom_rb)
        gds_lay.addLayout(gds_crop_row)
        self._gds_fixed_rb.toggled.connect(self._on_gds_crop_mode)

        # Crop coordinates
        gds_coord_form = _form(gds_lay)
        self._gds_cx = _dspin(-1e6, 1e6, 0.0, decimals=3, suffix=" µm", step=1.0)
        self._gds_cy = _dspin(-1e6, 1e6, 0.0, decimals=3, suffix=" µm", step=1.0)
        self._gds_win = _dspin(0.1, 1e5, sim.CELL_UM, decimals=2, suffix=" µm", step=1.0)
        self._gds_cx.setToolTip("Crop centre X in GDS coordinates (µm)")
        self._gds_cy.setToolTip("Crop centre Y in GDS coordinates (µm)")
        self._gds_win.setToolTip("Custom window width (µm).  Pattern is rescaled to fit.")
        gds_coord_form.addRow("Centre X:", self._gds_cx)
        gds_coord_form.addRow("Centre Y:", self._gds_cy)
        self._gds_win_row_lbl = QLabel("Window:")
        gds_coord_form.addRow(self._gds_win_row_lbl, self._gds_win)
        for w in (self._gds_cx, self._gds_cy, self._gds_win):
            w.valueChanged.connect(self._schedule)

        # Scale readout + crop-preview button
        self._gds_scale_lbl = QLabel()
        self._gds_scale_lbl.setStyleSheet("color:#88CCFF;font-size:9px;")
        self._gds_scale_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gds_lay.addWidget(self._gds_scale_lbl)

        gds_preview_btn = QPushButton("Set Crop Centre from Preview…")
        gds_preview_btn.setFixedHeight(26)
        gds_preview_btn.setToolTip(
            "Opens a full-cell preview.\n"
            "Click anywhere on the image to set the crop centre.")
        gds_preview_btn.clicked.connect(self._show_gds_crop_dialog)
        gds_lay.addWidget(gds_preview_btn)

        mask_lay.addWidget(self._gds_widget)
        ctrl_lay.addWidget(mask_grp)

        # initial visibility
        self._update_mask_subwidgets()

        # ── Profile Cut Row ───────────────────────────────────────────────────
        prof_grp, prof_lay = _grp("Profile Cut Row")
        prof_row_h = QHBoxLayout()
        prof_row_h.setContentsMargins(0, 0, 0, 0)
        prof_row_h.setSpacing(6)
        top_lbl = QLabel("Top\n(0)")
        top_lbl.setStyleSheet("color: #888888; font-size: 9px;")
        top_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prof_row_h.addWidget(top_lbl)
        self._profile_row_slider = QSlider(Qt.Orientation.Horizontal)
        self._profile_row_slider.setRange(0, sim.CELL_PX - 1)
        self._profile_row_slider.setValue(sim.CELL_PX // 4)
        self._profile_row_slider.setToolTip(
            "Horizontal y-row for the profile cross-section.\n"
            f"0 = top edge,  {sim.CELL_PX - 1} = bottom edge.\n"
            "Drag to move the red line; click a cell to snap here.")
        prof_row_h.addWidget(self._profile_row_slider, 1)
        bot_lbl = QLabel(f"Bot\n({sim.CELL_PX - 1})")
        bot_lbl.setStyleSheet("color: #888888; font-size: 9px;")
        bot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prof_row_h.addWidget(bot_lbl)
        prof_lay.addLayout(prof_row_h)
        self._profile_row_lbl = QLabel()
        self._profile_row_lbl.setStyleSheet(
            "color: #88CCFF; font-size: 10px; padding: 1px 0;")
        self._profile_row_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prof_lay.addWidget(self._profile_row_lbl)
        self._profile_row_slider.valueChanged.connect(self._on_profile_row_change)
        ctrl_lay.addWidget(prof_grp)

        # ── 2. Aligner / Optics ───────────────────────────────────────────────
        opt_grp, opt_lay = _grp("Aligner / Optics")
        opt_form = _form(opt_lay)

        self._wl_combo = QComboBox()
        self._wl_combo.addItems(list(sim.WAVELENGTHS.keys()))
        opt_form.addRow("Wavelength:", self._wl_combo)

        self._gap_spin = _dspin(0.0, 200.0, sim.DEFAULT_GAP_UM,
                                decimals=1, suffix=" µm", step=0.5)
        self._gap_spin.setToolTip(
            "Mask-to-wafer gap (µm). MJB3 soft contact: 1–5 µm.\n"
            "Sets PSF via Fresnel diffraction: σ = ½√(λ·gap)")
        opt_form.addRow("Gap:", self._gap_spin)

        self._eth_spin = _dspin(5.0, 500.0, sim.DEFAULT_E_TH,
                                decimals=0, suffix=" mJ/cm²", step=5.0)
        self._eth_spin.setToolTip(
            "Dose-to-clear E_th (mJ/cm²).\n"
            "AZ P4110 ~1 µm film: 55–80 mJ/cm².\n"
            "Tuning knob: lower → easier to clear at nominal dose.")
        opt_form.addRow("E_th:", self._eth_spin)

        self._sharpness_spin = _dspin(3.0, 30.0, sim.RESIST_SHARPNESS,
                                      decimals=1, step=1.0)
        self._sharpness_spin.setToolTip(
            "Resist sigmoid contrast γ.\n"
            "Low (3–8): soft edges, CD loss visible.\n"
            "High (15–25): sharp hard threshold.")
        opt_form.addRow("Contrast γ:", self._sharpness_spin)
        opt_lay.addWidget(_note("γ: low = soft edges  ·  high = hard threshold"))

        # Standing wave (substrate reflectance)
        sw_row = QHBoxLayout()
        sw_row.setContentsMargins(0, 4, 0, 0)
        self._sw_chk = QCheckBox("Standing waves  R =")
        self._sw_chk.setToolTip(
            "Sinusoidal intensity modulation from substrate reflectance.\n"
            "Period ≈ λ/(2n_resist) ≈ 110 nm at i-line.\n"
            "Strongest in the penumbra (aerial dose ≈ 0.5).")
        self._sw_R_spin = _dspin(0.0, 1.0, 0.30, decimals=2, suffix="", step=0.05)
        self._sw_R_spin.setFixedWidth(72)
        self._sw_R_spin.setEnabled(False)
        sw_row.addWidget(self._sw_chk)
        sw_row.addWidget(self._sw_R_spin)
        sw_row.addWidget(QLabel("(0–1)"))
        sw_row.addStretch()
        opt_lay.addLayout(sw_row)
        self._sw_chk.toggled.connect(
            lambda on: (self._sw_R_spin.setEnabled(on), self._schedule()))
        self._sw_R_spin.valueChanged.connect(self._schedule)

        self._res_lbl = QLabel()
        self._res_lbl.setStyleSheet(
            "color: #88CCFF; font-style: italic; font-size: 10px;")
        opt_lay.addWidget(self._res_lbl)

        opt_form2 = _form(opt_lay)
        self._lambda_spin = _dspin(0.10, 10.0, 1.0, decimals=2,
                                   suffix="×", step=0.05)
        self._lambda_spin.setToolTip(
            "Mask feature scale factor λ.\n"
            "λ < 1: shrinks all features (harder to print).\n"
            "λ > 1: enlarges all features (easier to print).")
        opt_form2.addRow("Mask λ:", self._lambda_spin)

        self._mfs_spin = _dspin(0.10, 20.0, 1.0, suffix=" µm")
        self._mfs_spin.setToolTip(
            "Reference minimum feature size (µm).\n"
            "Used only to choose which USAF groups are displayed.")
        opt_form2.addRow("USAF MFS:", self._mfs_spin)

        self._wl_combo.currentTextChanged.connect(self._on_optics_change)
        self._gap_spin.valueChanged.connect(self._on_optics_change)
        self._eth_spin.valueChanged.connect(self._schedule)
        self._sharpness_spin.valueChanged.connect(self._schedule)
        self._lambda_spin.valueChanged.connect(self._schedule)
        self._mfs_spin.valueChanged.connect(self._schedule)
        ctrl_lay.addWidget(opt_grp)

        # ── 3. Spectral Mix ───────────────────────────────────────────────────
        spec_grp, spec_lay = _grp("Spectral Mix  (Hg, 320–460 nm)")

        spec_lay.addWidget(QLabel("Dose sensor:"))
        self._sensor_bb_rb    = QRadioButton("Broadband  (320–460 nm)")
        self._sensor_iline_rb = QRadioButton("i-line only  (× correction)")
        self._sensor_bb_rb.setChecked(True)
        sensor_bg = QButtonGroup(self)
        sensor_bg.addButton(self._sensor_bb_rb)
        sensor_bg.addButton(self._sensor_iline_rb)
        spec_lay.addWidget(self._sensor_bb_rb)
        spec_lay.addWidget(self._sensor_iline_rb)

        spec_lay.addWidget(QLabel("i / g balance  (h-line fixed at 22%):"))
        ig_row = QHBoxLayout()
        ig_row.setContentsMargins(0, 0, 0, 0)
        ig_row.setSpacing(6)
        g_lbl = QLabel("g")
        g_lbl.setStyleSheet("color: #FFAAAA; font-weight: bold;")
        ig_row.addWidget(g_lbl)
        self._ig_slider = QSlider(Qt.Orientation.Horizontal)
        self._ig_slider.setRange(0, 100)
        self._ig_slider.setValue(int(sim.HG_DEFAULT_SLIDER * 100))
        ig_row.addWidget(self._ig_slider, 1)
        i_lbl = QLabel("i")
        i_lbl.setStyleSheet("color: #66AAFF; font-weight: bold;")
        ig_row.addWidget(i_lbl)
        spec_lay.addLayout(ig_row)

        self._spec_mix_lbl = QLabel()
        self._spec_mix_lbl.setStyleSheet(
            "color: #88CCFF; font-size: 11px; padding: 2px 0;")
        self._spec_mix_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spec_lay.addWidget(self._spec_mix_lbl)

        self._spec_dose_lbl = QLabel()
        self._spec_dose_lbl.setStyleSheet(
            "color: #888888; font-size: 10px;")
        self._spec_dose_lbl.setWordWrap(True)
        spec_lay.addWidget(self._spec_dose_lbl)

        spec_form = _form(spec_lay)
        self._dnq_combo = QComboBox()
        self._dnq_combo.addItems(
            ["DNQ-weighted  (AZ P4110)", "Flat  (equal sensitivity)"])
        self._dnq_combo.setToolTip(
            "DNQ-weighted: each spectral line is multiplied by its molar\n"
            "extinction coefficient (i > h >> g for AZ P4110).\n"
            "Flat: all lines contribute equally per mJ/cm².")
        spec_form.addRow("Sensitivity:", self._dnq_combo)

        self._split_btn = QPushButton("Split by λ  —  off")
        self._split_btn.setCheckable(True)
        self._split_btn.setFixedHeight(30)
        self._split_btn.setToolTip(
            "When on, adds three columns showing what the pattern looks\n"
            "like if only i-line, h-line, or g-line illuminates the resist.")
        spec_lay.addWidget(self._split_btn)

        self._sensor_bb_rb.toggled.connect(self._on_spectral_change)
        self._ig_slider.valueChanged.connect(self._on_spectral_change)
        self._dnq_combo.currentTextChanged.connect(self._on_spectral_change)
        self._split_btn.toggled.connect(self._on_split_toggle)
        ctrl_lay.addWidget(spec_grp)

        # ── 4. UV Dose axis ───────────────────────────────────────────────────
        dose_grp, dose_lay = _grp("UV Dose  (mJ/cm²)")
        dose_form = _form(dose_lay)
        self._dose_min   = _ispin(10, 2000,  30, suffix=" mJ/cm²")
        self._dose_max   = _ispin(10, 2000, 150, suffix=" mJ/cm²")
        self._dose_steps = _ispin(2,     8,   4)
        self._dose_nom   = _ispin(10, 2000,  90, suffix=" mJ/cm²")
        for row_lbl, w in [("Min:",     self._dose_min),
                            ("Max:",     self._dose_max),
                            ("Steps:",   self._dose_steps),
                            ("Nominal:", self._dose_nom)]:
            dose_form.addRow(row_lbl, w)
            w.valueChanged.connect(self._schedule)
        ctrl_lay.addWidget(dose_grp)

        # ── 5. Develop axis ───────────────────────────────────────────────────
        dev_grp, dev_lay = _grp("Development Time  (s)")
        dev_form = _form(dev_lay)
        self._dev_min   = _ispin(5, 600, 20, suffix=" s")
        self._dev_max   = _ispin(5, 600, 90, suffix=" s")
        self._dev_steps = _ispin(2,   8,  4)
        self._dev_nom   = _ispin(5, 600, 60, suffix=" s")
        for row_lbl, w in [("Min:",     self._dev_min),
                            ("Max:",     self._dev_max),
                            ("Steps:",   self._dev_steps),
                            ("Nominal:", self._dev_nom)]:
            dev_form.addRow(row_lbl, w)
            w.valueChanged.connect(self._schedule)
        ctrl_lay.addWidget(dev_grp)

        # ── 6a. Bake Conditions ───────────────────────────────────────────────
        bake_grp, bake_lay = _grp("Bake Conditions")
        bake_form = _form(bake_lay)

        # Soft bake
        bake_lay.addWidget(QLabel("Soft bake (pre-exposure):"))
        self._sb_T = _dspin(70.0, 130.0, sim.NOMINAL_SOFT_BAKE_T,
                            decimals=0, suffix=" °C", step=5.0)
        self._sb_t = _dspin(20.0, 180.0, sim.NOMINAL_SOFT_BAKE_t,
                            decimals=0, suffix=" s",  step=10.0)
        self._sb_T.setToolTip("Soft-bake temperature (AZ P4110 nominal: 95 °C).\n"
                               "Over-bake raises E_th and reduces γ via DNQ decomposition.\n"
                               "Under-bake raises scumming and swells the resist film.")
        self._sb_t.setToolTip("Soft-bake duration (nominal: 60 s).")
        bake_form.addRow("Temperature:", self._sb_T)
        bake_form.addRow("Duration:", self._sb_t)
        for w in (self._sb_T, self._sb_t):
            w.valueChanged.connect(self._schedule)

        # Bake sweep mode (replaces dose axis with soft-bake T)
        sweep_row = QHBoxLayout()
        sweep_row.setContentsMargins(0, 2, 0, 0)
        self._bake_sweep_chk = QCheckBox("Sweep bake T  (replaces dose axis)")
        self._bake_sweep_chk.setToolTip(
            "When checked, matrix columns show soft-bake temperatures\n"
            "instead of dose values.  Dose is fixed at nominal.")
        sweep_row.addWidget(self._bake_sweep_chk)
        bake_lay.addLayout(sweep_row)

        # Bake sweep range controls (visible only when sweep is on)
        self._bake_sweep_widget = QWidget()
        bsw_form = _form(QVBoxLayout(self._bake_sweep_widget))
        self._bsw_min   = _dspin(70.0, 130.0, 75.0,  decimals=0, suffix=" °C", step=5.0)
        self._bsw_max   = _dspin(70.0, 130.0, 120.0, decimals=0, suffix=" °C", step=5.0)
        self._bsw_steps = _ispin(2, 10, 5)
        bsw_form.addRow("T min:", self._bsw_min)
        bsw_form.addRow("T max:", self._bsw_max)
        bsw_form.addRow("Steps:", self._bsw_steps)
        for w in (self._bsw_min, self._bsw_max, self._bsw_steps):
            w.valueChanged.connect(self._schedule)
        self._bake_sweep_widget.setVisible(False)
        bake_lay.addWidget(self._bake_sweep_widget)
        self._bake_sweep_chk.toggled.connect(self._on_bake_sweep_toggle)

        # PEB
        bake_lay.addWidget(QLabel("Post-exposure bake (PEB):"))
        peb_row = QHBoxLayout()
        peb_row.setContentsMargins(0, 0, 0, 0)
        self._peb_chk = QCheckBox("Enable PEB")
        self._peb_chk.setToolTip("For DNQ/Novolak resists PEB has a minor effect.\n"
                                  "It adds a small lateral diffusion blur (ICA acid).")
        peb_row.addWidget(self._peb_chk)
        bake_lay.addLayout(peb_row)
        self._peb_widget = QWidget()
        peb_form = _form(QVBoxLayout(self._peb_widget))
        self._peb_T = _dspin(70.0, 130.0, 95.0, decimals=0, suffix=" °C", step=5.0)
        self._peb_t = _dspin(10.0, 180.0, 60.0, decimals=0, suffix=" s",  step=10.0)
        peb_form.addRow("Temperature:", self._peb_T)
        peb_form.addRow("Duration:", self._peb_t)
        for w in (self._peb_T, self._peb_t):
            w.valueChanged.connect(self._schedule)
        self._peb_widget.setVisible(False)
        bake_lay.addWidget(self._peb_widget)
        self._peb_chk.toggled.connect(
            lambda on: (self._peb_widget.setVisible(on), self._schedule()))

        # Hard bake
        bake_lay.addWidget(QLabel("Hard bake (post-develop):"))
        hb_row = QHBoxLayout()
        hb_row.setContentsMargins(0, 0, 0, 0)
        self._hb_chk = QCheckBox("Enable hard bake")
        self._hb_chk.setToolTip("Models resist reflow (edge rounding) and\n"
                                  "shrinkage above ~110 °C.")
        hb_row.addWidget(self._hb_chk)
        bake_lay.addLayout(hb_row)
        self._hb_widget = QWidget()
        hb_form = _form(QVBoxLayout(self._hb_widget))
        self._hb_T = _dspin(100.0, 200.0, 130.0, decimals=0, suffix=" °C", step=5.0)
        self._hb_t = _dspin(1.0,   120.0,  30.0, decimals=0, suffix=" min", step=5.0)
        hb_form.addRow("Temperature:", self._hb_T)
        hb_form.addRow("Duration:", self._hb_t)
        for w in (self._hb_T, self._hb_t):
            w.valueChanged.connect(self._schedule)
        self._hb_widget.setVisible(False)
        bake_lay.addWidget(self._hb_widget)
        self._hb_chk.toggled.connect(
            lambda on: (self._hb_widget.setVisible(on), self._schedule()))

        ctrl_lay.addWidget(bake_grp)

        # ── 6b. Defect Overlays ───────────────────────────────────────────────
        defect_grp, defect_lay = _grp("Defect Overlays")

        defect_hmds_row = QHBoxLayout()
        defect_hmds_row.setContentsMargins(0, 0, 0, 0)
        self._hmds_chk = QCheckBox("HMDS ammonia bubbles")
        self._hmds_chk.setToolTip(
            "Superimpose random circular void defects caused by NH₃\n"
            "outgassing from over-primed HMDS at the resist-substrate interface.")
        defect_hmds_row.addWidget(self._hmds_chk)
        defect_lay.addLayout(defect_hmds_row)

        self._hmds_widget = QWidget()
        hmds_inner = QVBoxLayout(self._hmds_widget)
        hmds_inner.setContentsMargins(12, 2, 0, 2)
        hmds_inner.setSpacing(3)
        hmds_form = _form(hmds_inner)

        # Void type
        hmds_type_row = QHBoxLayout()
        hmds_type_row.setContentsMargins(0, 0, 0, 0)
        self._hmds_full_rb    = QRadioButton("Full void")
        self._hmds_partial_rb = QRadioButton("Partial blister")
        self._hmds_full_rb.setChecked(True)
        self._hmds_full_rb.setToolTip("Resist completely absent inside bubble area.")
        self._hmds_partial_rb.setToolTip("Gaussian depression — resist thinned but not cleared.")
        hmds_type_bg = QButtonGroup(self)
        hmds_type_bg.addButton(self._hmds_full_rb)
        hmds_type_bg.addButton(self._hmds_partial_rb)
        hmds_type_row.addWidget(self._hmds_full_rb)
        hmds_type_row.addWidget(self._hmds_partial_rb)
        hmds_inner.addLayout(hmds_type_row)
        self._hmds_full_rb.toggled.connect(self._schedule)

        # Bubble parameters
        self._hmds_density = _dspin(0.0001, 1.0, 0.005, decimals=4,
                                     suffix=" /µm²", step=0.005)
        self._hmds_radius  = _dspin(0.05, 5.0, 0.8, decimals=2,
                                     suffix=" µm", step=0.1)
        self._hmds_spread  = _dspin(0.0, 2.0, 0.5, decimals=2, step=0.1)
        self._hmds_density.setToolTip(
            "Expected bubbles per µm² (Poisson rate).\n"
            "Typical: 0.001–0.02 /µm²  for mild HMDS over-prime.")
        self._hmds_radius.setToolTip("Mean bubble radius (µm), lognormal distribution.")
        self._hmds_spread.setToolTip("Lognormal σ of radius: 0 = uniform size, 1 = wide spread.")
        hmds_form.addRow("Density:", self._hmds_density)
        hmds_form.addRow("Mean radius:", self._hmds_radius)
        hmds_form.addRow("Radius spread σ:", self._hmds_spread)
        for w in (self._hmds_density, self._hmds_radius, self._hmds_spread):
            w.valueChanged.connect(self._schedule)

        self._hmds_widget.setVisible(False)
        defect_lay.addWidget(self._hmds_widget)
        self._hmds_chk.toggled.connect(
            lambda on: (self._hmds_widget.setVisible(on), self._schedule()))

        ctrl_lay.addWidget(defect_grp)

        # ── 6. Render style ───────────────────────────────────────────────────
        style_grp, style_lay = _grp("Render Style")
        self._style_combo = QComboBox()
        self._style_combo.addItems(list(sim.RENDERERS.keys()))
        self._style_combo.currentTextChanged.connect(self._schedule)
        style_lay.addWidget(self._style_combo)
        ctrl_lay.addWidget(style_grp)

        # ── 7. Action buttons ─────────────────────────────────────────────────
        btn_grp, btn_lay = _grp("")
        btn_grp.setFlat(True)

        gen_btn = QPushButton("Generate Now")
        gen_btn.setFixedHeight(38)
        gen_btn.setFont(QFont("", 10, QFont.Weight.Bold))
        gen_btn.clicked.connect(self._render)
        btn_lay.addWidget(gen_btn)

        self._mode_btn = QPushButton()
        self._mode_btn.setFixedHeight(32)
        self._mode_btn.setFont(QFont("", 9, QFont.Weight.Bold))
        self._mode_btn.clicked.connect(self._toggle_mode)
        self._refresh_mode_btn()
        btn_lay.addWidget(self._mode_btn)

        save_btn = QPushButton("Save PNG…")
        save_btn.setFixedHeight(30)
        save_btn.clicked.connect(self._save_png)
        btn_lay.addWidget(save_btn)

        csv_btn = QPushButton("Export CD Table CSV…")
        csv_btn.setFixedHeight(30)
        csv_btn.clicked.connect(self._export_cd_csv)
        btn_lay.addWidget(csv_btn)

        report_btn = QPushButton("Generate Lab Report PDF…")
        report_btn.setFixedHeight(30)
        report_btn.clicked.connect(self._generate_report)
        btn_lay.addWidget(report_btn)

        ctrl_lay.addWidget(btn_grp)
        ctrl_lay.addStretch()

        credit_lbl = QLabel(
            f"Designed by Prashant Srinivasan  2026 — v{VERSION}")
        credit_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        credit_lbl.setStyleSheet(
            "color: #44CC66; font-size: 10px; "
            "padding: 4px 0 2px 0; font-style: italic;")
        ctrl_lay.addWidget(credit_lbl)

        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._status.showMessage("Ready.")

        # ── Help menu ─────────────────────────────────────────────────────────
        help_menu = self.menuBar().addMenu("&Help")
        theory_act = QAction("Theory && Legends…", self)
        theory_act.setShortcut("F1")
        theory_act.triggered.connect(self._show_help)
        help_menu.addAction(theory_act)
        help_menu.addSeparator()
        about_act = QAction("About", self)
        about_act.triggered.connect(self._show_about)
        help_menu.addAction(about_act)

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _schedule(self, *_):
        self._debounce.start()

    def _on_optics_change(self, *_):
        self._update_res_label()
        self._schedule()

    def _on_mask_type_change(self, *_):
        self._update_mask_subwidgets()
        self._update_profile_row_default()
        self._schedule()

    def _update_mask_subwidgets(self):
        self._sq_widget.setVisible(self._rb_squares.isChecked())
        self._gds_widget.setVisible(self._rb_gds.isChecked())

    def _on_bake_sweep_toggle(self, on: bool):
        self._bake_sweep_widget.setVisible(on)
        self._schedule()

    def _update_profile_row_default(self):
        if self._rb_squares.isChecked():
            n = self._sq_n.value()
            default = sim.CELL_PX // (2 * n)
        elif self._rb_usaf.isChecked():
            default = sim.CELL_PX // 4
        else:
            default = sim.CELL_PX // 4
        self._profile_row_slider.blockSignals(True)
        self._profile_row_slider.setValue(default)
        self._profile_row_slider.blockSignals(False)
        self._on_profile_row_change()

    # ── GDS slots ─────────────────────────────────────────────────────────────

    def _on_gds_browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open GDS / OASIS file", "",
            "Layout files (*.gds *.gds2 *.oas *.oasis);;All files (*)")
        if not path:
            return
        self._status.showMessage("Loading layout…")
        QApplication.processEvents()
        try:
            self._gds_info = mask_gds.load_layout(path)
        except Exception as exc:
            self._status.showMessage(f"Load error: {exc}")
            return
        fi = mask_gds.get_file_info(path)
        short = path if len(path) < 46 else "…" + path[-43:]
        self._gds_path_lbl.setText(
            f"{short}\n{fi['format']}  ·  {fi['size_mb']:.2f} MB")
        self._gds_cell_combo.blockSignals(True)
        self._gds_cell_combo.clear()
        self._gds_cell_combo.addItems(self._gds_info.cells)
        self._gds_cell_combo.blockSignals(False)
        self._on_gds_cell_change()
        self._status.showMessage(
            f"{fi['format']} loaded — {len(self._gds_info.cells)} cells"
            + ("  ·  Click Stats for compression ratio"
               if fi['format'] == "OASIS" else ""))

    def _on_gds_stats(self):
        """Compute and display file stats (OAS compression ratio on demand)."""
        if self._gds_info is None:
            self._status.showMessage("No layout loaded.")
            return
        fi = mask_gds.get_file_info(self._gds_info.path)
        lines = [f"File: {self._gds_info.path}",
                 f"Format: {fi['format']}",
                 f"Size: {fi['size_mb']:.3f} MB ({fi['size_bytes']:,} bytes)",
                 f"Cells: {len(self._gds_info.cells)}"]
        if fi['format'] == "OASIS":
            self._status.showMessage("Computing GDS equivalent size…")
            QApplication.processEvents()
            try:
                gds_mb = mask_gds.compute_gds_equivalent(self._gds_info)
                ratio  = gds_mb / fi['size_mb'] if fi['size_mb'] > 0 else 0
                lines += [f"Equivalent GDSII size: {gds_mb:.2f} MB",
                          f"OASIS compression ratio: {ratio:.1f}×"]
            except Exception as exc:
                lines.append(f"(GDS estimate failed: {exc})")
        msg = "\n".join(lines)
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(self, "Layout Statistics", msg)
        self._status.showMessage("Ready.")

    def _on_gds_cell_change(self, *_):
        if self._gds_info is None:
            return
        cell = self._gds_cell_combo.currentText()
        if not cell:
            return
        layers = self._gds_info.layers.get(cell, [])
        self._gds_layer_combo.blockSignals(True)
        self._gds_layer_combo.clear()
        for lyr, dt in layers:
            self._gds_layer_combo.addItem(
                mask_gds.layer_label(lyr, dt), userData=(lyr, dt))
        self._gds_layer_combo.blockSignals(False)
        # Set crop centre to cell bounding-box centre
        cx, cy = mask_gds.cell_center(self._gds_info, cell)
        self._gds_cx.blockSignals(True); self._gds_cy.blockSignals(True)
        self._gds_cx.setValue(cx); self._gds_cy.setValue(cy)
        self._gds_cx.blockSignals(False); self._gds_cy.blockSignals(False)
        self._update_gds_scale_lbl()
        self._schedule()

    def _on_gds_layer_change(self, *_):
        self._update_gds_scale_lbl()
        self._schedule()

    def _on_gds_crop_mode(self, *_):
        custom = self._gds_custom_rb.isChecked()
        self._gds_win.setVisible(custom)
        self._gds_win_row_lbl.setVisible(custom)
        self._update_gds_scale_lbl()
        self._schedule()

    def _update_gds_scale_lbl(self):
        from mask_gds import _SUPERSAMPLE as _SS
        if self._gds_fixed_rb.isChecked():
            nm_px = sim.PIXEL_UM * 1000
            self._gds_scale_lbl.setStyleSheet("color:#88CCFF;font-size:9px;")
            self._gds_scale_lbl.setText(
                f"Scale: {nm_px:.0f} nm/px  ·  min feature ~{nm_px/_SS:.0f} nm  (calibrated)")
        else:
            win   = self._gds_win.value()
            nm_px = win / sim.CELL_PX * 1000
            min_f = nm_px / _SS
            if min_f > 200:
                # Features below 4× the supersampled pixel will appear as faint
                # partial-coverage pixels and may not render at full contrast.
                self._gds_scale_lbl.setStyleSheet("color:#FF8844;font-size:9px;")
                self._gds_scale_lbl.setText(
                    f"Scale: {nm_px:.0f} nm/px  ·  min feature ~{min_f:.0f} nm  "
                    f"— reduce window for small features")
            else:
                self._gds_scale_lbl.setStyleSheet("color:#88CCFF;font-size:9px;")
                self._gds_scale_lbl.setText(
                    f"Scale: {nm_px:.0f} nm/px  ·  min feature ~{min_f:.0f} nm  "
                    f"(custom — PSF uncalibrated)")

    def _gds_layer_key(self):
        """Return (layer, datatype) from the layer combo, or None."""
        idx = self._gds_layer_combo.currentIndex()
        if idx < 0:
            return None
        return self._gds_layer_combo.itemData(idx)

    def _show_gds_crop_dialog(self):
        """
        Interactive crop preview dialog.

        Toolbar modes
        -------------
        🔍 Zoom  — drag a box to zoom in; scroll wheel zooms;
                   double-click zooms out one level; ⌂ resets to full view.
        ✂ Crop   — drag a *square* box to set both the crop centre and
                   window size; or click a point to move the centre.

        The red rectangle always shows the current crop window.
        """
        if self._gds_info is None:
            self._status.showMessage("Load a layout file first.")
            return
        cell = self._gds_cell_combo.currentText()
        lk   = self._gds_layer_key()
        if not cell or lk is None:
            return

        info = self._gds_info
        x0b, y0b, x1b, y1b = info.bbox[cell]
        full_cx = (x0b + x1b) / 2
        full_cy = (y0b + y1b) / 2
        full_w  = max(x1b - x0b, y1b - y0b) * 1.08

        # Pre-fetch polygons once — used by both the info bar and the renderer
        polys_data   = info.lib[cell].get_polygons(layer=lk[0], datatype=lk[1])
        n_polys      = len(polys_data)
        VECTOR_LIMIT = 300_000

        init_cx  = self._gds_cx.value()
        init_cy  = self._gds_cy.value()
        init_win = (sim.CELL_UM if self._gds_fixed_rb.isChecked()
                    else self._gds_win.value())

        # ── Dialog skeleton ───────────────────────────────────────────────────
        dlg = QDialog(self)
        dlg.setWindowTitle(f"GDS Crop Preview — {cell}")
        dlg.setWindowFlags(dlg.windowFlags() |
                           Qt.WindowType.WindowMaximizeButtonHint)
        dlg.resize(720, 800)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        # Info bar
        fi = mask_gds.get_file_info(info.path)
        info_lbl = QLabel(
            f"<b>{cell}</b>  ·  {fi['format']}  {fi['size_mb']:.2f} MB  "
            f"|  Bbox: ({x0b:.2f}, {y0b:.2f}) → ({x1b:.2f}, {y1b:.2f}) µm  "
            f"|  {n_polys:,} polygons")
        info_lbl.setWordWrap(True)
        lay.addWidget(info_lbl)

        # Toolbar row
        tool_row = QHBoxLayout()
        tool_row.setSpacing(4)
        zoom_btn  = QPushButton("🔍  Zoom")
        crop_btn  = QPushButton("✂  Crop")
        reset_btn = QPushButton("⌂  Reset")
        for b in (zoom_btn, crop_btn, reset_btn):
            b.setFixedHeight(28)
        zoom_btn.setCheckable(True)
        crop_btn.setCheckable(True)
        zoom_btn.setChecked(True)
        zoom_btn.setToolTip("Drag to zoom in · Scroll wheel · Double-click to zoom out")
        crop_btn.setToolTip("Drag a square to set the crop window · Click to move centre")
        reset_btn.setToolTip("Reset to full-cell view")
        close_chk = QCheckBox("Close on crop")
        close_chk.setToolTip("Auto-close the dialog after a crop drag is released")
        tool_row.addWidget(zoom_btn)
        tool_row.addWidget(crop_btn)
        tool_row.addSpacing(8)
        tool_row.addWidget(reset_btn)
        tool_row.addStretch()
        tool_row.addWidget(close_chk)
        lay.addLayout(tool_row)

        # ── Preview rendering ─────────────────────────────────────────────────
        # Default: render polygons as matplotlib vector patches.
        # Resolution-independent — no pixelation at any zoom level.
        # Falls back to a high-res raster only when polygon count is very large.
        from matplotlib.collections import PatchCollection
        from matplotlib.patches import Polygon as MplPoly

        self._status.showMessage("Rendering preview…")
        QApplication.processEvents()

        # Figure
        pfig = Figure(figsize=(6.8, 6.8), facecolor="#111")
        pfig.patch.set_facecolor("#111")
        pax = pfig.add_subplot(111)
        pfig.subplots_adjust(left=0.10, right=0.98, top=0.95, bottom=0.08)
        pax.set_facecolor("#000000")

        hw = full_w / 2

        if n_polys <= VECTOR_LIMIT:
            # Vector path — matplotlib renders at screen resolution with AA
            if polys_data:
                patches = [MplPoly(p.points, closed=True) for p in polys_data]
                pax.add_collection(
                    PatchCollection(patches,
                                    facecolor="#CCCCCC", edgecolor="none",
                                    zorder=2))
            pax.set_xlim(full_cx - hw, full_cx + hw)
            pax.set_ylim(full_cy - hw, full_cy + hw)
            pax.set_aspect("equal")
            render_note = f"vector · {n_polys:,} polygons"
        else:
            # Raster fallback for extremely large files
            prev = mask_gds.preview_raster(info, cell, lk[0], lk[1], 4096)
            extent = [full_cx - hw, full_cx + hw,
                      full_cy - hw, full_cy + hw]
            pax.imshow(prev, cmap="gray", vmin=0, vmax=1,
                       interpolation="bilinear", aspect="equal",
                       extent=extent, origin="upper")
            render_note = f"raster 4096 px · {n_polys:,} polygons"

        pax.set_xlabel("X (µm)", color="white", fontsize=10)
        pax.set_ylabel("Y (µm)", color="white", fontsize=10)
        pax.tick_params(colors="white", labelsize=9)

        from matplotlib.patches import Rectangle as MplRect
        # Crop-window rectangle (always visible, red)
        _crop_p = MplRect(
            (init_cx - init_win / 2, init_cy - init_win / 2),
            init_win, init_win,
            linewidth=1.6, edgecolor="#FF4444", facecolor="none",
            zorder=6, linestyle="-")
        pax.add_patch(_crop_p)
        _cross_h = pax.axhline(init_cy, color="#FF4444", lw=0.8, alpha=0.7, zorder=5)
        _cross_v = pax.axvline(init_cx, color="#FF4444", lw=0.8, alpha=0.7, zorder=5)

        # Rubber-band rectangle (shown only while dragging)
        _drag_p = MplRect(
            (0, 0), 0, 0,
            linewidth=1.2, edgecolor="#44AAFF", facecolor="#44AAFF",
            alpha=0.15, zorder=7, linestyle="--", visible=False)
        pax.add_patch(_drag_p)

        pax.set_title("🔍 Zoom mode  ·  drag to zoom,  scroll to zoom,  dbl-click to undo",
                      color="#88CCFF", fontsize=9, pad=4)

        pcanvas = FigureCanvas(pfig)
        pcanvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Expanding)
        lay.addWidget(pcanvas)

        # Status label below canvas
        coord_lbl = QLabel()
        coord_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        coord_lbl.setStyleSheet("color:#88CCFF; font-size:11px;")
        lay.addWidget(coord_lbl)

        # Footer
        foot_row = QHBoxLayout()
        save_oas_btn = QPushButton("Save crop as OAS + PNG…")
        save_oas_btn.setFixedHeight(28)
        ok_btn     = QPushButton("OK")
        cancel_btn = QPushButton("Cancel")
        ok_btn.setFixedWidth(70); cancel_btn.setFixedWidth(70)
        foot_row.addWidget(save_oas_btn)
        foot_row.addStretch()
        foot_row.addWidget(ok_btn)
        foot_row.addWidget(cancel_btn)
        lay.addLayout(foot_row)

        ok_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)

        # ── State ─────────────────────────────────────────────────────────────
        st = dict(
            mode="zoom",
            pressing=False,
            press_xy=None,
            zoom_stack=[],
            new_cx=init_cx,
            new_cy=init_cy,
            new_win=init_win,
        )
        full_xlim = pax.get_xlim()
        full_ylim = pax.get_ylim()

        # ── Helpers ───────────────────────────────────────────────────────────
        # _bg holds the rendered canvas pixels (minus the drag rect) so that
        # _on_motion can blit just the rubber-band without re-rendering polygons.
        _bg = [None]

        def _save_bg():
            """Synchronous draw then capture pixels as blit background."""
            _drag_p.set_visible(False)
            pcanvas.draw()
            _bg[0] = pcanvas.copy_from_bbox(pfig.bbox)

        def _refresh_crop():
            cx, cy, w = st["new_cx"], st["new_cy"], st["new_win"]
            _crop_p.set_bounds(cx - w / 2, cy - w / 2, w, w)
            _cross_h.set_ydata([cy, cy])
            _cross_v.set_xdata([cx, cx])
            nm_px = w / sim.CELL_PX * 1000
            coord_lbl.setText(
                f"Centre: ({cx:.3f}, {cy:.3f}) µm  ·  "
                f"Window: {w:.3f} µm  ·  Scale: {nm_px:.1f} nm/px")
            _save_bg()

        def _set_mode(m):
            st["mode"] = m
            zoom_btn.setChecked(m == "zoom")
            crop_btn.setChecked(m == "crop")
            if m == "zoom":
                pax.set_title(
                    "🔍 Zoom mode  ·  drag to zoom,  scroll,  dbl-click to undo",
                    color="#88CCFF", fontsize=9, pad=4)
                _drag_p.set_edgecolor("#44AAFF")
                _drag_p.set_facecolor("#44AAFF")
            else:
                pax.set_title(
                    "✂ Crop mode  ·  drag a square to set crop window  ·  "
                    "click a point to move centre",
                    color="#FFCC88", fontsize=9, pad=4)
                _drag_p.set_edgecolor("#FF8888")
                _drag_p.set_facecolor("#FF6644")
            _save_bg()

        def _reset_view():
            st["zoom_stack"].clear()
            pax.set_xlim(full_xlim)
            pax.set_ylim(full_ylim)
            _save_bg()

        _refresh_crop()

        # ── matplotlib event handlers ─────────────────────────────────────────
        def _on_press(event):
            if event.inaxes is not pax or event.xdata is None:
                return
            if event.dblclick:
                if st["zoom_stack"]:
                    xl, yl = st["zoom_stack"].pop()
                    pax.set_xlim(xl); pax.set_ylim(yl)
                else:
                    pax.set_xlim(full_xlim)
                    pax.set_ylim(full_ylim)
                _save_bg()
                return
            st["pressing"] = True
            st["press_xy"] = (event.xdata, event.ydata)

        def _on_motion(event):
            if (not st["pressing"] or event.inaxes is not pax
                    or event.xdata is None):
                return
            x0d, y0d = st["press_xy"]
            x1d, y1d = event.xdata, event.ydata
            if st["mode"] == "crop":
                # Enforce square: extend shorter axis to match the longer one
                size = max(abs(x1d - x0d), abs(y1d - y0d))
                sx = math.copysign(1, x1d - x0d) if x1d != x0d else 1.0
                sy = math.copysign(1, y1d - y0d) if y1d != y0d else 1.0
                x1d = x0d + size * sx
                y1d = y0d + size * sy
            xl = min(x0d, x1d); xh = max(x0d, x1d)
            yl = min(y0d, y1d); yh = max(y0d, y1d)
            _drag_p.set_bounds(xl, yl, xh - xl, yh - yl)
            _drag_p.set_visible(True)
            # Blit: restore polygon background, draw only the rubber-band rect.
            # This avoids re-rendering all GDS polygons on every mouse move.
            if _bg[0] is not None:
                pcanvas.restore_region(_bg[0])
                pax.draw_artist(_drag_p)
                pcanvas.blit(pfig.bbox)
            else:
                pcanvas.draw_idle()

        def _on_release(event):
            if not st["pressing"]:
                return
            st["pressing"] = False
            _drag_p.set_visible(False)

            if event.inaxes is not pax or event.xdata is None:
                # Restore clean background (no drag rect)
                if _bg[0] is not None:
                    pcanvas.restore_region(_bg[0])
                    pcanvas.blit(pfig.bbox)
                else:
                    pcanvas.draw_idle()
                return

            x0d, y0d = st["press_xy"]
            x1d, y1d = event.xdata, event.ydata
            dx, dy = abs(x1d - x0d), abs(y1d - y0d)
            # Treat micro-movements as a plain click
            threshold = full_w * 0.008
            is_click = max(dx, dy) < threshold

            if st["mode"] == "zoom":
                if is_click:
                    if _bg[0] is not None:
                        pcanvas.restore_region(_bg[0])
                        pcanvas.blit(pfig.bbox)
                    return
                st["zoom_stack"].append((pax.get_xlim(), pax.get_ylim()))
                pax.set_xlim(min(x0d, x1d), max(x0d, x1d))
                pax.set_ylim(min(y0d, y1d), max(y0d, y1d))
                _save_bg()
            else:  # crop
                if is_click:
                    st["new_cx"] = x1d
                    st["new_cy"] = y1d
                else:
                    # Apply same square constraint as during motion so that the
                    # committed centre matches the rubber-band that was shown.
                    size = max(dx, dy)
                    sx = math.copysign(1, x1d - x0d) if x1d != x0d else 1.0
                    sy = math.copysign(1, y1d - y0d) if y1d != y0d else 1.0
                    sq_x1d = x0d + size * sx
                    sq_y1d = y0d + size * sy
                    st["new_cx"] = (x0d + sq_x1d) / 2
                    st["new_cy"] = (y0d + sq_y1d) / 2
                    st["new_win"] = size
                _refresh_crop()
                if close_chk.isChecked():
                    dlg.accept()

        def _on_scroll(event):
            if event.inaxes is not pax or event.xdata is None:
                return
            factor = 0.75 if event.step > 0 else 1.33
            cx_e, cy_e = event.xdata, event.ydata
            pax.set_xlim([cx_e + (x - cx_e) * factor
                          for x in pax.get_xlim()])
            pax.set_ylim([cy_e + (y - cy_e) * factor
                          for y in pax.get_ylim()])
            _save_bg()

        pcanvas.mpl_connect("button_press_event",   _on_press)
        pcanvas.mpl_connect("motion_notify_event",  _on_motion)
        pcanvas.mpl_connect("button_release_event", _on_release)
        pcanvas.mpl_connect("scroll_event",         _on_scroll)

        # ── Qt button wiring ──────────────────────────────────────────────────
        zoom_btn.clicked.connect(lambda: _set_mode("zoom"))
        crop_btn.clicked.connect(lambda: _set_mode("crop"))
        reset_btn.clicked.connect(_reset_view)

        def _save_oas():
            out_oas, _ = QFileDialog.getSaveFileName(
                dlg, "Save crop as OAS + PNG", "",
                "OASIS (*.oas);;All files (*)")
            if not out_oas:
                return
            out_png = str(out_oas).rsplit(".", 1)[0] + ".png"
            pol = ("dark" if self._gds_dark_rb.isChecked() else "light")
            self._status.showMessage("Exporting OAS + PNG…")
            QApplication.processEvents()
            try:
                mask_gds.clip_and_export(
                    info, cell, lk[0], lk[1], pol,
                    st["new_cx"], st["new_cy"], st["new_win"],
                    out_oas, out_png)
                self._status.showMessage(
                    f"Saved: {out_oas}  +  {out_png}")
            except Exception as exc:
                self._status.showMessage(f"Export error: {exc}")

        save_oas_btn.clicked.connect(_save_oas)

        dlg.exec()

        if dlg.result() == QDialog.DialogCode.Accepted:
            self._gds_cx.setValue(st["new_cx"])
            self._gds_cy.setValue(st["new_cy"])
            if self._gds_custom_rb.isChecked():
                self._gds_win.setValue(st["new_win"])
            self._update_gds_scale_lbl()
            self._status.showMessage(
                f"Crop: ({st['new_cx']:.3f}, {st['new_cy']:.3f}) µm,"
                f"  window = {st['new_win']:.3f} µm")

    def _update_res_label(self):
        wl  = sim.WAVELENGTHS[self._wl_combo.currentText()]
        gap = self._gap_spin.value()
        r   = sim.resolution_limit_um(gap, wl)
        sig = sim.contact_psf_sigma_px(gap, wl) * sim.PIXEL_UM
        diff_um = sim.DIFFUSION_SIGMA_PX * sim.PIXEL_UM
        eff_um  = math.sqrt(sig**2 + diff_um**2)
        if gap <= 0:
            self._res_lbl.setText(
                f"PSF σ = 0 µm  +  diffusion {diff_um:.3f} µm  (ideal contact)"
            )
        else:
            self._res_lbl.setText(
                f"PSF σ_eff ≈ {eff_um:.3f} µm  |  R_lim ≈ {r:.3f} µm"
            )

    def _update_squares_visibility(self):   # kept for backward compat
        self._update_mask_subwidgets()

    def _on_spectral_change(self, *_):
        self._update_spectral_label()
        self._schedule()

    def _on_split_toggle(self, checked: bool):
        self._split_btn.setText(f"Split by λ  ({'on' if checked else 'off'})")
        self._schedule()

    def _update_spectral_label(self):
        ig    = self._ig_slider.value() / 100.0
        flat  = self._dnq_combo.currentIndex() == 1
        lines = sim.spectral_weights(ig, flat_sensitivity=flat)
        w_i, w_h, w_g = lines[0][1], lines[1][1], lines[2][1]
        self._spec_mix_lbl.setText(
            f"i: {w_i*100:.0f}%  h: {w_h*100:.0f}%  g: {w_g*100:.0f}%")

        nom_d = self._dose_nom.value() if hasattr(self, '_dose_nom') else sim.DEFAULT_NOMINAL_DOSE
        if self._sensor_bb_rb.isChecked():
            total = nom_d
        else:
            total = nom_d / max(w_i, 1e-3)
        self._spec_dose_lbl.setText(
            f"@ {nom_d} mJ/cm²: "
            f"i={total*w_i:.0f}  h={total*w_h:.0f}  g={total*w_g:.0f} mJ/cm²"
        )

    def _get_spectral_lines(self):
        """Return spectral_lines list (or None for monochromatic fallback)."""
        ig   = self._ig_slider.value() / 100.0
        flat = self._dnq_combo.currentIndex() == 1
        return sim.spectral_weights(ig, flat_sensitivity=flat)

    def _broadband_sensor(self) -> bool:
        return self._sensor_bb_rb.isChecked()

    def _toggle_mode(self):
        self._mode_idx = (self._mode_idx + 1) % len(MODES)
        preset = PRESETS[MODES[self._mode_idx]]
        # Apply physics preset to spinboxes so user can see and tweak the values
        self._sharpness_spin.blockSignals(True)
        self._sharpness_spin.setValue(preset["sharpness"])
        self._sharpness_spin.blockSignals(False)
        self._refresh_mode_btn()
        self._render()

    def _refresh_mode_btn(self):
        name = MODES[self._mode_idx]
        next_name = MODES[(self._mode_idx + 1) % len(MODES)]
        self._mode_btn.setText(f"Mode: {name}  →  {next_name}")
        colors = {
            "Realistic":           ("", ""),
            "Pedagogical — Lab":   ("#1A4D1A", "#CCFFCC"),
            "Pedagogical — Demo":  ("#4D1A1A", "#FFCCCC"),
        }
        bg, fg = colors.get(name, ("", ""))
        if bg:
            self._mode_btn.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; color: {fg}; }}"
            )
        else:
            self._mode_btn.setStyleSheet("")

    # ── Mask cache ────────────────────────────────────────────────────────────

    def _get_mask(self, mfs_um: float, scale: float) -> np.ndarray:
        if self._rb_usaf.isChecked():
            key = ("usaf", round(mfs_um, 3), round(scale, 3))
            if key not in self._mask_cache:
                self._mask_cache[key] = make_usaf_mask(
                    sim.CELL_PX, sim.PIXEL_UM, mfs_um=mfs_um, scale=scale)

        elif self._rb_squares.isChecked():
            n  = self._sq_n.value()
            lo = self._sq_min.value()
            hi = self._sq_max.value()
            key = ("sq", n, round(lo, 3), round(hi, 3), round(scale, 3))
            if key not in self._mask_cache:
                self._mask_cache[key] = make_squares_mask(
                    sim.CELL_PX, sim.PIXEL_UM,
                    n_grid=n, sq_min_um=lo, sq_max_um=hi, scale=scale)

        elif self._rb_gds.isChecked():
            if self._gds_info is None:
                return np.zeros((sim.CELL_PX, sim.CELL_PX), dtype=np.float32)
            lk = self._gds_layer_key()
            if lk is None:
                return np.zeros((sim.CELL_PX, sim.CELL_PX), dtype=np.float32)
            cell_name = self._gds_cell_combo.currentText()
            polarity  = "dark" if self._gds_dark_rb.isChecked() else "light"
            cx  = round(self._gds_cx.value(),  3)
            cy  = round(self._gds_cy.value(),  3)
            win = (round(sim.CELL_UM, 3) if self._gds_fixed_rb.isChecked()
                   else round(self._gds_win.value(), 3))
            key = ("gds", self._gds_info.path, cell_name,
                   lk[0], lk[1], polarity, cx, cy, win)
            if key not in self._mask_cache:
                self._status.showMessage("Rasterising GDS…")
                QApplication.processEvents()
                self._mask_cache[key] = mask_gds.rasterise(
                    self._gds_info, cell_name, lk[0], lk[1],
                    polarity, cx, cy, win, sim.CELL_PX)

        else:
            key = ("mixed", round(scale, 3))
            if key not in self._mask_cache:
                self._mask_cache[key] = sim.make_mixed_mask(scale=scale)

        return self._mask_cache[key]

    # ── Profile cut row for current mask ─────────────────────────────────────

    def _profile_cut_row(self) -> int:
        return self._profile_row_slider.value()

    def _on_profile_row_change(self):
        row = self._profile_row_slider.value()
        y_um = row * sim.PIXEL_UM
        self._profile_row_lbl.setText(f"row {row} px  ·  y = {y_um:.2f} µm")
        self._schedule()

    # ── Render ────────────────────────────────────────────────────────────────

    def _render(self):
        self._status.showMessage("Rendering…")
        QApplication.processEvents()

        preset  = PRESETS[MODES[self._mode_idx]]
        wl_key  = self._wl_combo.currentText()
        wl_um   = sim.WAVELENGTHS[wl_key]
        mfs_um  = self._mfs_spin.value()
        gap_um  = self._gap_spin.value()
        e_th    = self._eth_spin.value()
        lam     = self._lambda_spin.value()
        rs      = self._sharpness_spin.value()
        diff_px = preset["diffusion_px"]
        c_sens  = preset["corner_sens"]

        # ── Spectral params ───────────────────────────────────────────────────
        spec_lines   = self._get_spectral_lines()
        bb_sensor    = self._broadband_sensor()
        split_lambda = self._split_btn.isChecked()
        n_spec_cols  = 3 if split_lambda else 0

        # ── Bake conditions ───────────────────────────────────────────────────
        sb_T         = self._sb_T.value()
        sb_t         = self._sb_t.value()
        peb_on       = self._peb_chk.isChecked()
        peb_T        = self._peb_T.value() if peb_on else 0.0
        peb_t        = self._peb_t.value() if peb_on else 0.0
        hb_on        = self._hb_chk.isChecked()
        hb_T         = self._hb_T.value() if hb_on else 0.0
        hb_t         = self._hb_t.value() if hb_on else 0.0
        bake_sweep   = self._bake_sweep_chk.isChecked()

        # HMDS bubble params
        hmds_on    = self._hmds_chk.isChecked()
        hmds_dens  = self._hmds_density.value()
        hmds_rad   = self._hmds_radius.value()
        hmds_spd   = self._hmds_spread.value()
        hmds_type  = "full" if self._hmds_full_rb.isChecked() else "partial"
        # Separate RNG for bubbles so the optical simulation stays deterministic
        hmds_rng   = np.random.default_rng(42)

        sw_R = (self._sw_R_spin.value()
                if self._sw_chk.isChecked() else 0.0)

        def _sim(mask_, dose_, dev_, nom_d_, nom_t_, bake_T_override=None):
            """
            Full simulation wrapper applying bake modifiers, PEB, hard bake,
            and HMDS bubble defects in the correct physical order.
            """
            T_sb = bake_T_override if bake_T_override is not None else sb_T
            bm   = sim.soft_bake_modifiers(T_sb, sb_t)
            peb_sigma = sim.peb_additional_sigma_px(peb_T, peb_t)

            resist = sim.simulate(
                mask_, dose_, dev_,
                nominal_dose=nom_d_, nominal_develop=nom_t_,
                gap_um=gap_um,
                e_th=e_th * bm["eth_scale"],
                wavelength_um=wl_um,
                resist_sharpness=rs * bm["gamma_scale"],
                corner_sensitivity=c_sens,
                diffusion_sigma_px=math.sqrt(diff_px**2 + peb_sigma**2),
                spectral_lines=spec_lines, broadband_sensor=bb_sensor,
                scum_max_override=sim.SCUM_MAX + bm["scum_boost"],
                thickness_scale=bm["thickness"],
                standing_wave_R=sw_R,
            )
            if hb_on:
                resist = sim.apply_hard_bake(resist, hb_T, hb_t)
            if hmds_on:
                resist = sim.apply_hmds_bubbles(
                    resist, hmds_dens, hmds_rad, hmds_spd, hmds_type, hmds_rng)
            return resist

        # ── Sweep axes ────────────────────────────────────────────────────────
        if bake_sweep:
            bsw_temps = list(np.linspace(self._bsw_min.value(),
                                         self._bsw_max.value(),
                                         self._bsw_steps.value()))
            doses = [nom_d := self._dose_nom.value()] * 1  # just to get nom_d
            nom_d = self._dose_nom.value()
            doses = bsw_temps   # columns = bake temperatures
        else:
            doses   = linspace_int(self._dose_min.value(), self._dose_max.value(),
                                   self._dose_steps.value())
        devs    = linspace_int(self._dev_min.value(), self._dev_max.value(),
                               self._dev_steps.value())
        nom_d   = self._dose_nom.value()
        nom_t   = self._dev_nom.value()
        # In bake sweep mode each column is a temperature, not a dose
        sweep_is_bake = bake_sweep
        style   = self._style_combo.currentText()
        render_fn = sim.RENDERERS[style]
        bg        = sim.STYLE_BG[style]
        txt       = sim.STYLE_TXT[style]
        prof_bg   = "#111111" if bg != "#F3F4F5" else "#E8E9EA"
        prof_line = "#EEEEEE" if bg != "#F3F4F5" else "#222222"

        mask     = self._get_mask(mfs_um, lam)
        cut_row  = self._profile_cut_row()
        x_um     = np.arange(sim.CELL_PX) * sim.PIXEL_UM

        n_row = len(devs)
        n_col = len(doses)

        # ── GridSpec: (n_row+1) × (n_col+2) ─────────────────────────────────
        # col 0 = mask ref | col 1 = nominal | cols 2..n_col+1 = sweep
        # row n_row = profile strips

        self._fig.clear()
        self._fig.patch.set_facecolor(bg)
        self._cell_ax_map.clear()

        n_total_cols = n_col + 2 + n_spec_cols   # mask + [i/h/g] + nominal + sweep
        gs = GridSpec(
            n_row + 1, n_total_cols,
            figure=self._fig,
            wspace=0.04, hspace=0.08,
            left=0.09, right=0.98, top=0.88, bottom=0.08,
            height_ratios=[1.0] * n_row + [0.42],
            width_ratios=[1.0] * n_total_cols,
        )
        # Column index helpers
        col_nom   = 1 + n_spec_cols    # nominal column index
        col_sweep = 2 + n_spec_cols    # first sweep column index

        is_usaf    = self._rb_usaf.isChecked()
        is_squares = self._rb_squares.isChecked()
        half       = mask.shape[0] // 2
        strip_w    = mask.shape[1] // 3

        if is_usaf:
            gs_list  = usaf_groups_for_mfs(mfs_um)
            g_labels = [
                f"G{gs_list[0]}\n{usaf_bar_um(gs_list[0],1)*lam:.2f} µm\n(coarse)",
                f"G{gs_list[1]}\n{usaf_bar_um(gs_list[1],1)*lam:.2f} µm\n★ MFS",
                f"G{gs_list[2]}\n{usaf_bar_um(gs_list[2],1)*lam:.2f} µm\n(fine)",
            ]
            mask_name = f"USAF 1951  (λ={lam:.2f}×)"
        elif is_squares:
            n_sq     = self._sq_n.value()
            sq_sizes = squares_sizes_um(n_sq, self._sq_min.value(),
                                        self._sq_max.value(), scale=lam)
            mask_name = f"Squares {n_sq}×{n_sq}  (λ={lam:.2f}×)"
        else:
            mask_name = f"Mixed L/S + Contacts  (λ={lam:.2f}×)"

        # ── Col 0: mask reference panel(s) ───────────────────────────────────
        N     = mask.shape[0]
        half  = N // 2
        _dark = bg != "#F3F4F5"
        _sp   = dict(edgecolor="#666" if _dark else "#BBB", linewidth=0.8)

        is_gds_active = (self._rb_gds.isChecked() and
                         self._gds_info is not None and
                         self._gds_layer_key() is not None)

        if is_gds_active:
            # ── Two sub-panels for GDS: full layer overview + crop region ─────
            inner = GridSpecFromSubplotSpec(
                2, 1, subplot_spec=gs[0:n_row, 0],
                hspace=0.12, height_ratios=[1.3, 1])

            # Top — full loaded layer with dashed crop-window rectangle
            ax_ov = self._fig.add_subplot(inner[0])
            lk_gds    = self._gds_layer_key()
            cell_name = self._gds_cell_combo.currentText()
            prev_key  = ("gds_prev", self._gds_info.path,
                         cell_name, lk_gds[0], lk_gds[1])
            if prev_key not in self._mask_cache:
                self._mask_cache[prev_key] = mask_gds.preview_raster(
                    self._gds_info, cell_name, lk_gds[0], lk_gds[1], 1024)
            prev = self._mask_cache[prev_key]
            x0b, y0b, x1b, y1b = self._gds_info.bbox[cell_name]
            fw  = max(x1b - x0b, y1b - y0b) * 1.08
            fcx = (x0b + x1b) / 2;  fcy = (y0b + y1b) / 2
            ax_ov.imshow(prev, cmap="gray", vmin=0, vmax=1,
                         interpolation="bilinear", aspect="equal",
                         extent=[fcx - fw/2, fcx + fw/2,
                                 fcy - fw/2, fcy + fw/2],
                         origin="upper")
            cx_g  = self._gds_cx.value()
            cy_g  = self._gds_cy.value()
            win_g = (sim.CELL_UM if self._gds_fixed_rb.isChecked()
                     else self._gds_win.value())
            ax_ov.add_patch(mpatches.Rectangle(
                (cx_g - win_g/2, cy_g - win_g/2), win_g, win_g,
                linewidth=1.1, edgecolor="#FF3333", facecolor="none",
                zorder=5, linestyle="--"))
            ax_ov.set_xticks([]); ax_ov.set_yticks([])
            ax_ov.set_title("Full Layer", fontsize=9, color=txt,
                            pad=2, fontweight="bold")
            for sp in ax_ov.spines.values():
                sp.set_edgecolor(_sp["edgecolor"]); sp.set_linewidth(0.6)

            # Bottom — cropped region at high display resolution.
            # The simulation runs at CELL_PX (200 px); for visual inspection
            # we rasterise separately at _GDS_DISP_PX (512 px) so the crop
            # region is a faithful reproduction of the GDS geometry regardless
            # of how small the features are.
            ax_cr = self._fig.add_subplot(inner[1])
            _GDS_DISP_PX = 512
            polarity_g = "dark" if self._gds_dark_rb.isChecked() else "light"
            disp_key = ("gds_disp", self._gds_info.path, cell_name,
                        lk_gds[0], lk_gds[1], polarity_g,
                        round(cx_g, 3), round(cy_g, 3), round(win_g, 3))
            if disp_key not in self._mask_cache:
                self._status.showMessage("Rasterising GDS display…")
                QApplication.processEvents()
                self._mask_cache[disp_key] = mask_gds.rasterise(
                    self._gds_info, cell_name, lk_gds[0], lk_gds[1],
                    polarity_g, cx_g, cy_g, win_g, _GDS_DISP_PX)
            disp_mask = self._mask_cache[disp_key]
            ax_cr.imshow(disp_mask, cmap="gray", vmin=0, vmax=1,
                         interpolation="bilinear", aspect="equal")
            # Scale cut_row from simulation pixels to display pixels
            disp_cut = cut_row * _GDS_DISP_PX // sim.CELL_PX
            ax_cr.axhline(disp_cut, color="#FF3333", lw=0.8, alpha=0.75,
                          zorder=10)
            ax_cr.set_xticks([]); ax_cr.set_yticks([])
            ax_cr.set_title("Crop Region", fontsize=9, color=txt,
                            pad=2, fontweight="bold")
            for sp in ax_cr.spines.values():
                sp.set_edgecolor(_sp["edgecolor"]); sp.set_linewidth(0.6)

        else:
            # ── Single spanning panel for built-in masks ──────────────────────
            ax_mask = self._fig.add_subplot(gs[0:n_row, 0])
            ax_mask.imshow(mask, cmap="gray", vmin=0, vmax=1,
                           interpolation="nearest", aspect="equal")
            ax_mask.axhline(cut_row, color="#FF3333", lw=1.0, alpha=0.75,
                            zorder=10)
            ax_mask.set_xticks([]); ax_mask.set_yticks([])
            ax_mask.set_title("Ideal Mask", fontsize=11, color=txt,
                              pad=5, fontweight="bold")
            for sp in ax_mask.spines.values():
                sp.set_edgecolor(_sp["edgecolor"]); sp.set_linewidth(0.8)

            # Thin divider lines only — no text labels
            if is_usaf:
                ax_mask.axhline(half - 0.5, color="#FFD060", lw=1.0, alpha=0.60)
                for si in range(4):
                    ax_mask.axvline(si * strip_w - 0.5,
                                    color="#FF8888", lw=0.7, alpha=0.45)
            elif is_squares:
                n_sq    = self._sq_n.value()
                tile_px = N // n_sq
                for k in range(1, n_sq):
                    ax_mask.axvline(k * tile_px - 0.5,
                                    color="#FF8888", lw=0.5, alpha=0.40)
                    ax_mask.axhline(k * tile_px - 0.5,
                                    color="#FF8888", lw=0.5, alpha=0.40)
            else:  # mixed
                ax_mask.axvline(N // 2 - 0.5, color="#FF8888", lw=0.7, alpha=0.45)
                ax_mask.axhline(N // 2 - 0.5, color="#FF8888", lw=0.7, alpha=0.45)

        # ── Cols 1..3: per-line split (only when Split by λ is active) ───────
        if split_lambda:
            line_info = [
                (sim.HG_WAVELENGTHS[0], sim.HG_LINE_NAMES[0], "#66AAFF"),
                (sim.HG_WAVELENGTHS[1], sim.HG_LINE_NAMES[1], "#AAFFAA"),
                (sim.HG_WAVELENGTHS[2], sim.HG_LINE_NAMES[2], "#FFAAAA"),
            ]
            for si, (wl, lname, lcol) in enumerate(line_info):
                single_line = [(wl, 1.0, 1.0)]    # 100% of one line
                r_line = sim.simulate(mask, nom_d, nom_t,
                                      nominal_dose=nom_d, nominal_develop=nom_t,
                                      gap_um=gap_um, e_th=e_th, wavelength_um=wl,
                                      resist_sharpness=rs, corner_sensitivity=c_sens,
                                      diffusion_sigma_px=diff_px,
                                      spectral_lines=single_line, broadband_sensor=True)
                wl_nm = int(wl * 1000)
                for ri in range(n_row):
                    ax = self._fig.add_subplot(gs[ri, 1 + si])
                    img = render_fn(r_line, rng=self._rng)
                    ax.imshow(img, interpolation="nearest", aspect="equal")
                    ax.axhline(cut_row, color="#FF3333", lw=0.6, alpha=0.6, zorder=10)
                    ax.set_xticks([]); ax.set_yticks([])
                    for sp in ax.spines.values():
                        sp.set_edgecolor(lcol); sp.set_linewidth(1.2); sp.set_visible(True)
                    if ri == 0:
                        ax.set_title(f"{lname}\n{wl_nm} nm\n(100%)",
                                     fontsize=10, color=lcol, pad=2, fontweight="bold")

        # ── Nominal column ────────────────────────────────────────────────────
        nom_resist = _sim(mask, nom_d, nom_t, nom_d, nom_t)

        for ri in range(n_row):
            ax = self._fig.add_subplot(gs[ri, col_nom])
            img = render_fn(nom_resist, rng=self._rng)
            ax.imshow(img, interpolation="nearest", aspect="equal")
            ax.axhline(cut_row, color="#FF3333", lw=0.6, alpha=0.6, zorder=10)
            ax.set_xticks([]); ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_edgecolor("#F5C518"); sp.set_linewidth(2.0); sp.set_visible(True)
            if ri == 0:
                ax.set_title(f"Nominal\n{nom_d} mJ/cm²\n{nom_t} s",
                             fontsize=10, color="#F5C518", pad=2, fontweight="bold")
            self._cell_ax_map[ax] = (nom_d, nom_t)

        # ── Cols 2..n_col+1: sweep ────────────────────────────────────────────
        resist_grid: dict = {}   # (ri, ci) → resist array for profile strip reuse

        for ri, dev in enumerate(devs):
            for ci, dose in enumerate(doses):
                ax = self._fig.add_subplot(gs[ri, ci + col_sweep])
                if sweep_is_bake:
                    resist = _sim(mask, nom_d, dev, nom_d, nom_t,
                                  bake_T_override=dose)
                else:
                    resist = _sim(mask, dose, dev, nom_d, nom_t)
                resist_grid[(ri, ci)] = resist
                img = render_fn(resist, rng=self._rng)
                ax.imshow(img, interpolation="nearest", aspect="equal")
                ax.axhline(cut_row, color="#FF3333", lw=0.6, alpha=0.6, zorder=10)
                ax.set_xticks([]); ax.set_yticks([])

                is_nom = (dose == nom_d and dev == nom_t) if not sweep_is_bake else (
                    dose == sb_T and dev == nom_t)

                # ── Process-window overlay (pedagogical modes) ────────────────
                if preset["pw_overlay"]:
                    defect, severity, cd_pct = sim.classify_defect(
                        resist, nom_resist, cut_row)
                    dc = DEFECT_COLORS.get(defect, "#888888")
                    border_lw = 1.5 + severity * 2.5
                    for sp in ax.spines.values():
                        sp.set_edgecolor("#F5C518" if is_nom else dc)
                        sp.set_linewidth(3.0 if is_nom else border_lw)
                        sp.set_visible(True)
                    ax.add_patch(mpatches.Rectangle(
                        (0, 0), 1, 1, transform=ax.transAxes,
                        facecolor=dc, alpha=0.12 * severity, zorder=4,
                        linewidth=0))
                    if preset["annotate"] and defect != "nominal":
                        badge = f"{defect}\n{cd_pct:+.0f}%"
                        ax.text(0.04, 0.96, badge,
                                transform=ax.transAxes,
                                fontsize=10, color="white",
                                ha="left", va="top", zorder=5,
                                bbox=dict(facecolor=dc, alpha=0.82,
                                          pad=1.2, edgecolor="none",
                                          boxstyle="round,pad=0.3"))
                else:
                    sc = "#F5C518" if is_nom else (
                        "none" if style != "Schematic" else "#CCCCCC")
                    lw = 2.5 if is_nom else (0.4 if style == "Schematic" else 0)
                    for sp in ax.spines.values():
                        sp.set_edgecolor(sc); sp.set_linewidth(lw); sp.set_visible(True)

                if ri == 0:
                    if sweep_is_bake:
                        nom_tag = "\n[nominal]" if dose == sb_T else ""
                        ax.set_title(f"{dose:.0f} °C{nom_tag}", fontsize=10,
                                     color=txt, pad=2,
                                     fontweight="bold" if dose == sb_T else "normal")
                    else:
                        nom_tag = "\n[nominal]" if dose == nom_d else ""
                        ax.set_title(f"{dose} mJ/cm²{nom_tag}", fontsize=10,
                                     color=txt, pad=2,
                                     fontweight="bold" if dose == nom_d else "normal")
                if ci == 0:
                    nom_tag = " ★" if dev == nom_t else ""
                    ax.set_ylabel(f"{dev} s{nom_tag}", fontsize=10,
                                  color=txt, labelpad=2,
                                  fontweight="bold" if dev == nom_t else "normal")

                self._cell_ax_map[ax] = (dose, dev)

        # Persist grid for quiz panel and analysis panels
        self._last_resist_grids = resist_grid
        self._last_nom_resist   = nom_resist

        # ── Row n_row: profile strips ─────────────────────────────────────────
        # Develop-time colormap: blue (short) → red (long)
        cmap     = matplotlib.colormaps["RdYlBu_r"]
        dev_norm = mcolors.Normalize(vmin=min(devs), vmax=max(devs))
        nom_prof = nom_resist[cut_row, :]

        # Col 0 profile: mask 1D cut (shows feature geometry)
        ax_mp = self._fig.add_subplot(gs[n_row, 0])
        ax_mp.fill_between(x_um, mask[cut_row, :], 0,
                           color="#888888", alpha=0.6, lw=0)
        ax_mp.set_ylim(0, 1.1); ax_mp.set_xlim(0, sim.CELL_UM)
        ax_mp.set_xticks([]); ax_mp.set_yticks([])
        ax_mp.set_facecolor(prof_bg)
        ax_mp.set_ylabel("Profile", fontsize=12, color=txt, labelpad=2)
        for sp in ax_mp.spines.values():
            sp.set_edgecolor("#555"); sp.set_linewidth(0.3)

        # Col 1 profile: nominal resist profile (gold)
        ax_np = self._fig.add_subplot(gs[n_row, 1])
        ax_np.plot(x_um, nom_prof, color="#F5C518", lw=1.4)
        ax_np.axhline(0.5, color=prof_line, lw=0.5, ls="--", alpha=0.4)
        ax_np.set_ylim(0, 1.1); ax_np.set_xlim(0, sim.CELL_UM)
        ax_np.set_xticks([]); ax_np.set_yticks([])
        ax_np.set_facecolor(prof_bg)
        for sp in ax_np.spines.values():
            sp.set_edgecolor("#F5C518"); sp.set_linewidth(0.8)

        # Cols 2..n_col+1 profiles: all develop times overlaid per dose column
        n_devs     = len(devs)
        waterfall  = preset["profile_bar"]
        # waterfall row height + gap (in resist-height units)
        wf_h, wf_g = 0.75, 0.12

        for ci, dose in enumerate(doses):
            ax_p = self._fig.add_subplot(gs[n_row, ci + 2])
            ax_p.set_facecolor(prof_bg)

            if waterfall:
                # Waterfall (ridge) plot — one filled band per develop time
                for ri, dev in enumerate(devs):
                    profile  = resist_grid[(ri, ci)][cut_row, :]
                    y_off    = (n_devs - 1 - ri) * (wf_h + wf_g)
                    color    = cmap(dev_norm(dev))
                    ax_p.fill_between(x_um,
                                      y_off + profile * wf_h, y_off,
                                      color=color, alpha=0.70, lw=0)
                    ax_p.plot(x_um, y_off + profile * wf_h,
                              color=color, lw=0.7, alpha=0.9)
                    ax_p.axhline(y_off, color="#333333", lw=0.25)
                total_h = n_devs * (wf_h + wf_g)
                ax_p.set_ylim(-0.05, total_h)
            else:
                for ri, dev in enumerate(devs):
                    profile = resist_grid[(ri, ci)][cut_row, :]
                    color   = cmap(dev_norm(dev))
                    lw      = 1.6 if dev == nom_t else 0.8
                    alpha   = 0.95 if dev == nom_t else 0.65
                    ax_p.plot(x_um, profile, color=color, lw=lw, alpha=alpha)
                ax_p.plot(x_um, nom_prof, color="#F5C518", lw=0.7,
                          ls="--", alpha=0.5)
                ax_p.axhline(0.5, color=prof_line, lw=0.4, ls=":", alpha=0.35)
                ax_p.set_ylim(0, 1.1)

            ax_p.set_xlim(0, sim.CELL_UM)
            ax_p.set_xticks([]); ax_p.set_yticks([])
            for sp in ax_p.spines.values():
                sp.set_edgecolor("#444" if bg != "#F3F4F5" else "#BBB")
                sp.set_linewidth(0.3)

        # ── Pedagogical legend ────────────────────────────────────────────────
        if preset["pw_overlay"]:
            pw_patches = [mpatches.Patch(color=c, label=l)
                          for l, c in DEFECT_COLORS.items()]
            self._fig.legend(handles=pw_patches, loc="upper left",
                             fontsize=12, ncol=1,
                             facecolor="#222" if bg != "#F3F4F5" else "#EEE",
                             edgecolor="#555", labelcolor=txt,
                             framealpha=0.88, title="Defect map",
                             title_fontsize=9)

        # ── Figure decorations ────────────────────────────────────────────────
        self._fig.text(0.52, 0.005,
                       "UV Dose  (under-exposed  ←→  over-exposed)",
                       ha="center", va="bottom", fontsize=12,
                       fontweight="bold", color=txt)
        self._fig.text(0.013, 0.52,
                       "Development Time  (under ↑  ↓ over)",
                       va="center", ha="left", fontsize=12,
                       fontweight="bold", rotation="vertical", color=txt)

        leg = [mpatches.Patch(color=c, label=l)
               for c, l in sim.LEGEND_COLORS[style]]
        leg_bg = "#222" if style != "Schematic" else "#E4E5E6"
        self._fig.legend(handles=leg, loc="lower right", fontsize=10,
                         facecolor=leg_bg, edgecolor="#555",
                         labelcolor=txt, framealpha=0.9)

        wl_nm = int(wl_um * 1000)
        r_lim = sim.resolution_limit_um(gap_um, wl_um)
        ig    = self._ig_slider.value() / 100.0
        w_i   = spec_lines[0][1]; w_h = spec_lines[1][1]; w_g = spec_lines[2][1]
        sensor_tag = "BB" if bb_sensor else "i-line sensor"
        spec_tag   = (f"i:{w_i*100:.0f}% h:{w_h*100:.0f}% g:{w_g*100:.0f}%"
                      f"  [{sensor_tag}]")
        self._fig.suptitle(
            f"AZ P4110 / AZ400K (1:4)  ·  {mask_name}  ·  {style}\n"
            f"gap = {gap_um:.1f} µm  |  E_th = {e_th:.0f} mJ/cm²  |  γ = {rs:.1f}"
            f"  |  R_lim ≈ {r_lim:.3f} µm  |  Mask λ = {lam:.2f}×"
            f"  |  Nominal: {nom_d} mJ/cm², {nom_t} s"
            f"  |  Spectral: {spec_tag}  [click cell for profile]",
            fontsize=11, fontweight="bold", color=txt, y=0.975,
        )

        # Connect click handler (reconnect each render to avoid stale refs)
        try:
            self._canvas.mpl_disconnect(self._click_cid)
        except AttributeError:
            pass
        self._click_cid = self._canvas.mpl_connect(
            "button_press_event", self._on_canvas_click)

        self._canvas.draw()
        self._status.showMessage(
            f"{n_col}×{n_row} matrix  |  {mask_name}  |  "
            f"λ={wl_nm} nm, gap={gap_um:.1f} µm, "
            f"E_th={e_th:.0f} mJ/cm², γ={rs:.1f}, "
            f"R_lim≈{r_lim:.3f} µm  ·  Click any cell to inspect profile"
        )

        # Store state for click handler
        self._render_state = dict(
            mask=mask, wl_um=wl_um, gap_um=gap_um, e_th=e_th,
            nom_d=nom_d, nom_t=nom_t, rs=rs, style=style,
            bg=bg, txt=txt, cut_row=cut_row,
            diff_px=diff_px, c_sens=c_sens,
            spec_lines=spec_lines, bb_sensor=bb_sensor,
            standing_wave_R=sw_R,
        )

        # Notify analysis panels
        self._notify_analysis_panels(doses, devs, mask, cut_row, nom_d, nom_t)

    # ── Click-to-profile ──────────────────────────────────────────────────────

    def _on_canvas_click(self, event):
        if event.inaxes is None:
            return
        cell = self._cell_ax_map.get(event.inaxes)
        if cell is None:
            return
        dose, develop = cell
        self._show_profile_detail(dose, develop)

    def _show_profile_detail(self, dose: float, develop: float):
        st  = self._render_state
        mask = st["mask"]
        rs   = st["rs"]
        spec = st.get("spec_lines")
        bb   = st.get("bb_sensor", True)

        sw_R = st.get("standing_wave_R", 0.0)

        def _sim(d, t):
            return sim.simulate(mask, d, t,
                                nominal_dose=st["nom_d"], nominal_develop=st["nom_t"],
                                gap_um=st["gap_um"], e_th=st["e_th"],
                                wavelength_um=st["wl_um"], resist_sharpness=rs,
                                corner_sensitivity=st["c_sens"],
                                diffusion_sigma_px=st["diff_px"],
                                spectral_lines=spec, broadband_sensor=bb,
                                standing_wave_R=sw_R)

        resist  = _sim(dose, develop)
        nom_res = _sim(st["nom_d"], st["nom_t"])
        exposure, threshold = sim.get_aerial_and_threshold(
            mask, dose, develop,
            nominal_dose=st["nom_d"], nominal_develop=st["nom_t"],
            gap_um=st["gap_um"], e_th=st["e_th"], wavelength_um=st["wl_um"],
            diffusion_sigma_px=st["diff_px"],
            spectral_lines=spec, broadband_sensor=bb,
            standing_wave_R=sw_R)

        cut  = st["cut_row"]
        vcol = sim.CELL_PX // 2
        x_um = np.arange(sim.CELL_PX) * sim.PIXEL_UM
        bg   = st["bg"]
        txt  = st["txt"]
        is_dark   = bg != "#F3F4F5"
        prof_bg   = "#111111" if is_dark else "#E8E9EA"
        leg_bg    = "#1E1E1E" if is_dark else "#EEEEEE"
        res_color = "#FFFFFF" if is_dark else "#111111"
        render_fn = sim.RENDERERS[st["style"]]
        nom_tag   = " [= nominal]" if (dose == st["nom_d"] and
                                       develop == st["nom_t"]) else ""
        win_title = f"Profile Detail — {dose} mJ/cm², {develop} s{nom_tag}"

        # ── CD helper (total width where R > 0.5) ─────────────────────────────
        def _cd_um(prof):
            above = prof > 0.5
            if not above.any():
                return 0.0
            chg = np.diff(above.astype(np.int8))
            sts = np.where(chg == 1)[0] + 1
            eds = np.where(chg == -1)[0] + 1
            if above[0]:  sts = np.concatenate([[0], sts])
            if above[-1]: eds = np.concatenate([eds, [len(above)]])
            return float(sum(x_um[min(e, len(x_um)-1)] - x_um[s]
                             for s, e in zip(sts, eds)))

        # ── Profile drawing helper ────────────────────────────────────────────
        def _draw_profile(fig, prof_sel, prof_nom, exp_1d, mask_1d,
                          axis_lbl, title_lbl):
            fig.patch.set_facecolor(bg)
            ax = fig.add_subplot(111)
            ax.set_facecolor(prof_bg)

            cd_sel = _cd_um(prof_sel)
            cd_nom = _cd_um(prof_nom)
            cd_pct = ((cd_sel - cd_nom) / cd_nom * 100
                      if cd_nom > 0 else float("nan"))

            # Mask opening (grey fill)
            ax.fill_between(x_um, mask_1d, 0, color="#777777", alpha=0.22,
                            label="Mask opening  (1 = clear, 0 = chrome)")

            # Shade where dose clears resist
            ax.fill_between(x_um, exp_1d, threshold,
                            where=(exp_1d > threshold),
                            color="#FF9933", alpha=0.10, zorder=1)

            # Aerial dose
            ax.plot(x_um, exp_1d, color="#FF9933", lw=2.0, ls="--", alpha=0.90,
                    zorder=3, label="Aerial dose  (normalised, after diffraction + diffusion)")

            # Clearing threshold
            ax.axhline(threshold, color="#FF4444", lw=1.6, ls=":", zorder=4,
                       label=(f"Clearing threshold  E_th* = {threshold:.3f}"
                              "   ←  resist dissolves above this line"))

            # Half-height reference
            ax.axhline(0.5, color="#888888", lw=0.9, ls="-", alpha=0.35,
                       zorder=2, label="R = 0.5  (CD measured at this height)")

            # Nominal resist
            ax.plot(x_um, prof_nom, color="#F5C518", lw=2.0, ls="--",
                    alpha=0.80, zorder=5,
                    label=(f"Nominal resist  "
                           f"({st['nom_d']} mJ/cm², {st['nom_t']} s)"
                           f"   CD = {cd_nom:.2f} µm"))

            # Selected resist
            ax.plot(x_um, prof_sel, color=res_color, lw=2.8, zorder=6,
                    label=(f"This cell  "
                           f"({dose} mJ/cm², {develop} s)"
                           f"   CD = {cd_sel:.2f} µm  ({cd_pct:+.0f}%)"))

            ax.set_xlim(0, sim.CELL_UM)
            ax.set_ylim(-0.04, 1.22)
            ax.set_xlabel(f"Position along {axis_lbl}  (µm)",
                          fontsize=13, color=txt, labelpad=6)
            ax.set_ylabel("Resist height  /  normalised dose  (0–1)",
                          fontsize=13, color=txt, labelpad=6)
            ax.tick_params(labelsize=12, colors=txt)
            ax.grid(axis="x", color="#333" if is_dark else "#DDD",
                    lw=0.5, alpha=0.5)
            for sp in ax.spines.values():
                sp.set_edgecolor("#555"); sp.set_linewidth(0.6)

            ax.set_title(title_lbl, fontsize=13, color=txt, pad=10)
            ax.legend(fontsize=10, loc="upper right",
                      facecolor=leg_bg, edgecolor="#555",
                      labelcolor=txt, framealpha=0.93, borderpad=0.9)

            # CD annotation box
            if not math.isnan(cd_pct):
                bdr = ("#22CC55" if abs(cd_pct) < 15 else
                       "#FFCC00" if abs(cd_pct) < 30 else "#FF4444")
                ax.annotate(
                    f"CD shift: {cd_pct:+.1f}%\n"
                    f"Selected:  {cd_sel:.2f} µm\n"
                    f"Nominal:   {cd_nom:.2f} µm",
                    xy=(0.02, 0.97), xycoords="axes fraction",
                    fontsize=11, color=bdr, va="top",
                    bbox=dict(facecolor="#1A1A1A" if is_dark else "#F0F0F0",
                              alpha=0.88, edgecolor=bdr, pad=5,
                              boxstyle="round,pad=0.5"))

            fig.subplots_adjust(left=0.08, right=0.97, top=0.91, bottom=0.10)

        # ── Tab 1: Images ─────────────────────────────────────────────────────
        img_fig = Figure(figsize=(8, 4.5), facecolor=bg)
        img_fig.patch.set_facecolor(bg)
        igs = img_fig.add_gridspec(1, 2, wspace=0.06,
                                   left=0.02, right=0.98,
                                   top=0.84, bottom=0.04)
        ax0 = img_fig.add_subplot(igs[0])
        ax0.imshow(render_fn(resist, rng=self._rng),
                   interpolation="nearest", aspect="equal")
        ax0.axhline(cut, color="#88FF88", lw=1.4, alpha=0.85, zorder=10)
        ax0.axvline(vcol, color="#88CCFF", lw=1.4, alpha=0.85, zorder=10)
        ax0.set_xticks([]); ax0.set_yticks([])
        ax0.set_title(f"Selected cell\n{dose} mJ/cm²,  {develop} s",
                      fontsize=13, color=txt, pad=6)
        for sp in ax0.spines.values():
            sp.set_edgecolor("#FF4444"); sp.set_linewidth(2.5)

        ax1 = img_fig.add_subplot(igs[1])
        ax1.imshow(render_fn(nom_res, rng=self._rng),
                   interpolation="nearest", aspect="equal")
        ax1.axhline(cut, color="#88FF88", lw=1.4, alpha=0.85, zorder=10)
        ax1.axvline(vcol, color="#88CCFF", lw=1.4, alpha=0.85, zorder=10)
        ax1.set_xticks([]); ax1.set_yticks([])
        ax1.set_title(f"Nominal reference\n{st['nom_d']} mJ/cm²,  {st['nom_t']} s",
                      fontsize=13, color="#F5C518", pad=6)
        for sp in ax1.spines.values():
            sp.set_edgecolor("#F5C518"); sp.set_linewidth(2.5)

        img_fig.text(0.5, 0.97,
                     "Green line = horizontal profile cut row   ·   "
                     "Blue line = vertical profile column",
                     ha="center", va="top", fontsize=10,
                     color="#AAAAAA", style="italic")
        img_fig.suptitle(win_title, fontsize=14, fontweight="bold",
                         color=txt, y=1.02)

        # ── Tab 2: Horizontal profile ─────────────────────────────────────────
        h_fig = Figure(figsize=(10, 5.2), facecolor=bg)
        _draw_profile(
            h_fig,
            resist[cut, :], nom_res[cut, :],
            exposure[cut, :], mask[cut, :],
            axis_lbl=f"cut row  (y = {cut * sim.PIXEL_UM:.2f} µm)",
            title_lbl=(f"Horizontal profile  ·  y = {cut * sim.PIXEL_UM:.2f} µm  "
                       f"|  gap = {st['gap_um']:.1f} µm  ·  γ = {rs:.1f}"),
        )

        # ── Tab 3: Vertical profile ───────────────────────────────────────────
        v_fig = Figure(figsize=(10, 5.2), facecolor=bg)
        _draw_profile(
            v_fig,
            resist[:, vcol], nom_res[:, vcol],
            exposure[:, vcol], mask[:, vcol],
            axis_lbl=f"centre column  (x = {vcol * sim.PIXEL_UM:.2f} µm)",
            title_lbl=(f"Vertical profile  ·  x = {vcol * sim.PIXEL_UM:.2f} µm  "
                       f"|  gap = {st['gap_um']:.1f} µm  ·  γ = {rs:.1f}"),
        )

        # ── Dialog ────────────────────────────────────────────────────────────
        dialog = QDialog(self)
        dialog.setWindowTitle(win_title)
        dialog.setWindowFlags(
            dialog.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint)
        dlg_lay = QVBoxLayout(dialog)
        dlg_lay.setContentsMargins(0, 0, 0, 0)

        tabs = QTabWidget()
        for tab_title, fig in [("Images", img_fig),
                                ("Horizontal Profile", h_fig),
                                ("Vertical Profile", v_fig)]:
            canvas = FigureCanvas(fig)
            canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
            tabs.addTab(canvas, tab_title)

        dlg_lay.addWidget(tabs)
        dialog.resize(1020, 600)
        dialog.exec()

    # ── Tab management ────────────────────────────────────────────────────────

    def _on_tab_changed(self, idx: int):
        sp = self._get_sim_params()
        if idx == 1 and self._panel_dirty.get(1, True):
            self._analysis_panel.refresh(sp)
            self._panel_dirty[1] = False
        elif idx == 2 and self._panel_dirty.get(2, True):
            self._contour_panel.refresh(sp)
            self._panel_dirty[2] = False
        elif idx == 3 and self._panel_dirty.get(3, True):
            self._tornado_panel.refresh(sp)
            self._panel_dirty[3] = False
        elif idx == 4:
            self._experiment_tab.on_show(sp)
        elif idx == 5:
            self._quiz_panel.set_render_data(
                self._last_resist_grids, self._last_nom_resist, sp)

    def _get_sim_params(self) -> dict:
        """Assemble complete simulation parameter dict from current UI state."""
        st = getattr(self, "_render_state", {})
        if not st:
            return {}
        doses = linspace_int(self._dose_min.value(), self._dose_max.value(),
                             self._dose_steps.value())
        devs  = linspace_int(self._dev_min.value(), self._dev_max.value(),
                             self._dev_steps.value())
        return dict(
            mask=st.get("mask"),
            nominal_dose=st.get("nom_d",   sim.DEFAULT_NOMINAL_DOSE),
            nominal_develop=st.get("nom_t", sim.DEFAULT_NOMINAL_DEV),
            gap_um=st.get("gap_um",        sim.DEFAULT_GAP_UM),
            e_th=st.get("e_th",            sim.DEFAULT_E_TH),
            wavelength_um=st.get("wl_um",  sim.WAVELENGTH_UM),
            resist_sharpness=st.get("rs",  sim.RESIST_SHARPNESS),
            corner_sensitivity=st.get("c_sens", sim.CORNER_SENSITIVITY),
            diffusion_sigma_px=st.get("diff_px", sim.DIFFUSION_SIGMA_PX),
            spectral_lines=st.get("spec_lines"),
            broadband_sensor=st.get("bb_sensor", True),
            standing_wave_R=st.get("standing_wave_R", 0.0),
            cut_row=st.get("cut_row",      sim.CELL_PX // 4),
            doses=doses,
            develops=devs,
        )

    def _notify_analysis_panels(self, doses, devs, mask, cut_row,
                                 nom_d, nom_t):
        """Mark all analysis panels dirty, push to experiment/quiz, lazy-refresh visible."""
        for i in (1, 2, 3):
            self._panel_dirty[i] = True
        sp = self._get_sim_params()
        self._experiment_tab.set_sim_params(sp)
        self._quiz_panel.set_render_data(
            self._last_resist_grids, self._last_nom_resist, sp)
        current = self._right_tabs.currentIndex()
        if current in (1, 2, 3):
            self._on_tab_changed(current)

    # ── Animation ─────────────────────────────────────────────────────────────

    def _toggle_animation(self, on: bool):
        if on:
            sp = self._get_sim_params()
            if not sp or sp.get("mask") is None:
                self._play_btn.setChecked(False)
                return
            self._build_anim_frames(sp)
            if not self._anim_frames:
                self._play_btn.setChecked(False)
                return
            self._anim_idx = 0
            interval = max(100, 1000 // max(self._fps_spin.value(), 1))
            self._anim_timer.start(interval)
            self._play_btn.setText("⏹ Stop")
        else:
            self._anim_timer.stop()
            self._play_btn.setText("▶ Play")
            self._anim_lbl.setText("")
            self._canvas.draw_idle()

    def _build_anim_frames(self, sp: dict):
        doses   = sp.get("doses", [sp["nominal_dose"]])
        nom_t   = sp["nominal_develop"]
        cut_row = sp.get("cut_row", sim.CELL_PX // 4)
        self._anim_frames = []
        for d in doses:
            r = sim.simulate(
                sp["mask"], d, nom_t,
                nominal_dose=sp["nominal_dose"], nominal_develop=nom_t,
                gap_um=sp["gap_um"], e_th=sp["e_th"],
                wavelength_um=sp["wavelength_um"],
                resist_sharpness=sp["resist_sharpness"],
                corner_sensitivity=sp["corner_sensitivity"],
                diffusion_sigma_px=sp["diffusion_sigma_px"],
                spectral_lines=sp.get("spectral_lines"),
                broadband_sensor=sp.get("broadband_sensor", True),
                standing_wave_R=sp.get("standing_wave_R", 0.0),
            )
            cd_nm = float(sim.compute_cd(r, cut_row) * sim.PIXEL_UM * 1000)
            self._anim_frames.append((d, r, cd_nm))

    def _advance_animation(self):
        if not self._anim_frames:
            self._toggle_animation(False)
            return
        dose, resist, cd_nm = self._anim_frames[self._anim_idx]
        self._anim_idx = (self._anim_idx + 1) % len(self._anim_frames)
        self._fig.clear()
        ax = self._fig.add_subplot(111)
        ax.imshow(resist, cmap="inferno", vmin=0, vmax=1,
                  origin="upper", aspect="equal", interpolation="nearest")
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(
            f"Dose = {dose:.0f} mJ/cm²  ·  CD = {cd_nm:.0f} nm  "
            f"(frame {self._anim_idx}/{len(self._anim_frames)})",
            color="#F5C518", fontsize=12)
        self._fig.patch.set_facecolor("#0B0B0B")
        ax.set_facecolor("#0B0B0B")
        self._anim_lbl.setText(f"{dose:.0f} mJ/cm² — {cd_nm:.0f} nm")
        self._canvas.draw_idle()

    # ── Experiment params applied ─────────────────────────────────────────────

    def _on_params_fitted(self, e_th: float, gamma: float):
        self._eth_spin.setValue(e_th)
        self._sharpness_spin.setValue(gamma)
        self._status.showMessage(
            f"Fitted params applied: E_th = {e_th:.1f} mJ/cm², γ = {gamma:.2f}")

    # ── CSV export ────────────────────────────────────────────────────────────

    def _export_cd_csv(self):
        import csv as _csv
        path, _ = QFileDialog.getSaveFileName(
            self, "Export CD table", "cd_matrix.csv", "CSV (*.csv);;All (*)")
        if not path:
            return
        st = getattr(self, "_render_state", {})
        if not st:
            self._status.showMessage("Nothing to export — render first.")
            return
        sp  = self._get_sim_params()
        cut = sp.get("cut_row", sim.CELL_PX // 4)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["Dose (mJ/cm2)", "Develop (s)", "CD (nm)"])
            for (ri, ci), r in self._last_resist_grids.items():
                d   = sp["doses"][ci]
                dev = sp["develops"][ri]
                cd  = float(sim.compute_cd(r, cut) * sim.PIXEL_UM * 1000)
                w.writerow([f"{d:.0f}", f"{dev:.0f}", f"{cd:.0f}"])
        self._status.showMessage(f"CD table saved → {path}")

    # ── Lab report PDF ────────────────────────────────────────────────────────

    def _generate_report(self):
        if not self._last_resist_grids:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "No data",
                                "Render a matrix first before generating a report.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save lab report PDF", "lab_report.pdf",
            "PDF (*.pdf);;All (*)")
        if not path:
            return
        self._status.showMessage("Generating PDF…")
        QApplication.processEvents()
        try:
            sp = self._get_sim_params()
            pdf_report.generate_report(
                sp, self._last_resist_grids, self._last_nom_resist, path)
            self._status.showMessage(f"Lab report saved → {path}")
        except Exception as ex:
            self._status.showMessage(f"PDF error: {ex}")

    # ── Save ──────────────────────────────────────────────────────────────────

    def _save_png(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save figure", "figures/matrix_gui.png",
            "PNG (*.png);;PDF (*.pdf)"
        )
        if path:
            self._fig.savefig(path, dpi=600, bbox_inches="tight",
                              facecolor=self._fig.get_facecolor())
            self._status.showMessage(f"Saved → {path}")

    # ── Help ──────────────────────────────────────────────────────────────────

    _HELP_CSS = """
    <style>
      body  { background:#1A1A1A; color:#CCCCCC; font-family:sans-serif;
              font-size:13px; padding:14px; line-height:1.55; }
      h2    { color:#F5C518; border-bottom:1px solid #444; padding-bottom:5px;
              margin-top:4px; }
      h3    { color:#88CCFF; margin-top:18px; margin-bottom:4px; }
      code  { background:#252525; color:#FF9933; padding:1px 5px;
              border-radius:3px; font-size:12px; }
      .eq   { font-family:monospace; background:#1A2A1A; color:#88FF88;
              padding:7px 12px; border-left:3px solid #44AA44;
              margin:8px 0; display:block; border-radius:3px; white-space:pre; }
      table { border-collapse:collapse; width:100%; margin:8px 0; }
      th    { background:#2A2A2A; color:#F5C518; padding:5px 9px;
              text-align:left; font-size:12px; }
      td    { padding:5px 9px; border-bottom:1px solid #2E2E2E;
              vertical-align:top; }
      .sw   { display:inline-block; width:13px; height:13px; border-radius:3px;
              margin-right:6px; vertical-align:middle; border:1px solid #555; }
      ul    { margin:4px 0; padding-left:20px; }
      li    { margin:3px 0; }
      p     { margin:6px 0; }
      .note { color:#999; font-style:italic; }
    </style>
    """

    def _show_help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Help — Theory & Legends")
        dlg.setWindowFlags(
            dlg.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint)
        dlg.resize(900, 660)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(0, 0, 0, 0)

        tabs = QTabWidget()

        # ── Tab 1: Physical Theory ────────────────────────────────────────────
        theory_html = self._HELP_CSS + """<body>
<h2>Physical Model — Contact Lithography</h2>

<h3>1. Fresnel Near-Field Diffraction</h3>
<p>The mask sits a small gap <em>g</em> (µm) above the wafer.  Light diffracts
at chrome edges in the <strong>Fresnel (near-field) regime</strong>.  The
intensity point-spread function (PSF) is approximated as a Gaussian:</p>
<div class="eq">σ_opt = 0.5 × √(λ · g)   [µm]</div>
<p>At <em>g = 0</em> (ideal contact) σ_opt → 0.  The live status bar shows
<code>R_lim ≈ √(λ·g)/2</code> — the smallest half-pitch that can be printed.</p>

<h3>2. Broadband Hg Illumination</h3>
<p>The MJB3 uses a Hg arc lamp with three principal spectral lines, each with
its own PSF and its own sensitivity to the DNQ photoactive compound (PAC):</p>
<table>
  <tr><th>Line</th><th>λ (nm)</th><th>DNQ weight (AZ P4110)</th></tr>
  <tr><td>i-line</td><td>365</td><td>~65 % (highest extinction)</td></tr>
  <tr><td>h-line</td><td>405</td><td>~22 % (fixed)</td></tr>
  <tr><td>g-line</td><td>436</td><td>~13 % (lowest extinction)</td></tr>
</table>
<p>Each line produces its own aerial image: <code>I_k = mask ⊛ Gauss(σ_k)</code>
where <code>σ_k ∝ √(λ_k · g)</code>.  The total normalised exposure is:</p>
<div class="eq">E(x,y) = (D / D₀) · Σ_k  w_k · I_k(x,y)</div>
<p>The <em>i/g balance slider</em> controls the split between i-line and g-line
power (h-line is fixed at 22 %).  <em>DNQ-weighted</em> multiplies each line
by its PAC extinction coefficient; <em>Flat</em> treats all lines equally.</p>

<h3>3. Resist Diffusion Floor (PAC diffusion)</h3>
<p>Even at perfect contact, photo-acid (PA) generated by DNQ exposure diffuses
~50–300 nm during post-exposure bake, blurring the latent image.  This is added
in quadrature with the optical PSF:</p>
<div class="eq">σ_eff = √(σ_opt² + σ_diff²)</div>
<p>σ_diff: 100 nm (Realistic) · 200 nm (Lab) · 300 nm (Demo).  Without this
floor a gap = 0 image would be perfectly binary — all defects would be invisible.</p>

<h3>4. Dose-Dependent PSF Broadening</h3>
<p>Above 1.5 × nominal dose, optical flare broadens the effective PSF:</p>
<div class="eq">σ_broad = √(σ_eff² + (0.3 · σ_opt · (D/D₀ − 1.5))²)</div>

<h3>5. Dose-to-Clear Threshold  E_th</h3>
<p>E_th is the minimum dose that fully solubilises the DNQ film.
AZ P4110 (1 µm): E_th ≈ 55–80 mJ/cm².  Shorter develop time raises the
effective threshold:</p>
<div class="eq">E_th*(t) = (E_th / D₀) · (t₀ / t)^0.4</div>

<h3>6. Resist Response — Sigmoid (Dill Model)</h3>
<p>Remaining resist height R ∈ [0,1] follows a logistic sigmoid:</p>
<div class="eq">R(x,y) = 1 − 1 / (1 + exp(−γ · (E(x,y) − E_th*)))</div>
<p><strong>γ</strong> (contrast / sharpness):</p>
<ul>
  <li>High γ (&gt; 12): nearly binary — resist fully intact or fully gone.</li>
  <li>Low γ (&lt; 8): gradual — CD loss and bridging are exaggerated.
      Used in Pedagogical modes.</li>
</ul>

<h3>7. Corner Dose — Mouse-Bite Physics</h3>
<p>At convex corners, light diffracts from two perpendicular edges simultaneously.
The additional local exposure is proportional to the product of orthogonal
intensity gradients:</p>
<div class="eq">ΔE ∝ γ_c · max(D/D₀ − 1, 0)^1.5 · ‖∂ₓI‖ · ‖∂ᵧI‖ / max(‖∂ₓI‖ · ‖∂ᵧI‖)</div>
<p>γ_c (corner sensitivity): 0.65 · 1.0 · 1.5 for Realistic · Lab · Demo mode.
Produces rounded corners and "mouse bites" on square contacts at high dose.</p>

<h3>8. Scumming  (under-development)</h3>
<p>Incompletely dissolved resist leaves a thin residue in cleared areas:</p>
<div class="eq">R += 0.18 · (1 − t/t₀) · (1 − R)     [only when t &lt; t₀]</div>
<p>Peaks at 18 % of resist thickness; vanishes at t = t₀.</p>

<h3>9. Dark-Area Erosion  (over-development)</h3>
<p>Developer slowly attacks unexposed resist:</p>
<div class="eq">R ×= 1 − 0.12 · min(1, (t/t₀ − 1)^0.6)     [only when t &gt; t₀]</div>
<p>Maximum 12 % thinning at 2 × nominal develop time.</p>
</body>"""

        # ── Tab 2: Main Graph Legend ──────────────────────────────────────────
        main_html = self._HELP_CSS + """<body>
<h2>Main Graph — Legend</h2>

<h3>Matrix Layout</h3>
<table>
  <tr><th>Position</th><th>Content</th></tr>
  <tr><td><strong>Col 0 — built-in masks</strong></td>
      <td>Single panel: ideal mask image (white = clear, black = chrome).
          Thin divider lines show quadrant / strip boundaries.
          Red line = current Profile Cut Row.</td></tr>
  <tr><td><strong>Col 0 — GDS / OASIS</strong></td>
      <td>Two stacked panels:<br>
          <b>Full Layer</b> (top) — overview of entire cell; dashed red box
          shows current crop window.<br>
          <b>Crop Region</b> (bottom) — rasterised simulation mask with
          profile-cut line.</td></tr>
  <tr><td><strong>Col 1</strong> — gold border</td>
      <td>Nominal condition (D₀, t₀) — your lab recipe.  Always rendered.</td></tr>
  <tr><td><strong>Split-λ cols</strong> (when enabled)</td>
      <td>i / h / g single-line simulation. Blue / green / red border identifies
          the line.</td></tr>
  <tr><td><strong>Sweep cols</strong></td>
      <td>Dose × develop sweep.  Dose ↑ left→right; develop ↑ top→bottom.</td></tr>
  <tr><td><strong>Bottom row</strong></td>
      <td>1-D profile strips at the Profile Cut Row (see below).</td></tr>
</table>

<h3>Red Horizontal Line on Every Cell</h3>
<p>Marks the <strong>Profile Cut Row</strong> — the y-slice used for all bottom
profile strips.  Drag the slider or click any cell to reposition it.</p>

<h3>Render Styles</h3>
<table>
  <tr><th>Style</th><th>Resist present</th><th>Substrate (cleared)</th><th>Notes</th></tr>
  <tr><td>SEM (grayscale)</td><td>Bright grey (noisy)</td><td>Dark / black</td>
      <td>Grain noise scales with edge gradient; simulates secondary-electron SEM.</td></tr>
  <tr><td>False color</td><td>Amber / gold</td><td>Dark blue</td>
      <td>High contrast; easy to judge CD at a glance.</td></tr>
  <tr><td>Schematic</td><td>Red</td><td>White</td>
      <td>Binary, no noise; ideal for printed handouts or CD measurement by eye.</td></tr>
</table>

<h3>Cell Borders</h3>
<table>
  <tr><th>Border</th><th>Meaning</th></tr>
  <tr><td>Thick gold</td><td>Nominal condition (D₀, t₀)</td></tr>
  <tr><td>Coloured (Pedagogical modes)</td>
      <td>Defect severity — see Process-Window Overlay below</td></tr>
  <tr><td>None / thin</td><td>Normal sweep cell in Realistic mode</td></tr>
</table>

<h3>Profile Strip Row (bottom row)</h3>
<table>
  <tr><th>Element</th><th>Meaning</th></tr>
  <tr><td>Grey fill — leftmost cell</td>
      <td>Mask 1-D profile at cut row.  Height = 1 where chrome is absent
          (clear), 0 where chrome blocks light.</td></tr>
  <tr><td>Gold line — second cell (gold border)</td>
      <td>Nominal resist profile R(x) at D₀, t₀.</td></tr>
  <tr><td>Blue→Red coloured lines</td>
      <td>Resist profile for each develop time.  Blue = shortest; red =
          longest (RdYlBu_r colormap).  Thicker line = nominal develop time.</td></tr>
  <tr><td>Dashed gold overlay</td>
      <td>Nominal resist profile repeated for easy comparison.</td></tr>
  <tr><td>Dotted line (R = 0.5)</td>
      <td>Clearing threshold.  Features are open where R &lt; 0.5.</td></tr>
  <tr><td>Waterfall ridges (Demo mode)</td>
      <td>Stacked filled bands — one per develop time, offset vertically so all
          develop times are visible without overlap.</td></tr>
</table>

<h3>Process-Window Overlay (Pedagogical Modes)</h3>
<p>Each sweep cell is classified by comparing its CD to the nominal cell's CD
along the Profile Cut Row.  Badge text: <em>label / ±CD%</em>.</p>
<table>
  <tr><th>Colour</th><th>Label</th><th>When</th></tr>
  <tr><td><span class="sw" style="background:#22CC55"></span>Green</td>
      <td>Nominal</td><td>CD within ±15 % of target</td></tr>
  <tr><td><span class="sw" style="background:#FFCC00"></span>Yellow</td>
      <td>Marginal</td><td>CD 15–30 % off</td></tr>
  <tr><td><span class="sw" style="background:#FF8800"></span>Orange</td>
      <td>CD loss</td><td>Features narrower than −30 % (over-exposed or over-developed)</td></tr>
  <tr><td><span class="sw" style="background:#FF5500"></span>Red-orange</td>
      <td>Bridging</td><td>Features wider than +30 % (gaps not resolved)</td></tr>
  <tr><td><span class="sw" style="background:#FF44AA"></span>Pink</td>
      <td>Scum</td><td>Residual resist &gt; 8 % in cleared areas (under-developed)</td></tr>
  <tr><td><span class="sw" style="background:#FF2222"></span>Red</td>
      <td>Collapsed</td><td>CD &lt; 10 % of nominal (dissolved) or &gt; 90 % (wafer coated)</td></tr>
  <tr><td><span class="sw" style="background:#888888"></span>Grey</td>
      <td>No pattern</td><td>Entire image is resist</td></tr>
</table>
</body>"""

        # ── Tab 3: Profile Detail Legend ──────────────────────────────────────
        detail_html = self._HELP_CSS + """<body>
<h2>Profile Detail Popup — Legend</h2>
<p>Click any matrix cell to open a four-panel detail view (resizable / maximizable).</p>

<h3>Panel 1 — Selected Cell  (red border)</h3>
<p>Resist image at the clicked dose and develop time.  Two crosshairs show the
extraction positions:</p>
<ul>
  <li><span style="color:#88FF88"><strong>Green horizontal line</strong></span> —
      Profile Cut Row (same position as the red line in the main matrix).</li>
  <li><span style="color:#88CCFF"><strong>Blue vertical line</strong></span> —
      Centre column (x = cell width / 2).</li>
</ul>

<h3>Panel 2 — Nominal Reference  (gold border)</h3>
<p>Resist image at recipe conditions (D₀, t₀) with the same crosshairs.
Compare directly with Panel 1 to assess CD change.</p>

<h3>Panel 3 — Horizontal Profile</h3>
<p>1-D cross-section along the Profile Cut Row.  X-axis = position (µm).
Y-axis = 0 (bare substrate) → 1 (full resist thickness).</p>
<table>
  <tr><th>Curve</th><th>Colour / style</th><th>What it shows</th></tr>
  <tr><td>Mask opening</td>
      <td><span class="sw" style="background:#555"></span>Grey fill</td>
      <td>1 where the mask is clear (light passes); 0 where chrome blocks.
          Shows the intended feature geometry at this cut row.</td></tr>
  <tr><td>Aerial exposure</td>
      <td><span class="sw" style="background:#FF9933"></span>Orange dashed</td>
      <td>Normalised optical dose E(x) after diffraction and PAC diffusion,
          before any development threshold.  The roll-off width at mask edges
          reveals the effective PSF blur (σ_eff).</td></tr>
  <tr><td>Clearing threshold</td>
      <td><span class="sw" style="background:#FF4444"></span>Red dotted</td>
      <td>E_th* (normalised).  Resist clears wherever the orange curve is
          <em>above</em> this line.  The threshold drops at longer develop
          time, making clearing easier.</td></tr>
  <tr><td>Nominal resist</td>
      <td><span class="sw" style="background:#F5C518"></span>Gold dashed</td>
      <td>Resist height R(x) at recipe conditions — the target profile.</td></tr>
  <tr><td>Selected resist</td>
      <td><span class="sw" style="background:#FFF;border:1px solid #888"></span>
          White solid</td>
      <td>Resist height R(x) at the clicked dose / develop time.
          Where this is to the <em>left</em> of the gold line, features are
          narrower than nominal (CD loss).  Where it is to the <em>right</em>,
          features are wider (bridging risk).</td></tr>
</table>
<p class="note">Tip: CD is measured at R = 0.5.  Where the white curve never
crosses 0.5 inside the feature opening, that feature has not cleared.</p>

<h3>Panel 4 — Vertical Profile</h3>
<p>Same set of curves taken down the centre column (x = cell width / 2).
Useful for checking line-end shortening or whether isolated contacts are open
all the way through.  No legend is repeated — refer to Panel 3 colours.</p>

<h3>Reading CD Shift</h3>
<p>The width (µm) where R &gt; 0.5 is the simulated critical dimension (CD).
The defect classifier in the main matrix uses the total pixel count at R &gt; 0.5
along the cut row as a CD proxy.  In the profiles you can measure it by reading
where the white curve crosses the 0.5 level on the y-axis.</p>
</body>"""

        # ── Tab 4: GDS / OASIS Import ─────────────────────────────────────────
        gds_html = self._HELP_CSS + """<body>
<h2>GDS / OASIS File Import</h2>

<h3>Loading a file</h3>
<p>Select <b>GDS / OASIS File</b> in the Mask Pattern group, then click
<b>Browse GDS…</b>.  Both GDSII (<code>.gds</code> / <code>.gds2</code>)
and OASIS (<code>.oas</code>) formats are auto-detected from the file
extension — no setting change required.</p>
<p>After loading the path label shows <code>FORMAT · X.XX MB</code>.
Click <b>Stats</b> to compute the OASIS compression ratio vs an equivalent
GDSII file (on demand — may take a few seconds for large chips).</p>

<h3>Cell and Layer selection</h3>
<table>
  <tr><th>Control</th><th>Meaning</th></tr>
  <tr><td>Cell combo</td>
      <td>Top-level cell to simulate.  Auto-populated from the file.
          Choosing a new cell updates the Layer combo and resets the
          crop centre to the cell's bounding-box centre.</td></tr>
  <tr><td>Layer combo</td>
      <td>Layer : datatype pair to simulate.  Format:
          <code>Layer N : DT M</code>.  All layer/DT pairs present in
          the selected cell are listed.  The polarity below says whether
          its polygons are openings or chrome.</td></tr>
  <tr><td>Dark-field</td>
      <td>Drawn polygons = clear openings; everything else is chrome.
          For files drawn as the openings, as UCSB TCR plates are
          (drawn = clear).  The default.</td></tr>
  <tr><td>Light-field</td>
      <td>Inverted: drawn polygons = chrome; everything else is clear.
          For files drawn as the chrome, such as the test GDS below.</td></tr>
</table>

<h3>Crop window</h3>
<p>The simulation cell is 512 × 512 pixels.  You select a square region
of the chip to simulate.</p>
<table>
  <tr><th>Mode</th><th>Pixel scale</th><th>Physics</th></tr>
  <tr><td>Fixed (~25.6 µm)</td>
      <td>50 nm / px</td>
      <td>Fully calibrated — PSF, profile distances, and CD all match
          the physical units shown in the UI.</td></tr>
  <tr><td>Custom N µm</td>
      <td>N / 512 nm / px</td>
      <td>Pattern rescaled to fit.  PSF is computed for the standard
          50 nm/px scale, so it is physically uncalibrated at non-standard
          window sizes.  A warning note is shown in the scale readout.</td></tr>
</table>

<h3>Crop preview dialog</h3>
<p>Click <b>Set Crop Centre from Preview…</b> to open the interactive
dialog.  The preview renders the GDS polygons as vector patches —
no pixelation at any zoom level.</p>

<h4>🔍 Zoom mode (default)</h4>
<ul>
  <li><b>Drag a box</b> → view zooms into that region; previous view is
      pushed onto an undo stack.</li>
  <li><b>Scroll wheel</b> → zoom in / out centred on the cursor.</li>
  <li><b>Double-click</b> → undo one zoom level (pop stack); at the top
      level, resets to the full-cell view.</li>
  <li><b>⌂ Reset button</b> → immediately returns to the full-cell view.</li>
</ul>

<h4>✂ Crop mode</h4>
<ul>
  <li><b>Drag a box</b> → rubber-band is forced square as you drag;
      on release, sets the crop centre and window size from the box.</li>
  <li><b>Click a point</b> → moves the crop centre only (window size
      unchanged).</li>
  <li><b>Close on crop checkbox</b> → auto-closes the dialog after each
      drag so the matrix re-renders immediately.</li>
</ul>
<p>The <span style="color:#FF4444"><b>red rectangle + crosshairs</b></span>
always show the current crop window at any zoom level.</p>

<h3>Saving a crop as OAS + PNG</h3>
<p>The footer button <b>Save crop as OAS + PNG…</b> clips all polygons to
the crop window (boolean intersection via gdstk) and saves:</p>
<ul>
  <li>An OASIS file with a single cell <code>CROP_REGION</code> containing
      only the clipped vector geometry.</li>
  <li>A PNG raster of the simulation mask at 512 × 512 px.</li>
</ul>

<h3>Mask column (main matrix)</h3>
<p>When a GDS layer is active, column 0 shows two stacked panels:</p>
<table>
  <tr><th>Panel</th><th>Content</th></tr>
  <tr><td><b>Full Layer</b> (top)</td>
      <td>1024 px overview of the entire loaded cell.  A dashed red
          rectangle marks the current crop window position so you can
          see at a glance which region is being simulated.</td></tr>
  <tr><td><b>Crop Region</b> (bottom)</td>
      <td>The rasterised simulation mask at CELL_PX resolution — exactly
          what the resist physics model uses.  The red profile-cut line
          is drawn here as for built-in masks.</td></tr>
</table>

<h3>Generating a test GDS file</h3>
<p>Run <code>python generate_test_gds.py</code> to create
<code>test_files/test_mask.gds</code> with three cells for testing.
Its polygons are the <b>chrome</b>, so load it with <b>Light-field</b>
polarity; with Dark-field every cell prints inverted.</p>
<table>
  <tr><th>Cell</th><th>Content</th></tr>
  <tr><td>MIXED_MASK</td>
      <td>100 × 100 µm 4-quadrant pattern of chrome bars and contact-hole
          rails (mirrors the built-in mixed mask for comparison).</td></tr>
  <tr><td>SQUARES_GRID</td>
      <td>5 × 5 grid of chrome squares, 0.5 → 8 µm.</td></tr>
  <tr><td>LS_ARRAY</td>
      <td>Five L/S pitches (0.5 / 1 / 2 / 4 / 8 µm), 150 µm wide.</td></tr>
</table>
</body>"""

        for title, html in [
            ("Physical Theory",       theory_html),
            ("Main Graph Legend",     main_html),
            ("Profile Detail Legend", detail_html),
            ("GDS / OASIS Import",    gds_html),
        ]:
            browser = QTextBrowser()
            browser.setOpenExternalLinks(False)
            browser.setHtml(html)
            tabs.addTab(browser, title)

        lay.addWidget(tabs)
        dlg.exec()

    def _show_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("About")
        dlg.setFixedSize(420, 200)
        lay = QVBoxLayout(dlg)
        lbl = QLabel(
            "<h3>AZ P4110 / AZ400K Process Window Simulator</h3>"
            "<p>Contact lithography simulation for the MJB3 aligner.</p>"
            "<p>Models: Fresnel diffraction · Broadband Hg illumination<br>"
            "DNQ resist chemistry · Mouse-bite / scumming defect physics</p>"
            "<p>Built with Python · NumPy · SciPy · Matplotlib · PyQt6</p>"
        )
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(lbl)
        ok = QPushButton("OK")
        ok.setFixedWidth(80)
        ok.clicked.connect(dlg.accept)
        lay.addWidget(ok, alignment=Qt.AlignmentFlag.AlignHCenter)
        dlg.exec()


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
