"""
Analysis panels for the right-side tab strip.

AnalysisPanel : Bossung curve + H-D curve + resist cross-section (3 view modes)
ContourPanel  : CD deviation contourf over (dose, develop) space
TornadoPanel  : Sensitivity / tornado chart — which parameter moves CD most?
"""

from __future__ import annotations

import math
import numpy as np
from scipy.ndimage import gaussian_filter

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSizePolicy, QSplitter, QProgressBar,
)
from PyQt6.QtCore import Qt

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.colors as mcolors
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401 — registers 3D projection

import resist_sim as sim


# ── Helper ────────────────────────────────────────────────────────────────────

def _cd_nm(resist: np.ndarray, cut_row: int) -> float:
    return float(sim.compute_cd(resist, cut_row) * sim.PIXEL_UM * 1000)


def _simulate_fast(sp: dict, dose: float, develop: float) -> np.ndarray:
    """Simulate with current params — no bake or HMDS (for analysis only)."""
    return sim.simulate(
        sp["mask"], dose, develop,
        nominal_dose=sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE),
        nominal_develop=sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV),
        gap_um=sp.get("gap_um",                sim.DEFAULT_GAP_UM),
        e_th=sp.get("e_th",                    sim.DEFAULT_E_TH),
        wavelength_um=sp.get("wavelength_um",  sim.WAVELENGTH_UM),
        resist_sharpness=sp.get("resist_sharpness", sim.RESIST_SHARPNESS),
        corner_sensitivity=sp.get("corner_sensitivity", sim.CORNER_SENSITIVITY),
        diffusion_sigma_px=sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX),
        spectral_lines=sp.get("spectral_lines"),
        broadband_sensor=sp.get("broadband_sensor", True),
        standing_wave_R=sp.get("standing_wave_R", 0.0),
    )


# ── Base panel ────────────────────────────────────────────────────────────────

class _BasePanel(QWidget):
    def __init__(self):
        super().__init__()
        self._sp: dict = {}
        self._dirty = True

    def refresh(self, sp: dict):
        self._sp = sp
        self._dirty = True
        if self.isVisible():
            self._render()

    def showEvent(self, event):
        super().showEvent(event)
        if self._dirty and self._sp:
            self._render()

    def _render(self):
        raise NotImplementedError

    @staticmethod
    def _style_ax(ax, bg="#1A1A1A", fg="#CCCCCC"):
        ax.set_facecolor(bg)
        ax.tick_params(colors=fg, labelsize=9)
        for sp in ax.spines.values():
            sp.set_edgecolor("#444")
        ax.xaxis.label.set_color(fg)
        ax.yaxis.label.set_color(fg)
        ax.title.set_color(fg)
        ax.grid(color="#2A2A2A", lw=0.5, alpha=0.7)


# ─────────────────────────────────────────────────────────────────────────────
# AnalysisPanel: Bossung + H-D + cross-section
# ─────────────────────────────────────────────────────────────────────────────

