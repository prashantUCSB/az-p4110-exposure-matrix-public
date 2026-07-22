"""
AZ P4110 H-D Contrast Curve — clean student version.
Zone-based layout: every label has its own non-overlapping region.
"""
import matplotlib
matplotlib.use("Agg")
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from matplotlib.lines import Line2D

# ── Model (from resist_sim.py) ────────────────────────────────────────────────
E_TH = 65.0; E_NOM = 90.0; T_NOM = 60.0; DEV_EXP = 0.40; GAMMA = 12.0; T0 = 4.0

DOSE = np.logspace(np.log10(10), np.log10(220), 600)

def hd(d, dev):
    thr = (E_TH / E_NOM) * (T_NOM / dev) ** DEV_EXP
    return (1.0 - 1.0 / (1.0 + np.exp(-GAMMA * (d / E_NOM - thr)))) * T0

# ── Student doses & fit ───────────────────────────────────────────────────────
DOSE_PTS  = np.array([30., 50., 70., 110.])
THICK_PTS = hd(DOSE_PTS, 60)
IN_FIT    = (THICK_PTS > 0.10 * T0) & (THICK_PTS < 0.90 * T0)

sl, ic = np.polyfit(np.log10(DOSE_PTS[IN_FIT]), THICK_PTS[IN_FIT], 1)
log_eth = -ic / sl;           eth = 10 ** log_eth
log_ei  = (T0 - ic) / sl;    ei  = 10 ** log_ei
gamma_hd = abs(sl) / T0

fit_lx  = np.linspace(log_ei - 0.04, log_eth + 0.06, 120)
fit_x   = 10 ** fit_lx
fit_y   = np.clip(sl * fit_lx + ic, 0, T0 * 1.05)

# ── Canvas ────────────────────────────────────────────────────────────────────
BG = "#181818"
fig, ax = plt.subplots(figsize=(9.0, 5.5))
fig.patch.set_facecolor(BG); ax.set_facecolor(BG)

# ── Zone 1 (far right): develop-time labels on faint curves ──────────────────
for dev, col, lbl in [(30, "#4488CC", "30 s"), (90, "#33AA66", "90 s")]:
    ax.plot(DOSE, hd(DOSE, dev), color=col, lw=1.0, ls="--", alpha=0.35, zorder=1)
    y_end = float(hd(np.array([210.0]), dev)[0])
    va = "bottom" if dev == 30 else "top"
    dy = 0.07 if dev == 30 else -0.07
    ax.text(214, y_end + dy, lbl, color=col, fontsize=8, alpha=0.65,
            va=va, ha="left", clip_on=False)

# ── Zone 2 (upper-centre): develop-shift arrow ───────────────────────────────
eth_30 = E_TH * (T_NOM / 30) ** DEV_EXP
eth_90 = E_TH * (T_NOM / 90) ** DEV_EXP
ARR_Y  = T0 * 0.79
ax.annotate("", xy=(eth_90, ARR_Y), xytext=(eth_30, ARR_Y),
            arrowprops=dict(arrowstyle="-|>", color="#888888",
                            lw=0.9, mutation_scale=9), zorder=2)
ax.text((eth_30 * eth_90) ** 0.5, ARR_Y + 0.11,
        "longer develop  →  curve shifts left",
        color="#888888", fontsize=7.5, ha="center", va="bottom")

# ── Main 60 s curve ───────────────────────────────────────────────────────────
ax.plot(DOSE, hd(DOSE, 60), color="#E07830", lw=2.6, zorder=3)

# ── Zone 3 (top-left): T₀ reference ─────────────────────────────────────────
ax.axhline(T0, color="#555555", lw=0.7, ls=":", zorder=1)
ax.text(11.5, T0 + 0.07, f"$T_0$ = {T0:.0f} µm  (full thickness)",
        color="#666666", fontsize=8, va="bottom")

# ── Zone 4 (fit line + E markers) ────────────────────────────────────────────
ax.plot(fit_x, fit_y, color="#FFD740", lw=2.0, zorder=4)

