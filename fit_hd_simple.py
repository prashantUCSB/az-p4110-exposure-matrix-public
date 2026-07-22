"""
H-D Contrast Curve Fitting — AZ P4110
======================================
Measure one patterned feature (e.g. a square) on each chip with the
profilometer.  Scan across the edge of the feature so the stylus starts
on top of the unexposed resist, then steps DOWN into the developed
(cleared) region.  Read the step height from the instrument display.

That step height = how much resist was removed = T0 - T_remaining.
The script converts it to remaining thickness for you.

After filling in STEP 1 below, run:

    python fit_hd_simple.py

Output: printed E_th and gamma, and a plot window.
"""

# =============================================================================
# STEP 1:  Enter your measurements here
# =============================================================================

# Exposure dose on each chip (mJ/cm²)
DOSES_mJ_cm2 = [30, 60, 90, 150]       # <-- EDIT

# Profilometer step height for each chip (µm).
#
# This is the DROP measured by the stylus as it crosses the edge of a
# lithography feature — from the top of the unexposed resist DOWN into
# the developed (cleared) region.
#
# Low dose  → very little resist was removed → small step height
# High dose → most resist was removed        → large step height (close to T0)
#
# A chip where the exposed region cleared completely gives a step ~ T0.
STEP_HEIGHTS_um = [0.1, 0.95, 1.2, 1.2]   # <-- EDIT

# Initial resist thickness (µm) — height of unexposed resist before development.
# Read from the data sheet for your spin speed (AZ P4110 at 3000 rpm ≈ 4 µm),
# or measure on an undeveloped chip.
# The highest-dose chip (fully cleared exposed region) gives a step ≈ T0,
# so you can also use that reading as T0.
T0_um = 1.2    # <-- EDIT

# =============================================================================
# STEP 2:  Convert and fit  (no edits needed below)
# =============================================================================

import numpy as np
import matplotlib.pyplot as plt

doses      = np.array(DOSES_mJ_cm2,    dtype=float)
step_down  = np.array(STEP_HEIGHTS_um, dtype=float)

# The profilometer gives the DROP (amount removed), not the amount remaining.
# Convert: remaining thickness = T0 - step height.
thicks = T0_um - step_down

# On a log(dose) axis the H-D curve is S-shaped, but its middle portion
# is nearly a straight line.  We fit only the points in that transition
# region — points where the resist is still partially standing.
# Points near full thickness or fully cleared sit on the flat ends
# of the S and would skew the slope, so we exclude them.
LOWER_FRAC = 0.10   # ignore points below 10% of T0 (essentially cleared)
UPPER_FRAC = 0.90   # ignore points above 90% of T0 (essentially untouched)

in_fit = (thicks > LOWER_FRAC * T0_um) & (thicks < UPPER_FRAC * T0_um)

if in_fit.sum() < 2:
    print()
    print("WARNING: fewer than 2 points fall in the transition region.")
    print("  Ideal fix: add doses between your highest-plateau chip and")
    print("  your lowest-cleared chip (e.g. every 5-10 mJ/cm2 in that gap).")
    print()

    # Better fallback: use the highest plateau point + any transition points
    # + the lowest cleared point.  This brackets the transition without
    # dragging the slope flat with redundant plateau/cleared points.
    plateau_idx = np.where(thicks >= UPPER_FRAC * T0_um)[0]
    cleared_idx = np.where(thicks <= LOWER_FRAC * T0_um)[0]
    in_fit = np.zeros(len(doses), dtype=bool)
    if len(plateau_idx) > 0:
        in_fit[plateau_idx[-1]] = True   # highest dose in plateau
    in_fit |= (thicks > LOWER_FRAC * T0_um) & (thicks < UPPER_FRAC * T0_um)
    if len(cleared_idx) > 0:
        in_fit[cleared_idx[0]] = True    # lowest dose in cleared region
    print(f"  Fallback: fitting {in_fit.sum()} bracketing points instead of all {len(doses)}.")
    print()

# Linear regression:  remaining_thickness = slope * log10(dose) + intercept
# We work in log10(dose) because the H-D curve is defined that way.
log_doses = np.log10(doses[in_fit])
slope, intercept = np.polyfit(log_doses, thicks[in_fit], 1)

# E_th is where the fit line reaches T = 0 (resist fully dissolved).
# Solving  0 = slope * log10(E_th) + intercept  gives:
log_Eth = -intercept / slope
Eth = 10 ** log_Eth