class AnalysisPanel(_BasePanel):
    """
    Three sub-panels arranged top/bottom-left/bottom-right:
      • Bossung curve  — CD vs. dose (blue) + CD vs. develop (orange) with tolerance bands
      • H-D curve      — log(dose) vs. normalized remaining resist thickness
      • Cross-section  — lateral resist profile with selectable view mode
    """

    XSEC_MODES = ["2D profile (filled)", "3D surface", "SEM cross-section"]

    def __init__(self):
        super().__init__()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Controls row
        ctrl = QWidget()
        ctrl_h = QHBoxLayout(ctrl)
        ctrl_h.setContentsMargins(6, 4, 6, 2)
        ctrl_h.setSpacing(8)
        ctrl_h.addWidget(QLabel("Cross-section view:"))
        self._xsec_combo = QComboBox()
        self._xsec_combo.addItems(self.XSEC_MODES)
        self._xsec_combo.currentIndexChanged.connect(self._on_xsec_mode)
        ctrl_h.addWidget(self._xsec_combo)
        refresh_btn = QPushButton("↺ Refresh")
        refresh_btn.setFixedHeight(24)
        refresh_btn.clicked.connect(lambda: setattr(self, "_dirty", True) or self._render())
        ctrl_h.addWidget(refresh_btn)
        ctrl_h.addStretch()
        root.addWidget(ctrl)

        # Two figures: top (Bossung) + bottom split (H-D | x-section)
        self._fig_top = Figure(facecolor="#111111", figsize=(7, 3.2))
        self._canvas_top = FigureCanvas(self._fig_top)
        self._canvas_top.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Expanding)

        self._fig_bot = Figure(facecolor="#111111", figsize=(7, 3.2))
        self._canvas_bot = FigureCanvas(self._fig_bot)
        self._canvas_bot.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Expanding)

        vsplit = QSplitter(Qt.Orientation.Vertical)
        vsplit.addWidget(self._canvas_top)
        vsplit.addWidget(self._canvas_bot)
        vsplit.setSizes([400, 400])
        root.addWidget(vsplit, 1)

    def _on_xsec_mode(self):
        self._dirty = True
        if self.isVisible() and self._sp:
            self._render()

    def _render(self):
        if not self._sp or self._sp.get("mask") is None:
            return
        sp      = self._sp
        self._dirty = False
        nom_d   = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
        nom_t   = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)
        e_th    = sp.get("e_th",            sim.DEFAULT_E_TH)
        cut_row = sp.get("cut_row",         sim.CELL_PX // 4)
        mask    = sp["mask"]

        # ── Bossung curves ────────────────────────────────────────────────────
        n_pts   = 24
        doses   = np.linspace(nom_d * 0.40, nom_d * 2.20, n_pts)
        develops = np.linspace(nom_t * 0.25, nom_t * 2.80, n_pts)

        cd_vs_dose = np.array([
            _cd_nm(_simulate_fast(sp, d, nom_t), cut_row) for d in doses])
        cd_vs_dev = np.array([
            _cd_nm(_simulate_fast(sp, nom_d, t), cut_row) for t in develops])

        nom_cd    = _cd_nm(_simulate_fast(sp, nom_d, nom_t), cut_row)
        tol10     = nom_cd * 0.10
        tol20     = nom_cd * 0.20

        self._fig_top.clear()
        self._fig_top.patch.set_facecolor("#111111")

        # Dual x-axis: top=dose, bottom=develop
        ax1 = self._fig_top.add_subplot(111)
        ax2 = ax1.twiny()

        l1, = ax1.plot(doses, cd_vs_dose, color="#5599FF", lw=2.0,
                       label="CD vs. dose  (t = nominal)")
        l2, = ax2.plot(develops, cd_vs_dev, color="#FF9933", lw=2.0,
                       ls="--", label="CD vs. develop  (D = nominal)")

        ax1.axhline(nom_cd,        color="#F5C518", lw=1.2, ls="-",
                    alpha=0.8, label=f"Nominal CD = {nom_cd:.0f} nm")
        ax1.axhspan(nom_cd - tol10, nom_cd + tol10,
                    color="#22CC55", alpha=0.10, label="±10% window")
        ax1.axhspan(nom_cd - tol20, nom_cd + tol20,
                    color="#FFCC00", alpha=0.06, label="±20% window")

        ax1.axvline(nom_d, color="#5599FF", lw=0.8, ls=":",  alpha=0.55)
        ax2.axvline(nom_t, color="#FF9933", lw=0.8, ls=":", alpha=0.55)

        self._style_ax(ax1)
        ax1.set_xlabel("Dose (mJ/cm²)", fontsize=10)
        ax1.set_ylabel("CD (nm)", fontsize=10)
        ax1.set_title("Bossung Curves — CD vs. Dose (blue) & CD vs. Develop (orange dashed)",
                      fontsize=10, pad=4)

        ax2.set_xlabel("Develop time (s)", color="#FF9933", fontsize=10)
        ax2.tick_params(colors="#FF9933", labelsize=9)
        ax2.spines["top"].set_edgecolor("#FF9933")

        lines = [l1, l2]
        labels = [l.get_label() for l in lines]
        ax1.legend(lines, labels, fontsize=8, loc="lower right",
                   facecolor="#1A1A1A", edgecolor="#444", labelcolor="#CCCCCC",
                   framealpha=0.9)

        self._fig_top.tight_layout(pad=0.8)
        self._canvas_top.draw_idle()

        # ── H-D curve + cross-section (bottom fig) ────────────────────────────
        self._fig_bot.clear()
        self._fig_bot.patch.set_facecolor("#111111")

        # H-D curve (left half)
        ax_hd  = self._fig_bot.add_subplot(1, 2, 1)
        flood  = np.ones((sim.CELL_PX, sim.CELL_PX), dtype=np.float32)
        dose_range = np.geomspace(max(e_th * 0.20, 5), e_th * 4.0, 30)
        # Use a 1D uniform exposure for H-D; simulate returns mean thickness
        hd_thick = []
        for d in dose_range:
            r = _simulate_fast(sp, d, nom_t)
            hd_thick.append(float(r.mean()))
        hd_thick = np.array(hd_thick)

        ax_hd.semilogx(dose_range, hd_thick, color="#66AAFF", lw=2.2)
        # Mark E_th at 0.5 thickness
        ax_hd.axhline(0.5, color="#FF4444", lw=1.2, ls=":", alpha=0.7,
                      label="50 % thickness")
        ax_hd.axvline(e_th, color="#F5C518", lw=1.0, ls="--", alpha=0.8,
                      label=f"E_th = {e_th:.0f} mJ/cm²")

        # Estimate γ_resist from slope at 0.5 thickness
        mid_idx = int(np.argmin(np.abs(hd_thick - 0.5)))
        if 1 <= mid_idx <= len(dose_range) - 2:
            dy = hd_thick[mid_idx + 1] - hd_thick[mid_idx - 1]
            dx = (math.log10(dose_range[mid_idx + 1]) -
                  math.log10(dose_range[mid_idx - 1]))
            gamma_r = abs(dy / dx) if dx != 0 else 0
            ax_hd.text(0.97, 0.03, f"γ_resist ≈ {gamma_r:.1f}",
                       transform=ax_hd.transAxes, ha="right", va="bottom",
                       fontsize=9, color="#FFCC00",
                       bbox=dict(facecolor="#1A1A1A", alpha=0.8, pad=3,
                                 edgecolor="#444"))

        self._style_ax(ax_hd)
        ax_hd.set_xlabel("log₁₀(Dose)  (mJ/cm²)", fontsize=9)
        ax_hd.set_ylabel("Normalised remaining resist thickness", fontsize=9)
        ax_hd.set_title("H-D Sensitivity Curve  (flood exposure)", fontsize=9, pad=4)
        ax_hd.legend(fontsize=8, facecolor="#1A1A1A", edgecolor="#444",
                     labelcolor="#CCCCCC", loc="lower left")
        ax_hd.set_ylim(-0.05, 1.15)

        # Cross-section (right half)
        mode = self._xsec_combo.currentIndex()
        nom_r = _simulate_fast(sp, nom_d, nom_t)
        x_um  = np.arange(sim.CELL_PX) * sim.PIXEL_UM

        if mode == 0:
            # 2D filled profile
            ax_xs = self._fig_bot.add_subplot(1, 2, 2)
            profile     = nom_r[cut_row, :]
            mask_1d     = mask[cut_row, :]
            aerial, thr = sim.get_aerial_and_threshold(
                mask, nom_d, nom_t,
                nominal_dose=nom_d, nominal_develop=nom_t,
                gap_um=sp.get("gap_um", sim.DEFAULT_GAP_UM),
                e_th=sp.get("e_th", sim.DEFAULT_E_TH),
                wavelength_um=sp.get("wavelength_um", sim.WAVELENGTH_UM),
                diffusion_sigma_px=sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX),
                spectral_lines=sp.get("spectral_lines"),
                broadband_sensor=sp.get("broadband_sensor", True))

            ax_xs.fill_between(x_um, profile, 0, color="#D48208",
                               alpha=0.70, label="Resist  (nominal)")
            ax_xs.fill_between(x_um, mask_1d, 0, color="#888888",
                               alpha=0.20, label="Mask opening")
            ax_xs.plot(x_um, aerial, color="#FF9933", lw=1.5, ls="--",
                       alpha=0.80, label="Aerial dose")
            ax_xs.axhline(thr, color="#FF4444", lw=1.2, ls=":", alpha=0.7,
                          label=f"Threshold {thr:.3f}")
            ax_xs.axhline(0.5, color="#888", lw=0.8, ls="-", alpha=0.35)
            self._style_ax(ax_xs)
            ax_xs.set_xlabel("Lateral position (µm)", fontsize=9)
            ax_xs.set_ylabel("Resist height / normalised dose", fontsize=9)
            ax_xs.set_title(f"Cross-section at y = {cut_row * sim.PIXEL_UM:.2f} µm",
                            fontsize=9, pad=4)
            ax_xs.legend(fontsize=7, facecolor="#1A1A1A", edgecolor="#444",
                         labelcolor="#CCCCCC", loc="upper right")
            ax_xs.set_ylim(-0.05, 1.25)
            ax_xs.set_xlim(0, sim.CELL_UM)

        elif mode == 1:
            # 3D surface
            ax_xs = self._fig_bot.add_subplot(1, 2, 2, projection="3d")
            step  = 4   # downsample for speed
            zz    = nom_r[::step, ::step]
            xs    = x_um[::step]
            XX, YY = np.meshgrid(xs, xs)
            ax_xs.plot_surface(XX, YY, zz, cmap="inferno", linewidth=0,
                               antialiased=False, alpha=0.85)
            ax_xs.set_xlabel("X (µm)", fontsize=8, labelpad=1)
            ax_xs.set_ylabel("Y (µm)", fontsize=8, labelpad=1)
            ax_xs.set_zlabel("Resist height", fontsize=8, labelpad=1)
            ax_xs.set_title("3D resist surface — nominal", fontsize=9)
            ax_xs.tick_params(labelsize=7)

        else:
            # SEM-style cross-section: build a synthetic 2D height image
            ax_xs = self._fig_bot.add_subplot(1, 2, 2)
            profile  = nom_r[cut_row, :]
            H_pix    = 80  # vertical pixels in cross-section image
            img      = np.zeros((H_pix, sim.CELL_PX), dtype=np.float32)
            for xi, h in enumerate(profile):
                resist_h = int(round(h * (H_pix - 4)))
                img[:resist_h, xi] = 0.75     # resist interior
            # Edge enhancement
            from scipy.ndimage import sobel
            edge = np.hypot(sobel(img, axis=0), sobel(img, axis=1))
            img  = np.clip(img + edge * 0.5, 0, 1)
            # Add SEM noise
            rng  = np.random.default_rng(42)
            img  = np.clip(img + rng.normal(0, 0.05, img.shape), 0, 1)
            ax_xs.imshow(img, cmap="gray", aspect="auto",
                         extent=[0, sim.CELL_UM, 0, 1],
                         origin="lower", vmin=0, vmax=1)
            ax_xs.set_xlabel("Lateral position (µm)", fontsize=9)
            ax_xs.set_ylabel("Height (normalised)", fontsize=9)
            ax_xs.set_title("Synthetic SEM cross-section  (nominal)", fontsize=9, pad=4)
            self._style_ax(ax_xs)

        self._fig_bot.tight_layout(pad=0.6)
        self._canvas_bot.draw_idle()


