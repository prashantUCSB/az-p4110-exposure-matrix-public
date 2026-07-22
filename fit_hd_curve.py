"""
AZ P4110 — H-D Contrast Curve: Student Data Entry & Fitting
=============================================================

INSTRUCTIONS
------------
1. Edit the three sections marked  ← EDIT  below.

2. DOSE_mJ_cm2   — your exposure doses, one per chip (mJ/cm²).
   THICKNESS_um  — profilometer step height at each dose (µm).
                   Use 0.0 for any chip that cleared completely.

3. T0_UM         — your resist's initial thickness (µm).
                   Best option: step height of a chip exposed at 0 dose
                   (or very low dose that did not clear at all).
                   Alternative: read from the data sheet (~1.2 µm at 4000 rpm).

4. Run the script:
       python fit_hd_curve.py

   Output:
       • Printed E_th and γ values ready to enter into the simulator.
       • hd_fit_student.png  — your data + fit line plotted on the H-D curve.
"""

# ── ① Enter your measurements here ───────────────────────────────────────────

DOSE_mJ_cm2  = [30,   50,   70,   110 ]   # ← EDIT  flood doses (mJ/cm²)
THICKNESS_um = [3.96, 3.52, 1.36, 0.05]   # ← EDIT  step heights (µm)

T0_UM = 4.0   # ← EDIT  initial resist thickness (µm)

# ── ② (Optional) overlay the simulator's model curve ─────────────────────────
# Leave as-is; if resist_sim.py is not found the overlay is silently skipped.
SHOW_MODEL_CURVE = True

# ─────────────────────────────────────────────────────────────────────────────
# No edits needed below this line
# ─────────────────────────────────────────────────────────────────────────────

import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from matplotlib.lines import Line2D

doses  = np.array(DOSE_mJ_cm2,  dtype=float)
thicks = np.array(THICKNESS_um, dtype=float)
fracs  = thicks / T0_UM          # T / T₀

# Classify each point
PLATEAU_THRESH = 0.90             # > 90 % of T₀  → plateau, skip in fit
CLEAR_THRESH   = 0.10             # < 10 % of T₀  → cleared, skip in fit

in_fit   = (fracs >= CLEAR_THRESH) & (fracs <= PLATEAU_THRESH)
plateau  = fracs > PLATEAU_THRESH
cleared  = fracs < CLEAR_THRESH

# ── Linear fit in log₁₀(dose) space ─────────────────────────────────────────
if in_fit.sum() < 2:
    print("\nWARNING: fewer than 2 transition points found.")
    print(f"  Points in transition: {in_fit.sum()}")
    print("  Tip: add more doses between your highest plateau point and your")
    print("  lowest cleared point.  Fitting all points as a fallback.\n")
    fit_mask = np.ones(len(doses), dtype=bool)
else:
    fit_mask = in_fit

lx = np.log10(doses[fit_mask])
ty = thicks[fit_mask]
slope, intercept = np.polyfit(lx, ty, 1)     # µm per decade

log_eth = -intercept / slope                  # T = 0
log_ei  = (T0_UM - intercept) / slope        # T = T₀
eth     = 10 ** log_eth
ei      = 10 ** log_ei
gamma   = abs(slope) / T0_UM                 # H-D contrast

# ── Console output ────────────────────────────────────────────────────────────
sep = "=" * 56
print(f"\n{sep}")
print(f"  AZ P4110  H-D Curve Fit Results")
print(sep)
print(f"  Initial thickness  T0  =  {T0_UM:.2f} um")
print()
print("  Data points:")
for d, t, f, inf, pl, cl in zip(doses, thicks, fracs, in_fit, plateau, cleared):
    tag = "-> transition (included in fit)" if inf else \
          "-> PLATEAU   (excluded -- add doses nearer E_th)" if pl else \
          "-> CLEARED   (excluded)"
    print(f"    {d:6.1f} mJ/cm2  ->  {t:.2f} um  [{f*100:.0f}%]  {tag}")
print()
print(f"  Linear fit through {fit_mask.sum()} point(s):")
print(f"    Dose range used:  {doses[fit_mask].min():.0f} - {doses[fit_mask].max():.0f} mJ/cm2")
print(f"    Slope           = {slope:.1f} um/decade")
print()
print(f"  Extracted parameters")
print(f"  --------------------")
print(f"  E_th  (dose-to-clear)   =  {eth:.0f} mJ/cm2")
print(f"  gamma (resist contrast) =  {gamma:.1f}")
print()
print(f"  -> Enter these into the simulator:")
print(f"       E_th spinbox             : {eth:.0f} mJ/cm2")
print(f"       Resist sharpness (gamma) : {gamma:.1f}")
print(sep + "\n")

# ── Plot ──────────────────────────────────────────────────────────────────────
BG = "#181818"
fig, ax = plt.subplots(figsize=(8.5, 5.2))
fig.patch.set_facecolor(BG); ax.set_facecolor(BG)