# Gamma (contrast) measures how steeply the resist clears with dose.
# It is defined as the magnitude of the slope divided by T0,
# so it is dimensionless and independent of resist thickness.
gamma = abs(slope) / T0_um

# =============================================================================
# STEP 3:  Print results
# =============================================================================

print()
print("=" * 52)
print("  H-D Curve Fit Results — AZ P4110")
print("=" * 52)
print(f"  T0  =  {T0_um:.2f} um  (initial resist thickness)")
print()
print("  Your data points:")
print(f"  {'Dose':>10}   {'Step down':>10}   {'Remaining':>10}   {'% of T0':>8}   Note")
for d, s, t, used in zip(doses, step_down, thicks, in_fit):
    pct   = 100 * t / T0_um
    label = "used in fit" if used else "excluded (plateau or cleared)"
    print(f"  {d:7.0f} mJ/cm2   {s:7.2f} um   {t:7.2f} um   {pct:6.0f}%   [{label}]")
print()
print(f"  Fit slope  =  {slope:.1f} um / decade")
print()
print(f"  E_th  =  {Eth:.0f} mJ/cm2     <- dose-to-clear")
print(f"  gamma =  {gamma:.1f}             <- resist contrast")
print()
print("  Enter these into the simulator:")
print(f"    E_th spinbox             : {Eth:.0f}")
print(f"    Resist sharpness (gamma) : {gamma:.1f}")
print("=" * 52)
print()

# =============================================================================
# STEP 4:  Plot
# =============================================================================

# Build the fit line from just below E_i (where line hits T0) to E_th
log_Ei    = (T0_um - intercept) / slope   # line crosses T = T0
log_range = np.linspace(log_Ei - 0.05, log_Eth + 0.08, 300)
fit_y     = np.clip(slope * log_range + intercept, 0, T0_um)

fig, ax = plt.subplots(figsize=(7, 5))

# Fit line
ax.plot(10**log_range, fit_y, "r--", lw=1.8, label="Linear fit (transition region)")

# Data points: filled circles = used in fit, grey squares = excluded
ax.plot(doses[in_fit],  thicks[in_fit],  "o", ms=10, color="steelblue",
        zorder=5, label="Transition (used in fit)")
ax.plot(doses[~in_fit], thicks[~in_fit], "s", ms=10, color="silver",
        zorder=5, label="Plateau or cleared (not used)")

# Label each dose above the point
for d, t in zip(doses, thicks):
    ax.text(d, t + 0.15, f"{d:.0f}", ha="center", fontsize=8.5)

# Mark T0 at the right edge
ax.axhline(T0_um, color="gray", lw=0.8, ls=":")
ax.text(doses.max() * 1.5, T0_um + 0.07,
        f"$T_0$ = {T0_um} µm", fontsize=8.5, color="gray", va="bottom", ha="right")

# Mark E_th with a vertical dotted line and label
ax.axvline(Eth, color="red", lw=0.9, ls=":")
ax.annotate(
    f"$E_{{th}}$ = {Eth:.0f} mJ/cm²\n(fit line crosses T = 0)",
    xy=(Eth, 0.05), xytext=(Eth * 0.55, T0_um * 0.22),
    fontsize=8.5, color="darkred",
    arrowprops=dict(arrowstyle="->", color="red", lw=0.9),
)

# Show slope and gamma in a box
ax.text(
    0.97, 0.58,
    f"slope = {slope:.1f} µm/decade\n"
    f"$\\gamma$ = |slope| / $T_0$\n"
    f"     = {abs(slope):.1f} / {T0_um} = {gamma:.1f}",
    transform=ax.transAxes, fontsize=9, ha="right", va="center",
    bbox=dict(boxstyle="round,pad=0.5", fc="lightyellow", ec="orange", alpha=0.85),
)

ax.set_xscale("log")
ax.set_xlabel("Dose (mJ/cm²)  —  log scale", fontsize=11)
ax.set_ylabel("Remaining thickness (µm)\n[= T0 − profilometer step height]", fontsize=11)
ax.set_title(
    f"H-D Contrast Curve — AZ P4110\n"
    f"$E_{{th}}$ = {Eth:.0f} mJ/cm²   |   $\\gamma$ = {gamma:.1f}",
    fontsize=11,
)
ax.legend(fontsize=9, loc="lower left")
ax.grid(True, which="both", alpha=0.3)
ax.set_ylim(-0.4, T0_um * 1.25)

plt.tight_layout()
plt.savefig("hd_fit_simple.png", dpi=150, bbox_inches="tight")
print("Plot saved: hd_fit_simple.png")
plt.show()
