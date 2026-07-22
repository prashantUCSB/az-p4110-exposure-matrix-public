#!/usr/bin/env python3
"""
AZ P4110 / AZ400K (1:4) batch figure generator (CLI, no GUI).
Generates figures/matrix_{sem,color,schematic}.png and mask_reference.png.

For the interactive GUI, run:  python app_gui.py
"""

import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from pathlib import Path

import resist_sim as sim
from mask_usaf import make_usaf_mask

# ── Matrix sweep ──────────────────────────────────────────────────────────────
NOMINAL_DOSE    = sim.DEFAULT_NOMINAL_DOSE   # 90 mJ/cm²  (MJB3 calibration)
NOMINAL_DEVELOP = sim.DEFAULT_NOMINAL_DEV    # 60 s
GAP_UM          = sim.DEFAULT_GAP_UM         # 2 µm mask-wafer gap
E_TH            = sim.DEFAULT_E_TH           # 65 mJ/cm² dose-to-clear
DOSES           = [30,  60, 90, 150]   # columns (centred on 90 mJ/cm²)
DEVELOP_TIMES   = [20,  45, 60,  90]   # rows (top = under)


# ── Figure builder ────────────────────────────────────────────────────────────

def build_matrix_figure(style: str, mask: np.ndarray,
                        rng: np.random.Generator, out: Path):
    render_fn = sim.RENDERERS[style]
    bg        = sim.STYLE_BG[style]
    txt       = sim.STYLE_TXT[style]
    n_row, n_col = len(DEVELOP_TIMES), len(DOSES)

    fig, axes = plt.subplots(
        n_row, n_col,
        figsize=(n_col * 2.4 + 2.2, n_row * 2.4 + 2.4),
        gridspec_kw={"wspace": 0.05, "hspace": 0.07},
    )
    fig.patch.set_facecolor(bg)

    for ri, dev in enumerate(DEVELOP_TIMES):
        for ci, dose in enumerate(DOSES):
            ax     = axes[ri, ci]
            resist = sim.simulate(mask, dose, dev,
                                  nominal_dose=NOMINAL_DOSE,
                                  nominal_develop=NOMINAL_DEVELOP,
                                  gap_um=GAP_UM, e_th=E_TH)
            img    = render_fn(resist, rng=rng)
            ax.imshow(img, interpolation="nearest", aspect="equal")
            ax.set_xticks([])
            ax.set_yticks([])

            is_nom = (dose == NOMINAL_DOSE and dev == NOMINAL_DEVELOP)
            sc = "#F5C518" if is_nom else ("none" if style != "Schematic" else "#CCCCCC")
            lw = 2.8 if is_nom else (0.5 if style == "Schematic" else 0)
            for sp in ax.spines.values():
                sp.set_edgecolor(sc)
                sp.set_linewidth(lw)

            if ri == 0:
                tag = f"{dose} mJ/cm²" + ("\n[nominal]" if dose == NOMINAL_DOSE else "")
                ax.set_title(tag, fontsize=8.5, color=txt, pad=3,
                             fontweight="bold" if dose == NOMINAL_DOSE else "normal")
            if ci == 0:
                tag = f"{dev} s" + (" [nom.]" if dev == NOMINAL_DEVELOP else "")
                ax.set_ylabel(tag, fontsize=8.5, color=txt, labelpad=3,
                              fontweight="bold" if dev == NOMINAL_DEVELOP else "normal")

    fig.text(0.52, 0.005, "UV Exposure Dose  (under-exposed ←→ over-exposed)",
             ha="center", va="bottom", fontsize=10, fontweight="bold", color=txt)
    fig.text(0.012, 0.50, "Development Time  (under ↑  ↓ over)",
             va="center", ha="left", fontsize=10, fontweight="bold",
             rotation="vertical", color=txt)

    leg_patches = [mpatches.Patch(color=c, label=l)
                   for c, l in sim.LEGEND_COLORS[style]]
    fig.legend(handles=leg_patches, loc="lower right", fontsize=8,
               facecolor="#222" if style != "Schematic" else "#E4E5E6",
               edgecolor="#555", labelcolor=txt, framealpha=0.9)

    fig.text(0.14, 0.005,
             "TL: 2µm L/S  TR: 2µm contacts  BL: 1µm L/S  BR: 1µm contacts",
             ha="left", va="bottom", fontsize=6.5, color=txt, alpha=0.75,
             fontfamily="monospace")

    fig.suptitle(
        f"AZ P4110 / AZ400K (1:4)  ·  {style}\n"
        f"Nominal: {NOMINAL_DOSE} mJ/cm², {NOMINAL_DEVELOP} s",
        fontsize=12, fontweight="bold", color=txt, y=0.995,
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"  saved -> {out}")


def build_mask_reference(mask: np.ndarray, out: Path):
    nominal = sim.simulate(mask, NOMINAL_DOSE, NOMINAL_DEVELOP,
                           gap_um=GAP_UM, e_th=E_TH)
    fig, axes = plt.subplots(1, 2, figsize=(8, 4.2),
                              gridspec_kw={"wspace": 0.08})
    fig.patch.set_facecolor("#111111")

    mask_rgb = (np.stack([mask, mask, mask], axis=-1) * 255).astype(np.uint8)
    axes[0].imshow(mask_rgb, interpolation="nearest", aspect="equal")
    axes[0].set_title("Ideal Mask (dark-field)\nwhite=clear, black=chrome",
                      color="white", fontsize=9)

    axes[1].imshow(sim.render_color(nominal), interpolation="nearest", aspect="equal")
    axes[1].set_title(f"Nominal  ({NOMINAL_DOSE} mJ/cm², {NOMINAL_DEVELOP} s)",
                      color="white", fontsize=9)

    for ax in axes:
        ax.set_xticks([])
        ax.set_yticks([])

    h, w = mask.shape
    for label, x, y in [
        ("2µm L/S",       w * 0.25, h * 0.25),
        ("1µm L/S",       w * 0.25, h * 0.75),
        ("2µm contacts",  w * 0.75, h * 0.25),
        ("1µm contacts",  w * 0.75, h * 0.75),
    ]:
        axes[0].text(x, y, label, ha="center", va="center",
                     fontsize=7, color="red", fontweight="bold",
                     bbox=dict(facecolor="black", alpha=0.55, pad=1.5, edgecolor="none"))

    fig.suptitle("AZ P4110 — Mask Pattern Reference",
                 color="white", fontsize=11, fontweight="bold")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"  saved -> {out}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    figures = Path("figures")
    figures.mkdir(exist_ok=True)
    mask = sim.make_mixed_mask()
    rng  = np.random.default_rng(42)

    print("Generating batch figures (mixed mask)…")
    for style in sim.RENDERERS:
        fname = style.lower().replace(" ", "_").replace("(", "").replace(")", "")
        build_matrix_figure(style, mask, rng, figures / f"matrix_{fname}.png")
    build_mask_reference(mask, figures / "mask_reference.png")

    print("\nGenerating USAF mask reference…")
    usaf = make_usaf_mask(sim.CELL_PX, sim.PIXEL_UM, groups=(-2, -1, 0, 1, 2, 3))
    build_mask_reference(usaf, figures / "mask_reference_usaf.png")

    print("Done.")


if __name__ == "__main__":
    main()