# E_th: triangle below the x-axis, label centred on it
ax.plot(eth, 0, "v", ms=9, color="#FFD740", zorder=5, clip_on=False)
ax.axvline(eth, color="#FFD740", lw=0.8, ls=":", alpha=0.5, zorder=3)
ax.text(eth, -0.34, f"$E_{{th}}$ = {eth:.0f} mJ/cm²",
        color="#FFD740", fontsize=9, ha="center", va="top",
        fontweight="bold", clip_on=False)

# ── Zone 5 (lower-right): γ extraction box ───────────────────────────────────
ax.text(130, 1.65,
        f"From the fit line:\n"
        f"  slope = {sl:.1f} µm / decade\n"
        f"  $\\gamma$ = |slope| / $T_0$\n"
        f"       = {abs(sl):.1f} / {T0:.0f}  =  {gamma_hd:.1f}",
        color="#FFD740", fontsize=8.5, va="top", ha="left", zorder=6,
        bbox=dict(boxstyle="round,pad=0.4", fc="#181818", ec="#665500",
                  lw=0.9, alpha=0.95))

# ── Zone 6 (data points): circles + dose labels above, thickness right ────────
for dose, thick, used in zip(DOSE_PTS, THICK_PTS, IN_FIT):
    fc  = "#FFFFFF" if used else "#555555"
    ec  = "#FFD740" if used else "#444444"
    ax.plot(dose, thick, "o", ms=13, color=fc, mec=ec, mew=1.8, zorder=7)

    # Dose label above circle — stagger "30" to avoid T₀ line
    label_y = thick + (0.25 if dose > 30 else 0.22)
    ax.text(dose, label_y, f"{dose:.0f} mJ/cm²",
            color=fc, fontsize=8.2, ha="center", va="bottom", fontweight="bold")

    # Profilometer readout: right of circle, transition points only
    if used:
        ax.text(dose * 1.07, thick, f"{thick:.2f} µm",
                color="#CCCCCC", fontsize=8, va="center", ha="left")

# ── Zone 7 (lower-left): legend ──────────────────────────────────────────────
handles = [
    Line2D([0],[0], color="#E07830", lw=2.5, label="60 s develop (your run)"),
    Line2D([0],[0], color="#4488CC", lw=1.0, ls="--", alpha=0.6, label="30 s develop"),
    Line2D([0],[0], color="#33AA66", lw=1.0, ls="--", alpha=0.6, label="90 s develop"),
    Line2D([0],[0], color="#FFD740", lw=2.0, label="Linear fit → $E_{th}$, $\\gamma$"),
    Line2D([0],[0], marker="o", ms=9, color="#FFFFFF", mec="#FFD740", mew=1.5,
           ls="none", label="In transition — include in fit"),
    Line2D([0],[0], marker="o", ms=9, color="#555555", mec="#444444", mew=1.5,
           ls="none", label="Plateau / cleared — exclude from fit"),
]
ax.legend(handles=handles, fontsize=7.8, framealpha=0.3, edgecolor="#555555",
          labelcolor="#CCCCCC", loc="lower left", handlelength=1.6,
          borderpad=0.7, labelspacing=0.45)

# ── Axes ──────────────────────────────────────────────────────────────────────
ax.set_xscale("log")
ax.set_xlim(10, 220)
ax.set_ylim(-0.50, T0 * 1.20)
ax.xaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:.0f}"))
ax.set_xticks([10, 20, 30, 50, 70, 100, 150, 200])
for sp in ax.spines.values():
    sp.set_edgecolor("#444444")
ax.tick_params(colors="#CCCCCC", labelsize=8.5)
ax.set_xlabel("Flood dose  (mJ/cm²)  —  log scale", color="#CCCCCC", fontsize=10)
ax.set_ylabel("Remaining resist thickness  (µm)\n[profilometer step height vs bare Si]",
              color="#CCCCCC", fontsize=9.5)
ax.set_title("AZ P4110  —  H-D Contrast Curve\n"
             "Fit the linear transition region to extract  $E_{th}$  (dose-to-clear)  "
             "and  $\\gamma$  (contrast)",
             color="#EEEEEE", fontsize=10, pad=8)
ax.grid(True, which="both", color="#252525", lw=0.6)

plt.tight_layout()
plt.savefig("hd_curve_az_p4110.png", dpi=180, bbox_inches="tight",
            facecolor=fig.get_facecolor())
print("Saved: hd_curve_az_p4110.png")