# Optional model curve overlay
if SHOW_MODEL_CURVE:
    try:
        import resist_sim as sim
        dose_ax = np.logspace(np.log10(max(8, doses.min() * 0.3)),
                              np.log10(doses.max() * 2.5), 500)
        thr = (sim.DEFAULT_E_TH / sim.DEFAULT_NOMINAL_DOSE) * \
              (sim.DEFAULT_NOMINAL_DEV / sim.DEFAULT_NOMINAL_DEV) ** sim.DEV_EXPONENT
        cleared_model = 1.0 / (1.0 + np.exp(
            -sim.RESIST_SHARPNESS * (dose_ax / sim.DEFAULT_NOMINAL_DOSE - thr)))
        model_thick = (1.0 - cleared_model) * T0_UM
        ax.plot(dose_ax, model_thick, color="#E07830", lw=1.4, ls="--",
                alpha=0.45, zorder=1, label="Simulator model (default params)")
    except ImportError:
        pass

# Fit line — extend from E_i to E_th plus margin
lx_line = np.linspace(log_ei - 0.05, log_eth + 0.08, 120)
ty_line = np.clip(slope * lx_line + intercept, 0, T0_UM * 1.05)
ax.plot(10 ** lx_line, ty_line, color="#FFD740", lw=2.0, zorder=4,
        label="Linear fit (transition points)")

# E_th marker
ax.plot(eth, 0, "v", ms=9, color="#FFD740", zorder=5, clip_on=False)
ax.axvline(eth, color="#FFD740", lw=0.8, ls=":", alpha=0.55, zorder=3)
ax.text(eth, -0.30,
        f"$E_{{th}}$ = {eth:.0f} mJ/cm²",
        color="#FFD740", fontsize=9.5, ha="center", va="top",
        fontweight="bold", clip_on=False)

# γ box — lower right
ax.text(doses.max() * 0.85, T0_UM * 0.45,
        f"slope = {slope:.1f} µm/decade\n"
        f"$\\gamma$ = |slope| / $T_0$\n"
        f"      = {abs(slope):.1f} / {T0_UM:.1f}  =  {gamma:.1f}",
        color="#FFD740", fontsize=9, va="center", ha="left", zorder=6,
        bbox=dict(boxstyle="round,pad=0.4", fc=BG, ec="#665500", lw=0.9))

# T₀ reference
ax.axhline(T0_UM, color="#555555", lw=0.7, ls=":", zorder=1)
ax.text(doses.min() * 0.85, T0_UM + 0.08,
        f"$T_0$ = {T0_UM:.1f} µm", color="#666666", fontsize=8.5, va="bottom")

# Student data points
USED  = "#FFFFFF"; SKIP = "#666666"
for d, t, frac, used in zip(doses, thicks, fracs, fit_mask):
    fc = USED if used else SKIP
    ec = "#FFD740" if used else "#444444"
    ax.plot(d, t, "o", ms=13, color=fc, mec=ec, mew=2.0, zorder=7)
    # Dose label above
    ax.text(d, t + 0.22, f"{d:.0f} mJ/cm²",
            color=fc, fontsize=8.5, ha="center", va="bottom", fontweight="bold")
    # Thickness label to the right (transition points only)
    if used:
        ax.text(d * 1.07, t, f"{t:.2f} µm",
                color="#CCCCCC", fontsize=8.0, va="center")

# Legend
handles = [
    Line2D([0],[0], color="#FFD740", lw=2.0, label="Linear fit"),
    Line2D([0],[0], marker="o", ms=9, color="#FFFFFF", mec="#FFD740",
           mew=1.8, ls="none", label="Your data — in transition (used in fit)"),
    Line2D([0],[0], marker="o", ms=9, color="#666666", mec="#444444",
           mew=1.8, ls="none", label="Your data — plateau or cleared (not used)"),
]
if SHOW_MODEL_CURVE:
    try:
        import resist_sim  # noqa: F401 — just check it loaded
        handles.insert(0, Line2D([0],[0], color="#E07830", lw=1.4, ls="--",
                                  alpha=0.6, label="Simulator model (default)"))
    except ImportError:
        pass

ax.legend(handles=handles, fontsize=8, framealpha=0.28, edgecolor="#555555",
          labelcolor="#CCCCCC", loc="lower left", handlelength=1.6)

# Axes
ax.set_xscale("log")
dose_lo = max(8.0, doses.min() * 0.5)
dose_hi = doses.max() * 2.2
ax.set_xlim(dose_lo, dose_hi)
ax.set_ylim(-0.45, T0_UM * 1.20)
ax.xaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:.0f}"))
for sp in ax.spines.values():
    sp.set_edgecolor("#444444")
ax.tick_params(colors="#CCCCCC", labelsize=8.5)
ax.set_xlabel("Flood dose  (mJ/cm²)  —  log scale", color="#CCCCCC", fontsize=10)
ax.set_ylabel("Remaining thickness  (µm)\n[profilometer step height vs bare Si]",
              color="#CCCCCC", fontsize=9.5)
ax.set_title(
    "AZ P4110  —  H-D Contrast Curve  (your measurements)\n"
    f"$E_{{th}}$ = {eth:.0f} mJ/cm²  |  $\\gamma$ = {gamma:.1f}  |  "
    f"$T_0$ = {T0_UM:.1f} µm  |  AZ400K 1:4",
    color="#EEEEEE", fontsize=10, pad=8)
ax.grid(True, which="both", color="#252525", lw=0.6)

plt.tight_layout()
out = "hd_fit_student.png"
plt.savefig(out, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
print(f"Plot saved: {out}\n")
