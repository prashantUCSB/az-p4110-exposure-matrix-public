"""
generate_report(sim_params, resist_grids, nom_resist, out_path)

Produces a 4-page PdfPages report:
  Page 1 — full exposure matrix image  (re-renders from stored grids)
  Page 2 — Bossung curves + H-D curve
  Page 3 — Process window contour map
  Page 4 — Parameters table
"""

from __future__ import annotations

import datetime
import math
import os
import numpy as np

import matplotlib
matplotlib.use("Agg")          # headless for PDF generation
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.backends.backend_pdf import PdfPages

import resist_sim as sim


VERSION = "2.0.0"


def generate_report(sim_params: dict,
                    resist_grids: dict,     # {(ri,ci): np.ndarray}
                    nom_resist: np.ndarray | None,
                    out_path: str) -> str:
    """
    Build the 4-page lab report PDF and save to *out_path*.
    Returns *out_path* on success, raises on error.
    """
    sp      = sim_params
    doses   = sp.get("doses",   [sp.get("nominal_dose",   sim.DEFAULT_NOMINAL_DOSE)])
    devs    = sp.get("develops",[sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)])
    nom_d   = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
    nom_t   = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)
    cut_row = sp.get("cut_row",         sim.CELL_PX // 4)

    def _cd_nm(resist: np.ndarray) -> float:
        return float(sim.compute_cd(resist, cut_row) * sim.PIXEL_UM * 1000)

    def _sim(dose, develop):
        return sim.simulate(
            sp["mask"], dose, develop,
            nominal_dose=nom_d, nominal_develop=nom_t,
            gap_um=sp.get("gap_um", sim.DEFAULT_GAP_UM),
            e_th=sp.get("e_th", sim.DEFAULT_E_TH),
            wavelength_um=sp.get("wavelength_um", sim.WAVELENGTH_UM),
            resist_sharpness=sp.get("resist_sharpness", sim.RESIST_SHARPNESS),
            corner_sensitivity=sp.get("corner_sensitivity", sim.CORNER_SENSITIVITY),
            diffusion_sigma_px=sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX),
            spectral_lines=sp.get("spectral_lines"),
            broadband_sensor=sp.get("broadband_sensor", True),
            standing_wave_R=sp.get("standing_wave_R", 0.0),
        )

    with PdfPages(out_path) as pdf:
        # ── Page 1: Exposure matrix ───────────────────────────────────────────
        n_rows, n_cols = len(devs), len(doses)
        fig1, axes1 = plt.subplots(n_rows, n_cols,
                                   figsize=(max(8.0, n_cols * 1.6),
                                            max(6.0, n_rows * 1.6)),
                                   squeeze=False)
        fig1.patch.set_facecolor("#0B0B0B")
        fig1.suptitle(
            "AZ P4110 / AZ400K Process Window Simulator\n"
            "Exposure Matrix  (full grid)",
            color="white", fontsize=13, fontweight="bold", y=0.98)

        for ri, t in enumerate(reversed(devs)):
            for ci, d in enumerate(doses):
                ax = axes1[ri][ci]
                ax.set_facecolor("#111")
                key = (len(devs) - 1 - ri, ci)
                r   = resist_grids.get(key, _sim(d, t))
                ax.imshow(r, cmap="inferno", vmin=0, vmax=1,
                          origin="upper", aspect="equal", interpolation="nearest")
                ax.set_xticks([]); ax.set_yticks([])
                cd = _cd_nm(r)
                ax.set_title(f"{d:.0f} mJ\n{t:.0f} s\n{cd:.0f} nm",
                             fontsize=6, color="white", pad=1)

        fig1.tight_layout(pad=0.5, rect=[0, 0, 1, 0.96])
        pdf.savefig(fig1, facecolor=fig1.get_facecolor())
        plt.close(fig1)

        # ── Page 2: Bossung + H-D ─────────────────────────────────────────────
        fig2 = plt.figure(figsize=(10, 7))
        fig2.patch.set_facecolor("#0B0B0B")
        fig2.suptitle("Bossung Curves & H-D Resist Sensitivity",
                      color="white", fontsize=13, fontweight="bold")

        ax_boss = fig2.add_subplot(2, 1, 1)
        n_pts   = 20
        dose_range = np.linspace(nom_d * 0.40, nom_d * 2.20, n_pts)
        dev_range  = np.linspace(nom_t * 0.25, nom_t * 2.80, n_pts)
        cd_dose = [_cd_nm(_sim(d, nom_t)) for d in dose_range]
        cd_dev  = [_cd_nm(_sim(nom_d, t)) for t in dev_range]
        nom_cd  = _cd_nm(_sim(nom_d, nom_t))

        ax2 = ax_boss.twiny()
        l1, = ax_boss.plot(dose_range, cd_dose, color="#5599FF", lw=2, label="CD vs. dose")
        l2, = ax2.plot(dev_range,   cd_dev,  color="#FF9933", lw=2, ls="--",
                       label="CD vs. develop")
        ax_boss.axhline(nom_cd, color="#F5C518", lw=1.2, ls="-", alpha=0.8)
        ax_boss.axhspan(nom_cd * 0.90, nom_cd * 1.10, color="#22CC55", alpha=0.10)
        ax_boss.axhspan(nom_cd * 0.80, nom_cd * 1.20, color="#FFCC00", alpha=0.06)
        _style(ax_boss)
        ax_boss.set_xlabel("Dose (mJ/cm²)", color="#AAAAAA")
        ax_boss.set_ylabel("CD (nm)", color="#AAAAAA")
        ax_boss.set_title("Bossung Curves", color="#CCCCCC")
        ax2.set_xlabel("Develop time (s)", color="#FF9933")
        ax2.tick_params(colors="#FF9933")
        ax_boss.legend([l1, l2], ["CD vs. dose", "CD vs. develop"],
                       facecolor="#1A1A1A", edgecolor="#444", labelcolor="#CCCCCC")

        ax_hd = fig2.add_subplot(2, 1, 2)
        e_th  = sp.get("e_th", sim.DEFAULT_E_TH)
        dose_hd = np.geomspace(max(e_th * 0.20, 5), e_th * 4.0, 30)
        thick   = [float(_sim(d, nom_t).mean()) for d in dose_hd]
        ax_hd.semilogx(dose_hd, thick, color="#66AAFF", lw=2)
        ax_hd.axvline(e_th, color="#F5C518", lw=1.2, ls="--", alpha=0.8,
                      label=f"E_th = {e_th:.0f} mJ/cm²")
        ax_hd.axhline(0.5, color="#FF4444", lw=1.2, ls=":", alpha=0.7,
                      label="50 % thickness")
        _style(ax_hd)
        ax_hd.set_xlabel("log₁₀(Dose)  (mJ/cm²)", color="#AAAAAA")
        ax_hd.set_ylabel("Remaining resist (normalised)", color="#AAAAAA")
        ax_hd.set_title("H-D Sensitivity Curve  (flood exposure)", color="#CCCCCC")
        ax_hd.set_ylim(-0.05, 1.15)
        ax_hd.legend(facecolor="#1A1A1A", edgecolor="#444", labelcolor="#CCCCCC")

        fig2.tight_layout(pad=1.0, rect=[0, 0, 1, 0.96])
        pdf.savefig(fig2, facecolor=fig2.get_facecolor())
        plt.close(fig2)

        # ── Page 3: Process window contour ────────────────────────────────────
        fig3 = plt.figure(figsize=(10, 7))
        fig3.patch.set_facecolor("#0B0B0B")
        fig3.suptitle("Process Window Contour Map",
                      color="white", fontsize=13, fontweight="bold")

        ax_c   = fig3.add_subplot(111)
        ax_c.set_facecolor("#0A0A0A")
        n_cont = 12
        d_grid = np.linspace(min(doses) * 0.6, max(doses) * 1.4, n_cont)
        t_grid = np.linspace(min(devs) * 0.5,  max(devs) * 1.6,  n_cont)
        DD, TT = np.meshgrid(d_grid, t_grid)
        CD_pct = np.zeros_like(DD)
        for ri_ in range(n_cont):
            for ci_ in range(n_cont):
                r = _sim(float(DD[ri_, ci_]), float(TT[ri_, ci_]))
                CD_pct[ri_, ci_] = (_cd_nm(r) - nom_cd) / nom_cd * 100 if nom_cd > 0 else 0

        import matplotlib.colors as mcolors
        cmap = mcolors.LinearSegmentedColormap.from_list(
            "pw", ["#FF2222","#FF8800","#FFCC00","#22CC55","#22CC55",
                   "#FFCC00","#FF8800","#FF2222"], N=256)
        levels = [-30, -20, -10, -5, 0, 5, 10, 20, 30]
        cf = ax_c.contourf(DD, TT, CD_pct, levels=levels, cmap=cmap,
                           extend="both", alpha=0.85)
        cs = ax_c.contour(DD, TT, CD_pct, levels=[-10, 10],
                          colors=["#22CC55"], linewidths=2.0)
        ax_c.clabel(cs, fmt="%+.0f%%", fontsize=9, colors="#22CC55")
        cb = fig3.colorbar(cf, ax=ax_c, label="CD deviation (%)")
        cb.ax.yaxis.label.set_color("#CCCCCC")
        cb.ax.tick_params(colors="#CCCCCC")
        ax_c.axvline(nom_d, color="#F5C518", lw=1.2, ls="--", alpha=0.7)
        ax_c.axhline(nom_t, color="#F5C518", lw=1.2, ls="--", alpha=0.7)
        ax_c.plot(nom_d, nom_t, "y*", ms=18, zorder=6, label="Nominal")
        for d in doses:
            for t in devs:
                ax_c.plot(d, t, "w+", ms=8, mew=1.5, alpha=0.7, zorder=5)
        _style(ax_c)
        ax_c.set_xlabel("UV Dose (mJ/cm²)", color="#AAAAAA", fontsize=11)
        ax_c.set_ylabel("Develop Time (s)", color="#AAAAAA", fontsize=11)
        ax_c.set_title(f"CD deviation (%)   nominal CD = {nom_cd:.0f} nm   ★ = nominal",
                       color="#CCCCCC")
        ax_c.legend(facecolor="#1A1A1A", edgecolor="#444", labelcolor="#CCCCCC")

        fig3.tight_layout(pad=1.0, rect=[0, 0, 1, 0.96])
        pdf.savefig(fig3, facecolor=fig3.get_facecolor())
        plt.close(fig3)

        # ── Page 4: Parameters table ──────────────────────────────────────────
        fig4 = plt.figure(figsize=(10, 7))
        fig4.patch.set_facecolor("#0B0B0B")
        fig4.suptitle("Process Parameters Summary",
                      color="white", fontsize=13, fontweight="bold")

        ax_t = fig4.add_subplot(111)
        ax_t.set_facecolor("#0B0B0B")
        ax_t.axis("off")

        rows = [
            ["Parameter",        "Value",     "Units"],
            ["Nominal dose D₀",  f"{nom_d:.1f}", "mJ/cm²"],
            ["Nominal develop t₀",f"{nom_t:.0f}","s"],
            ["E_th (dose-to-clear)", f"{sp.get('e_th', sim.DEFAULT_E_TH):.1f}", "mJ/cm²"],
            ["Resist sharpness γ",   f"{sp.get('resist_sharpness', sim.RESIST_SHARPNESS):.2f}", "—"],
            ["Proximity gap",        f"{sp.get('gap_um', sim.DEFAULT_GAP_UM):.1f}", "µm"],
            ["Diffusion σ",          f"{sp.get('diffusion_sigma_px', sim.DIFFUSION_SIGMA_PX):.1f}","px"],
            ["Wavelength",           f"{sp.get('wavelength_um', sim.WAVELENGTH_UM)*1000:.0f}", "nm"],
            ["Standing wave R",      f"{sp.get('standing_wave_R', 0.0)*100:.0f}", "%"],
            ["Nominal CD",           f"{nom_cd:.0f}", "nm"],
            ["Report date",          datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), ""],
            ["Software version",     VERSION, ""],
        ]

        col_widths = [0.45, 0.30, 0.20]
        x_starts   = [0.03, 0.50, 0.82]
        row_h      = 0.065
        y_top      = 0.90

        for ri, row in enumerate(rows):
            y = y_top - ri * row_h
            bg = "#1A1A1A" if ri % 2 == 0 else "#111111"
            if ri == 0:
                bg = "#2A4060"
            ax_t.add_patch(mpatches.FancyBboxPatch(
                (0.01, y - row_h * 0.85), 0.98, row_h * 0.88,
                boxstyle="round,pad=0.002", facecolor=bg, edgecolor="#333",
                transform=ax_t.transAxes, zorder=1))
            for ci, (cell, xstart) in enumerate(zip(row, x_starts)):
                color = "#FFFFFF" if ri == 0 else "#CCCCCC"
                fw    = "bold" if ri == 0 else "normal"
                ha    = "left"
                ax_t.text(xstart + 0.01, y - row_h * 0.35, cell,
                          transform=ax_t.transAxes, fontsize=11,
                          color=color, fontweight=fw, ha=ha, va="center",
                          zorder=2)

        ax_t.set_xlim(0, 1); ax_t.set_ylim(0, 1)
        fig4.tight_layout(pad=0.5)
        pdf.savefig(fig4, facecolor=fig4.get_facecolor())
        plt.close(fig4)

        # ── PDF metadata ──────────────────────────────────────────────────────
        d = pdf.infodict()
        d["Title"]   = "AZ P4110 / AZ400K Lab Report"
        d["Author"]  = "TCR Exposure Matrix Simulator"
        d["Subject"] = "Photolithography process window analysis"
        d["Keywords"] = "lithography, resist, process window, CD, Bossung"
        d["CreationDate"] = datetime.datetime.now()

    return out_path


def _style(ax, fg="#AAAAAA"):
    ax.set_facecolor("#1A1A1A")
    ax.tick_params(colors=fg, labelsize=9)
    for sp in ax.spines.values():
        sp.set_edgecolor("#444")
    ax.grid(color="#2A2A2A", lw=0.5, alpha=0.6)