# ─────────────────────────────────────────────────────────────────────────────
# ContourPanel: CD deviation contourf over (dose, develop)
# ─────────────────────────────────────────────────────────────────────────────

class ContourPanel(_BasePanel):
    """
    2D contour map of CD deviation (%) from nominal over the (dose, develop) space.
    Contour levels at ±5, ±10, ±20, ±30 % highlight the process window.
    """

    def __init__(self):
        super().__init__()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        ctrl = QWidget()
        ch   = QHBoxLayout(ctrl)
        ch.setContentsMargins(6, 4, 6, 2)
        ch.addWidget(QLabel("Grid resolution:"))
        self._res_combo = QComboBox()
        self._res_combo.addItems(["10×10 (fast)", "15×15", "20×20 (fine)"])
        self._res_combo.currentIndexChanged.connect(
            lambda: setattr(self, "_dirty", True) or (self._render() if self.isVisible() else None))
        ch.addWidget(self._res_combo)
        ref_btn = QPushButton("↺ Recompute")
        ref_btn.setFixedHeight(24)
        ref_btn.clicked.connect(lambda: setattr(self, "_dirty", True) or self._render())
        ch.addWidget(ref_btn)
        ch.addStretch()
        root.addWidget(ctrl)

        self._fig = Figure(facecolor="#111111")
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Expanding)
        root.addWidget(self._canvas, 1)

    def _render(self):
        if not self._sp or self._sp.get("mask") is None:
            return
        sp      = self._sp
        self._dirty = False

        nom_d   = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
        nom_t   = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)
        cut_row = sp.get("cut_row",         sim.CELL_PX // 4)
        doses   = sp.get("doses", [nom_d])
        devs    = sp.get("develops", [nom_t])

        # Extend sweep range by ±50 % for richer contour
        d_lo, d_hi = min(doses) * 0.6, max(doses) * 1.4
        t_lo, t_hi = min(devs)  * 0.5, max(devs)  * 1.6

        n_map  = {0: 10, 1: 15, 2: 20}[self._res_combo.currentIndex()]
        d_grid = np.linspace(d_lo, d_hi, n_map)
        t_grid = np.linspace(t_lo, t_hi, n_map)
        DD, TT = np.meshgrid(d_grid, t_grid)

        nom_cd = _cd_nm(_simulate_fast(sp, nom_d, nom_t), cut_row)
        if nom_cd < 1:
            self._fig.clear()
            ax = self._fig.add_subplot(111)
            ax.text(0.5, 0.5, "Nominal CD = 0 — check mask or cut row",
                    ha="center", va="center", transform=ax.transAxes, color="#FF4444")
            self._canvas.draw_idle()
            return

        CD_pct = np.zeros_like(DD)
        for ri in range(n_map):
            for ci in range(n_map):
                r = _simulate_fast(sp, float(DD[ri, ci]), float(TT[ri, ci]))
                CD_pct[ri, ci] = (_cd_nm(r, cut_row) - nom_cd) / nom_cd * 100

        self._fig.clear()
        self._fig.patch.set_facecolor("#111111")
        ax = self._fig.add_subplot(111)
        ax.set_facecolor("#0A0A0A")

        levels = [-30, -20, -10, -5, 0, 5, 10, 20, 30]
        cmap   = mcolors.LinearSegmentedColormap.from_list(
            "pw", ["#FF2222", "#FF8800", "#FFCC00",
                   "#22CC55", "#22CC55",
                   "#FFCC00", "#FF8800", "#FF2222"], N=256)
        cf = ax.contourf(DD, TT, CD_pct, levels=levels,
                          cmap=cmap, extend="both", alpha=0.85)
        cs = ax.contour(DD, TT, CD_pct, levels=[-10, 10],
                         colors=["#22CC55"], linewidths=1.8)
        ax.clabel(cs, fmt="%+.0f%%", fontsize=9, colors="#22CC55")
        cs2 = ax.contour(DD, TT, CD_pct, levels=[-20, 20],
                          colors=["#FFCC00"], linewidths=1.2, linestyles="--")
        ax.clabel(cs2, fmt="%+.0f%%", fontsize=8, colors="#FFCC00")

        cb = self._fig.colorbar(cf, ax=ax, label="CD deviation (%)")
        cb.ax.yaxis.label.set_color("#CCCCCC")
        cb.ax.tick_params(colors="#CCCCCC", labelsize=9)

        ax.axvline(nom_d, color="#F5C518", lw=1.2, ls="--", alpha=0.7)
        ax.axhline(nom_t, color="#F5C518", lw=1.2, ls="--", alpha=0.7)
        ax.plot(nom_d, nom_t, "y*", ms=14, zorder=6, label="Nominal")

        # Mark sweep grid points
        for d in doses:
            for t in devs:
                ax.plot(d, t, "w+", ms=6, mew=1.0, alpha=0.5, zorder=5)

        self._style_ax(ax)
        ax.set_xlabel("UV Dose (mJ/cm²)", fontsize=11)
        ax.set_ylabel("Develop Time (s)", fontsize=11)
        ax.set_title(f"Process Window Contour  —  nominal CD = {nom_cd:.0f} nm\n"
                     f"Green = ±10%  ·  Yellow dashed = ±20%  ·  ★ = nominal  ·  + = sweep grid",
                     fontsize=10, color="#CCCCCC", pad=6)
        ax.legend(fontsize=9, loc="upper right",
                  facecolor="#1A1A1A", edgecolor="#444", labelcolor="#CCCCCC")

        self._fig.tight_layout(pad=0.8)
        self._canvas.draw_idle()


# ─────────────────────────────────────────────────────────────────────────────
# TornadoPanel: sensitivity / tornado chart
# ─────────────────────────────────────────────────────────────────────────────

class TornadoPanel(_BasePanel):
    """
    Horizontal bar chart showing how much each process parameter changes CD
    when perturbed ±20 % from its current value.  Bars sorted by total |ΔCD|.
    """

    def __init__(self):
        super().__init__()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        ctrl  = QWidget()
        ch    = QHBoxLayout(ctrl)
        ch.setContentsMargins(6, 4, 6, 2)
        ch.addWidget(QLabel("Perturbation:"))
        self._pct_combo = QComboBox()
        self._pct_combo.addItems(["±10%", "±20%", "±30%"])
        self._pct_combo.setCurrentIndex(1)
        self._pct_combo.currentIndexChanged.connect(
            lambda: setattr(self, "_dirty", True) or (self._render() if self.isVisible() else None))
        ch.addWidget(self._pct_combo)
        ref_btn = QPushButton("↺ Recompute")
        ref_btn.setFixedHeight(24)
        ref_btn.clicked.connect(lambda: setattr(self, "_dirty", True) or self._render())
        ch.addWidget(ref_btn)
        ch.addStretch()
        root.addWidget(ctrl)

        self._fig = Figure(facecolor="#111111")
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Expanding)
        root.addWidget(self._canvas, 1)

    def _render(self):
        if not self._sp or self._sp.get("mask") is None:
            return
        sp      = self._sp
        self._dirty = False

        pct     = [0.10, 0.20, 0.30][self._pct_combo.currentIndex()]
        nom_d   = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
        nom_t   = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)
        cut_row = sp.get("cut_row",         sim.CELL_PX // 4)

        nom_cd = _cd_nm(_simulate_fast(sp, nom_d, nom_t), cut_row)

        # Parameter definitions: (label, key, base_value, scale_factor)
        params = [
            ("Dose D₀",         "nominal_dose",     nom_d),
            ("Develop t₀",      "nominal_develop",   nom_t),
            ("E_th",            "e_th",             sp.get("e_th", sim.DEFAULT_E_TH)),
            ("γ (sharpness)",   "resist_sharpness", sp.get("resist_sharpness", sim.RESIST_SHARPNESS)),
            ("Gap (PSF)",       "gap_um",           sp.get("gap_um", sim.DEFAULT_GAP_UM)),
            ("σ_diff",          "diffusion_sigma_px", sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX)),
        ]

        lo_cds, hi_cds, labels = [], [], []
        for lbl, key, base in params:
            lo_val = base * (1 - pct)
            hi_val = base * (1 + pct)
            sp_lo  = {**sp, key: lo_val}
            sp_hi  = {**sp, key: hi_val}
            # For dose/develop we vary the condition, not the model param
            if key == "nominal_dose":
                lo_cd = _cd_nm(_simulate_fast(sp, lo_val, nom_t), cut_row)
                hi_cd = _cd_nm(_simulate_fast(sp, hi_val, nom_t), cut_row)
            elif key == "nominal_develop":
                lo_cd = _cd_nm(_simulate_fast(sp, nom_d, lo_val), cut_row)
                hi_cd = _cd_nm(_simulate_fast(sp, nom_d, hi_val), cut_row)
            else:
                lo_cd = _cd_nm(_simulate_fast(sp_lo, nom_d, nom_t), cut_row)
                hi_cd = _cd_nm(_simulate_fast(sp_hi, nom_d, nom_t), cut_row)
            lo_cds.append(lo_cd - nom_cd)
            hi_cds.append(hi_cd - nom_cd)
            labels.append(lbl)

        # Sort by total range
        total = [abs(h) + abs(l) for h, l in zip(hi_cds, lo_cds)]
        order = np.argsort(total)

        self._fig.clear()
        self._fig.patch.set_facecolor("#111111")
        ax = self._fig.add_subplot(111)
        ax.set_facecolor("#1A1A1A")

        y_pos = np.arange(len(order))
        for yi, oi in enumerate(order):
            lo, hi = lo_cds[oi], hi_cds[oi]
            ax.barh(yi, hi, left=0, color="#5599FF", alpha=0.80, height=0.5,
                    label="+perturbation" if yi == 0 else "")
            ax.barh(yi, lo, left=0, color="#FF6644", alpha=0.80, height=0.5,
                    label="−perturbation" if yi == 0 else "")
            ax.text(max(hi, 0) + 2, yi, f"+{hi:+.0f} nm", va="center",
                    fontsize=8, color="#5599FF")
            ax.text(min(lo, 0) - 2, yi, f"{lo:+.0f} nm", va="center",
                    ha="right", fontsize=8, color="#FF6644")

        ax.set_yticks(y_pos)
        ax.set_yticklabels([labels[i] for i in order], fontsize=10)
        ax.axvline(0, color="#888", lw=1.2)
        ax.set_xlabel("ΔCD from nominal (nm)", fontsize=11)
        ax.set_title(f"Sensitivity Analysis — {int(pct*100)}% perturbation of each parameter\n"
                     f"Nominal CD = {nom_cd:.0f} nm  ·  Blue = high end, Red = low end",
                     fontsize=10, color="#CCCCCC", pad=6)
        self._style_ax(ax)
        ax.legend(fontsize=9, facecolor="#1A1A1A", edgecolor="#444",
                  labelcolor="#CCCCCC", loc="lower right")

        self._fig.tight_layout(pad=0.8)
        self._canvas.draw_idle()
