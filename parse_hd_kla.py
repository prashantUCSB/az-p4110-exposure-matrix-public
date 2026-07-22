"""
parse_hd_kla.py -- Batch extraction of H-D contrast curve (E_th, gamma) from
                   KLA D500 profilometer XML scans organised by exposure dose.

Overview
--------
This script automates the Hurter-Driffield (H-D) contrast curve measurement for
AZ P4110 positive photoresist on a dark-field mask.  It reads every raw XML trace
file produced by the KLA D500 profilometer, extracts the remaining resist thickness
at each dose, fits the H-D curve, and reports E_th (dose-to-clear) and gamma
(resist contrast) for each feature type on the mask.

Folder layout expected
----------------------
  ROOT/
    <dose>mJ_cm2/        (e.g. "30 mJ_cm2", "40mJ_cm2", "65mJ_cm2")
      *.xml              KLA D500 raw trace files  (Z in Angstrom, X in mm)
      *.csv              KLA step-height report files; one per feature session,
                         sorted chronologically -- the timestamp of each CSV marks
                         the END of one profilometer session (feature group)
      *.jpg              Camera reference images captured before each scan;
                         sorted alphabetically, they identify which feature was
                         measured in each group

IMPORTANT: The dose is always parsed from the FOLDER NAME, never from the
XML or CSV filename prefix.  Operator error caused one folder (40mJ_cm2) to
contain files with "30mJ_"-prefixed names; parsing from filenames would give
the wrong dose for every scan in that folder.

Folders whose name contains any string in EXCLUDE_FOLDER_TAGS (default: ['bad'])
are silently skipped.

Dark-field mask geometry
------------------------
The mask is dark-field: chrome islands protect features, and UV clears the
surrounding resist.  The profilometer stylus travels across the wafer surface:
it starts HIGH on the intact (chrome-protected) resist plateau, then steps DOWN
into the cleared (developed-away) trench around each feature.

  step_height  =  height of the plateau above the cleared floor
               =  T0 - T_remaining

So:  T_remaining = T0 - step_height

T0 is the initial (unexposed) resist thickness, set by T0_UM in the config block.
A fully cleared chip gives step_height ~ T0, so T_remaining ~ 0.

KLA D500 XML format
-------------------
Each XML file contains ~30,000 (X, Z) pairs.  X is in mm (total scan ~0.75 mm).
Z is in Angstrom and is RELATIVE (the instrument auto-levels each scan to its
own zero; there is no absolute substrate reference).  Z is converted to microns
by dividing by 10,000.

Because Z is relative, the measured profiles can have any absolute offset and
can be tilted up to several hundred nm/mm due to sample mounting.  Tilt must be
corrected before step height is meaningful.

Algorithm
---------

1. XML PARSING (load_xml)
   Regular-expression extraction of <X> and <Z> tags, ~10x faster than
   ElementTree on 30,000-element files.

2. TILT CORRECTION / LEVELING (detrend)
   Raw scans drift 200-850 nm/mm due to sample tilt and chuck bow.  A simple
   global linear fit would be biased by the step itself, which appears as a large
   Z discontinuity and dominates any ordinary least-squares slope estimate.

   Solution -- weighted derivative method:
     a. Compute the point-to-point slope dZ/dX at every sample.
     b. Weight each sample by  w = 1 / (1 + (|dZ/dX| / P80(|dZ/dX|))^2).
        This is a smooth Huber-like weighting: step edges, where |dZ/dX| is
        large, receive near-zero weight; flat plateau and floor regions, where
        |dZ/dX| is small, receive near-unit weight.
     c. The weighted mean of dZ/dX gives the true sample tilt without being
        contaminated by the step edge.
     d. Subtract slope * (X - X[0]) from Z to produce a de-tilted trace.

3. SMOOTHING
   A median filter of width SMOOTH_WIN (101 points, ~2.5 um at 25 nm/pt) removes
   high-frequency stylus noise from the de-tilted trace without distorting the
   step edges (median filter preserves edges, unlike Gaussian smoothing).

4. STEP DETECTION (detect_step_gmm)  -- GMM-BASED ALGORITHM --
   A 2-component Gaussian Mixture Model (GMM) is fitted to the distribution of
   smoothed, de-tilted Z values in each scan.  This replaces the previous
   percentile-based estimator.

   Physical basis: any scan that crosses a step has two distinct Z populations:
     * Floor component -- cleared Si or low-resist region (lower Z mean)
     * Top component  -- intact resist plateau (higher Z mean)
   These populations are well described by Gaussian distributions; their means
   give the floor and top levels directly, independent of the fraction of the scan
   spent on each side (fill factor).

   Procedure:
     a. Fit a 1-component and a 2-component GMM using sklearn's EM algorithm.
        Ten random restarts (GMM_N_INIT) ensure the global optimum is found.
     b. Compare models with the Bayesian Information Criterion (BIC).
        BIC penalises complexity, so a 2-component model must be substantially
        better (BIC delta > GMM_BIC_DELTA, default 50) to be accepted.
        If the improvement is marginal, the scan is unimodal (entirely within
        one zone: all cleared or all intact) and step = 0.
     c. If bimodal, the floor component is the lower-mean Gaussian and the top
        component is the higher-mean Gaussian.
        step = top_mean - floor_mean.
     d. The standard deviations of each component (sigma_floor, sigma_top) are
        reported in the QC plot as a quantitative measure of surface roughness
        and stylus noise.
     e. The weight of the top component is the effective fill factor (fraction
        of the scan on intact resist).  This is diagnostic: capArray scans at
        high dose show fill_factor < 0.15, confirming the previous failure mode
        was low fill factor causing percentile estimators to land in the wrong zone.

   Advantages over the previous P20/P80 estimator:
     * Fill-factor independent: works for 3 % or 97 % resist coverage.
     * No threshold hysteresis: each component mean is an average over its entire
       population rather than a fixed quantile boundary.
     * Principled uncertainty: sigma_floor and sigma_top directly quantify noise.
     * Explicit bimodal test: BIC decides whether a step exists; no magic thresholds.
     * Graceful fallback: if scikit-learn is not installed, reverts to the
       P20/P80 method with auto-escalation to P5/P95 for low-fill-factor scans.

5. T0 AUTO-CALIBRATION
   If the dose dataset contains any feature whose name includes "uncleared" (e.g.
   "border_uncleared" measured at 15 mJ/cm2), the median step height from those
   scans is used as T0 instead of the T0_UM config value.  These scans cross
   from a cleared region into FULLY intact resist, so their detected step = T0.

   Fallback: if no uncleared reference scans exist, T0_UM from the config is used
   and an empirical T0 estimate (P98 of all valid step heights) is printed for
   reference.

6. FEATURE GROUPING (group_by_feature)
   Within each dose folder, XML files and CSV files are sorted by timestamp
   extracted from their filenames (the 6-digit HHMMSS suffix).  Each CSV marks
   the end of one feature session.  All XML files whose timestamps fall after the
   previous CSV and at or before the current CSV belong to that feature group.
   JPG files (alphabetically) are mapped 1:1 to CSV groups (chronologically).

7. PARALLELISATION
   All XML files across all dose folders are submitted as independent tasks to a
   concurrent.futures.ProcessPoolExecutor using all available CPU cores.  Each
   worker loads one XML, runs detect_step_gmm, saves one QC trace PNG, and
   returns a lightweight scalar result dict.  The main process collects all
   results, aggregates by (feature, dose), runs outlier rejection, fits H-D
   curves, and writes the CSV and H-D plots.

8. OUTLIER REJECTION
   Within each (feature, dose) group, scans whose step deviates more than
   OUTLIER_IQR_FACTOR (default 2.0) times the IQR from the group median are
   excluded before averaging.

9. T_REMAINING COMPUTATION
   T_remaining = T0 - mean_step_height  (dark-field mask geometry).
   Values below zero are clamped to zero.

10. H-D CURVE FIT (fit_hd)
   For each feature type the (log10(dose), T_remaining) pairs are classified as
   plateau, transition, or cleared.  A linear regression through the transition
   points gives slope and intercept; E_th = 10^(-intercept/slope) and
   gamma = |slope| / T0.  Three quality controls are applied in order: minimum
   points check (bracket fallback), positive-slope guard, R^2 check.

Configuration parameters
------------------------
  T0_UM               Initial resist thickness (um).  Auto-calibrated from
                       "uncleared" reference scans if present.
  SMOOTH_WIN          Median filter width in samples (must be odd; 101 ~ 2.5 um).
  STEP_MIN_UM         Minimum credible step; scans below this are excluded.
  OUTLIER_IQR_FACTOR  IQR multiplier for per-group outlier rejection.
  LOWER_FRAC          Fraction of T0 below which a point is "cleared".
  UPPER_FRAC          Fraction of T0 above which a point is "plateau".
  GMM_N_INIT          GMM random restarts for global optimum search (default 10).
  GMM_MAX_ITER        GMM EM iterations per restart (default 300).
  GMM_BIC_DELTA       Min BIC(1-comp) - BIC(2-comp) for bimodal detection (50).
  P_LOW / P_HIGH      Percentile fallback (used only if sklearn absent).
  FEATURE_ALIASES     Dict mapping alternate JPG names to canonical names.
  FEATURE_PERCENTILES Per-feature (p_low, p_high) override for percentile fallback.
  EXCLUDE_FOLDER_TAGS Folder name substrings that trigger skip (e.g. 'bad').

Outputs (written to OUT = ROOT.parent / "hd_analysis")
-------------------------------------------------------
  hd_results.csv      One row per (dose, feature); columns: dose, feature, n_total,
                      n_used, step_mean_um, step_std_um, t_remaining_um.
  qc_traces/          Per-scan PNG with two panels: (left) de-tilted trace with
                      floor/top means and +/-1 sigma bands; (right) Z-distribution
                      histogram with fitted GMM component curves.
  hd_plots/           One H-D curve PNG per feature type.

Usage
-----
  python parse_hd_kla.py
"""

import re, csv, sys, os
import numpy as np
import matplotlib
matplotlib.use("Agg")                     # non-interactive; draw to PNG files
import matplotlib.pyplot as plt
from pathlib import Path
from scipy.ndimage import median_filter
from concurrent.futures import ProcessPoolExecutor, as_completed
from collections import defaultdict

try:
    from sklearn.mixture import GaussianMixture
    SKLEARN_OK = True
except ImportError:
    SKLEARN_OK = False

# =============================================================================
# Configuration  <-  edit these if needed
# =============================================================================

ROOT = Path(r"G:\My Drive\TCR Summer\1- Process Development"
            r"\3 - Lithography\H-D Contrast Curve\H-D Curve")

OUT = ROOT.parent / "hd_analysis"

T0_UM = 1.24          # initial resist thickness (um) -- calibrated from data below

SMOOTH_WIN         = 101    # median-filter width (samples; must be odd; 101 ~ 2.5 um)
STEP_MIN_UM        = 0.05   # scans with step below this are flagged and excluded
OUTLIER_IQR_FACTOR = 2.0    # IQR multiplier for per-group outlier rejection
LOWER_FRAC         = 0.10   # T_rem/T0 below this -> cleared,  excluded from fit
UPPER_FRAC         = 0.90   # T_rem/T0 above this -> plateau,  excluded from fit

# GMM parameters
GMM_N_INIT    = 10    # random restarts per fit (more = better global optimum)
GMM_MAX_ITER  = 300   # EM iterations per restart
GMM_BIC_DELTA = 50    # min BIC(1-comp) - BIC(2-comp) to declare bimodal

# Percentile fallback (used only when sklearn is not installed)
P_LOW  = 20
P_HIGH = 80

# Feature name aliases: alternate JPG names -> canonical name.
# All keys are merged into their value before accumulation.
FEATURE_ALIASES: dict[str, str] = {
    'big_cap': 'cap',
    'border1': 'border',
    'border2': 'border',
}

# Per-feature percentile overrides (rarely needed with GMM; kept for fallback path).
FEATURE_PERCENTILES: dict[str, tuple[int, int]] = {}

# Dose folders whose name contains any of these strings (case-insensitive) are skipped.
EXCLUDE_FOLDER_TAGS: list[str] = ['bad']

# =============================================================================
# 1.  XML loader  (regex-based -- ~10x faster than ElementTree for 30 k-pt files)
# =============================================================================
_X_RE = re.compile(r'<X>([-\d.Ee+]+)</X>')
_Z_RE = re.compile(r'<Z>([-\d.Ee+]+)</Z>')

def load_xml(path: Path):
    """Return X (mm) and Z (um) as numpy arrays."""
    txt = path.read_text(encoding='utf-8-sig', errors='replace')
    x = np.array(_X_RE.findall(txt), dtype=float)
    z = np.array(_Z_RE.findall(txt), dtype=float) / 10_000   # Angstrom -> um
    return x, z

# =============================================================================
# 2.  Tilt removal
# =============================================================================

def detrend(x, z):
    """
    Remove sample tilt by subtracting a robust linear baseline.

    Uses a weighted derivative estimator that down-weights step-edge samples
    (large |dZ/dX|) to prevent the step from biasing the slope estimate.
    """
    dz   = np.diff(z)
    dx   = np.diff(x)
    dzdx = dz / np.where(np.abs(dx) < 1e-12, 1e-12, dx)
    abs_d  = np.abs(dzdx)
    thresh = np.percentile(abs_d, 80)
    w      = 1.0 / (1.0 + (abs_d / max(thresh, 1e-12)) ** 2)
    slope  = np.average(dzdx, weights=w)
    return z - slope * (x - x[0])

# =============================================================================
# 3.  Step detection -- Gaussian Mixture Model
# =============================================================================

def detect_step_gmm(x, z, p_low: int = P_LOW, p_high: int = P_HIGH) -> dict:
    """
    Fit a 2-component GMM to the smoothed Z distribution and return a
    fill-factor-independent step height estimate.

    Returns a dict with:
      step        -- floor-to-top height (um); 0.0 if unimodal
      floor       -- mean Z of the cleared-floor Gaussian component
      top         -- mean Z of the intact-resist-top Gaussian component
      floor_std   -- std dev of floor component (surface roughness / noise)
      top_std     -- std dev of top component
      fill_factor -- weight of top component (fraction of scan on intact resist)
      method      -- 'gmm' | 'unimodal' | 'percentile'
      bic_delta   -- BIC(1-comp) - BIC(2-comp); large -> strong bimodal evidence
      z_sm        -- smoothed, de-tilted Z trace (numpy array; not returned to main)
      components  -- fitted GaussianMixture(n=2) object or None
    """
    z_dt = detrend(x, z)
    z_sm = median_filter(z_dt, size=SMOOTH_WIN)
    base = {'z_sm': z_sm, 'components': None, 'bic_delta': 0.0}

    if not SKLEARN_OK:
        # Percentile fallback with auto-escalation for low fill factor
        floor = float(np.percentile(z_sm, p_low))
        top   = float(np.percentile(z_sm, p_high))
        step  = max(top - floor, 0.0)
        z_p5, z_p95 = float(np.percentile(z_sm, 5)), float(np.percentile(z_sm, 95))
        z_range = z_p95 - z_p5
        if z_range > 0.1 and step < 0.5 * z_range:
            floor, top = z_p5, z_p95
            step = max(z_p95 - z_p5, 0.0)
        return {**base, 'step': step, 'floor': floor, 'top': top,
                'floor_std': 0.0, 'top_std': 0.0,
                'fill_factor': 0.5, 'method': 'percentile'}

    Z = z_sm.reshape(-1, 1)

    g1 = GaussianMixture(n_components=1, covariance_type='full',
                         n_init=3, max_iter=GMM_MAX_ITER, random_state=42).fit(Z)
    g2 = GaussianMixture(n_components=2, covariance_type='full',
                         n_init=GMM_N_INIT, max_iter=GMM_MAX_ITER,
                         random_state=42).fit(Z)

    bic_delta = float(g1.bic(Z) - g2.bic(Z))

    if bic_delta < GMM_BIC_DELTA:
        # Unimodal: scan is entirely in one zone (all cleared or all intact resist)
        mu    = float(g1.means_[0, 0])
        sigma = float(np.sqrt(g1.covariances_[0, 0, 0]))
        return {**base, 'step': 0.0, 'floor': mu, 'top': mu,
                'floor_std': sigma, 'top_std': sigma,
                'fill_factor': 0.0, 'method': 'unimodal', 'bic_delta': bic_delta}

    means   = g2.means_[:, 0]
    stds    = np.sqrt(g2.covariances_[:, 0, 0])
    weights = g2.weights_
    i_fl    = int(np.argmin(means))
    i_tp    = int(np.argmax(means))

    floor       = float(means[i_fl])
    top         = float(means[i_tp])
    floor_std   = float(stds[i_fl])
    top_std     = float(stds[i_tp])
    fill_factor = float(weights[i_tp])
    step        = max(top - floor, 0.0)

    return {
        'step':        step,
        'floor':       floor,
        'top':         top,
        'floor_std':   floor_std,
        'top_std':     top_std,
        'fill_factor': fill_factor,
        'method':      'gmm',
        'bic_delta':   bic_delta,
        'z_sm':        z_sm,
        'components':  g2,
    }

# =============================================================================
# 4.  Feature grouping within a dose folder
# =============================================================================

def _scan_time(p: Path) -> str:
    m = re.search(r'_(\d{6})(?:\.|$)', p.name)
    return m.group(1) if m else p.stem

def group_by_feature(dose_dir: Path) -> list[dict]:
    """
    Return [{'feature': str, 'xmls': [Path, ...]}, ...], one entry per CSV/feature.
    XML timestamps in (prev_csv_time, csv_time] belong to that feature session.
    Feature names come from JPG stems sorted alphabetically.
    """
    xmls = sorted(dose_dir.glob('*.xml'), key=_scan_time)
    csvs = sorted(dose_dir.glob('*.csv'), key=_scan_time)
    jpgs = sorted(dose_dir.glob('*.jpg'), key=lambda p: p.name.lower())

    if not csvs:
        return [{'feature': 'unknown', 'xmls': xmls}]

    feat_names = [j.stem.lower().replace(' ', '_') for j in jpgs]
    while len(feat_names) < len(csvs):
        feat_names.append(f'feature_{len(feat_names) + 1}')

    groups, prev_t = [], '000000'
    for csv_path, name in zip(csvs, feat_names):
        t = _scan_time(csv_path)
        group_xmls = [x for x in xmls if prev_t < _scan_time(x) <= t]
        groups.append({'feature': name, 'xmls': group_xmls})
        prev_t = t
    return groups

# =============================================================================
# 5.  QC trace plot  -- two panels: trace + Z-distribution histogram
# =============================================================================

def save_trace_plot(x, z, det: dict, dose: float, feature: str,
                    scan_name: str, out_dir: Path):
    """
    Save a two-panel QC PNG for one scan.
    Left: de-tilted trace with GMM floor/top lines and +/-1 sigma bands.
    Right: rotated Z-distribution histogram with fitted GMM component curves.
    """
    z_sm   = det['z_sm']
    floor  = det['floor']
    top    = det['top']
    step   = det['step']
    method = det['method']
    fl_std = det['floor_std']
    tp_std = det['top_std']
    fill   = det['fill_factor']
    bic_d  = det['bic_delta']
    g2     = det.get('components')

    fig = plt.figure(figsize=(13, 3.5), constrained_layout=True)
    gs  = fig.add_gridspec(1, 2, width_ratios=[2.5, 1], wspace=0.35)
    ax_t = fig.add_subplot(gs[0])
    ax_h = fig.add_subplot(gs[1])

    # ---- Left panel: Z trace ----
    ax_t.plot(x, z,    color='#CCCCCC', lw=0.4, label='raw', zorder=1)
    ax_t.plot(x, z_sm, color='steelblue', lw=1.0, label='smoothed', zorder=2)
    ax_t.axhline(floor, color='tomato',   lw=1.0, ls='--',
                 label=f'floor  {floor:+.4f} um  (σ={fl_std:.4f})')
    ax_t.axhline(top,   color='seagreen', lw=1.0, ls='--',
                 label=f'top    {top:+.4f} um  (σ={tp_std:.4f})')
    if fl_std > 0:
        ax_t.axhspan(floor - fl_std, floor + fl_std, color='tomato',   alpha=0.10)
    if tp_std > 0:
        ax_t.axhspan(top   - tp_std, top   + tp_std, color='seagreen', alpha=0.10)
    ax_t.set_xlabel('X (mm)', fontsize=9)
    ax_t.set_ylabel('Z  (um, de-tilted)', fontsize=9)
    flag = '' if step >= STEP_MIN_UM else '  [FLAGGED: step too small]'
    ax_t.set_title(
        f'{dose:.0f} mJ/cm2  |  {feature}  |  {scan_name}\n'
        f'step = {step:.4f} um   method = {method}   '
        f'fill = {fill*100:.0f}%   BICΔ = {bic_d:.0f}{flag}',
        fontsize=8.5)
    ax_t.legend(fontsize=7.5, ncol=2, loc='upper right')
    ax_t.grid(True, alpha=0.25)

    # ---- Right panel: Z distribution histogram ----
    n_bins  = max(100, min(400, len(z_sm) // 75))
    counts, edges = np.histogram(z_sm, bins=n_bins)
    centers = (edges[:-1] + edges[1:]) / 2
    bw      = float(edges[1] - edges[0])

    ax_h.barh(centers, counts, height=bw,
              color='steelblue', alpha=0.45, linewidth=0)
    ax_h.axhline(floor, color='tomato',   lw=1.0, ls='--')
    ax_h.axhline(top,   color='seagreen', lw=1.0, ls='--')
    if fl_std > 0:
        ax_h.axhspan(floor - fl_std, floor + fl_std, color='tomato',   alpha=0.10)
    if tp_std > 0:
        ax_h.axhspan(top   - tp_std, top   + tp_std, color='seagreen', alpha=0.10)

    if method == 'gmm' and g2 is not None:
        z_lo   = z_sm.min() - 0.1
        z_hi   = z_sm.max() + 0.1
        z_grid = np.linspace(z_lo, z_hi, 800)
        scale  = len(z_sm) * bw          # density -> counts

        # Total GMM density
        total = np.exp(g2.score_samples(z_grid.reshape(-1, 1))) * scale
        ax_h.plot(total, z_grid, color='black', lw=1.2, alpha=0.85)

        # Per-component densities
        means_g = g2.means_[:, 0]
        stds_g  = np.sqrt(g2.covariances_[:, 0, 0])
        mu_mean = float(means_g.mean())
        for mu, sig, wt in zip(means_g, stds_g, g2.weights_):
            col  = 'tomato' if mu < mu_mean else 'seagreen'
            comp = (wt / (sig * np.sqrt(2 * np.pi))
                    * np.exp(-0.5 * ((z_grid - mu) / sig) ** 2) * scale)
            ax_h.plot(comp, z_grid, color=col, lw=1.0, ls=':')

    ax_h.set_xlabel('Count', fontsize=8)
    ax_h.set_title('Z distribution', fontsize=8)
    ax_h.set_yticklabels([])
    ax_h.grid(True, alpha=0.25)

    out_path = out_dir / f'{dose:.0f}mJ_{feature}_{scan_name}.png'
    plt.savefig(out_path, dpi=100)
    plt.close(fig)
    return out_path

# =============================================================================
# 6.  H-D linear fit
# =============================================================================

def _bracketing_mask(fracs, n):
    pl_idx = np.where(fracs >= UPPER_FRAC)[0]
    tr_idx = np.where((fracs > LOWER_FRAC) & (fracs < UPPER_FRAC))[0]
    cl_idx = np.where(fracs <= LOWER_FRAC)[0]
    mask   = np.zeros(n, dtype=bool)
    if len(pl_idx): mask[pl_idx[-1]] = True
    if len(tr_idx): mask[tr_idx[np.argmax(fracs[tr_idx])]] = True
    if len(cl_idx): mask[cl_idx[0]] = True
    return mask


def fit_hd(doses, t_rems, t0: float):
    """
    Fit T_remaining = slope * log10(dose) + intercept through transition points.
    Returns (Eth, gamma, slope, intercept, in_fit_mask) or Nones if insufficient data.
    """
    doses  = np.array(doses,  dtype=float)
    t_rems = np.array(t_rems, dtype=float)
    fracs  = t_rems / t0

    in_fit        = (fracs > LOWER_FRAC) & (fracs < UPPER_FRAC)
    used_fallback = False

    if in_fit.sum() < 2:
        in_fit        = _bracketing_mask(fracs, len(doses))
        used_fallback = True
        print(f'    [fallback fit: {in_fit.sum()} bracketing pts]')

    if in_fit.sum() < 2:
        return None, None, None, None, in_fit

    lx = np.log10(doses[in_fit])
    ty = t_rems[in_fit]
    sl, ic = np.polyfit(lx, ty, 1)

    if sl >= 0:
        print(f'    [positive slope ({sl:+.3f} um/dec) -- all doses past E_th;'
              f' measure below ~{doses[in_fit].min():.0f} mJ/cm2]')
        return None, None, None, None, in_fit

    R2_MIN = 0.70
    if not used_fallback and in_fit.sum() >= 3:
        ty_pred = sl * lx + ic
        ss_tot  = float(np.sum((ty - ty.mean()) ** 2))
        r2      = 1.0 - float(np.sum((ty - ty_pred) ** 2)) / ss_tot \
                  if ss_tot > 1e-10 else 0.0
        if r2 < R2_MIN:
            in_fit_b = _bracketing_mask(fracs, len(doses))
            print(f'    [R2={r2:.2f} poor; retrying with {in_fit_b.sum()} bracketing pts]')
            if in_fit_b.sum() >= 2:
                in_fit = in_fit_b
                lx = np.log10(doses[in_fit])
                ty = t_rems[in_fit]
                sl, ic = np.polyfit(lx, ty, 1)
                if sl >= 0:
                    print(f'    [positive slope after bracketing]')
                    return None, None, None, None, in_fit
            else:
                return None, None, None, None, in_fit

    eth   = 10 ** (-ic / sl)
    gamma = abs(sl) / t0
    return eth, gamma, sl, ic, in_fit

# =============================================================================
# 7.  H-D curve plot per feature type
# =============================================================================

def save_hd_plot(feat, doses, t_rems, t_stds, eth, gamma, slope, intercept,
                 in_fit, out_dir, t0: float):
    doses  = np.array(doses,  dtype=float)
    t_rems = np.array(t_rems, dtype=float)
    t_stds = np.array(t_stds, dtype=float)
    in_fit = np.array(in_fit, dtype=bool)

    fig, ax = plt.subplots(figsize=(7, 5))

    if eth is not None:
        log_ei    = (t0 - intercept) / slope
        log_range = np.linspace(log_ei - 0.05, np.log10(eth) + 0.08, 300)
        fit_y     = np.clip(slope * log_range + intercept, 0, t0)
        ax.plot(10 ** log_range, fit_y, 'r--', lw=1.8, label='Linear fit')
        ax.axvline(eth, color='red', lw=0.9, ls=':')
        ax.annotate(
            f'$E_{{th}}$ = {eth:.1f} mJ/cm2\n(fit crosses T = 0)',
            xy=(eth, 0.02), xytext=(eth * 0.55, t0 * 0.20),
            fontsize=8.5, color='darkred',
            arrowprops=dict(arrowstyle='->', color='red', lw=0.9))
        ax.text(0.97, 0.55,
                f'slope = {slope:.3f} um/decade\n'
                f'$\\gamma$ = |slope| / $T_0$\n'
                f'     = {abs(slope):.3f} / {t0:.3f} = {gamma:.1f}',
                transform=ax.transAxes, fontsize=9, ha='right', va='center',
                bbox=dict(boxstyle='round,pad=0.5', fc='lightyellow',
                          ec='orange', alpha=0.85))

    ax.errorbar(doses[in_fit],  t_rems[in_fit],  yerr=t_stds[in_fit],
                fmt='o', ms=9, color='steelblue', ecolor='steelblue',
                capsize=4, zorder=5, label='Transition (in fit)')
    ax.errorbar(doses[~in_fit], t_rems[~in_fit], yerr=t_stds[~in_fit],
                fmt='s', ms=9, color='silver', ecolor='silver',
                capsize=4, zorder=5, label='Plateau or cleared (excluded)')
    for d, t in zip(doses, t_rems):
        ax.text(d, t + 0.03, f'{d:.0f}', ha='center', fontsize=8)

    ax.axhline(t0, color='gray', lw=0.8, ls=':')
    ax.text(doses.max() * 1.5, t0 + 0.02,
            f'$T_0$ = {t0:.3f} um', fontsize=8, color='gray',
            va='bottom', ha='right')

    ax.set_xscale('log')
    ax.set_xlabel('Dose (mJ/cm2)  --  log scale', fontsize=11)
    ax.set_ylabel('Remaining resist thickness (um)\n[= T0 - profilometer step]',
                  fontsize=11)
    title_fit = (f'$E_{{th}}$ = {eth:.1f} mJ/cm2,  $\\gamma$ = {gamma:.1f}'
                 if eth else 'insufficient data for fit')
    ax.set_title(f'H-D Contrast Curve -- AZ P4110  |  feature: {feat}\n'
                 + title_fit, fontsize=11)
    ax.legend(fontsize=9, loc='lower left')
    ax.grid(True, which='both', alpha=0.3)
    ax.set_ylim(-0.25, t0 * 1.30)
    plt.tight_layout()
    out_path = out_dir / f'hd_curve_{feat}.png'
    plt.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    return out_path

# =============================================================================
# 8.  Dose parser
# =============================================================================

def parse_dose(folder_name: str) -> float:
    m = re.search(r'(\d+)', folder_name)
    return float(m.group(1)) if m else float('nan')

# =============================================================================
# 9.  Module-level parallel worker  (must be at top level for pickling on Windows)
# =============================================================================

def _process_xml(task: tuple) -> dict:
    """
    Process one XML file: load -> GMM step detection -> save QC trace plot.
    Returns a lightweight scalar dict (no numpy arrays or sklearn objects).
    Must be a module-level function so ProcessPoolExecutor can pickle it on Windows.
    """
    xml_path_str, feat, dose, p_low, p_high, qc_dir_str = task
    xml_path = Path(xml_path_str)
    qc_dir   = Path(qc_dir_str)
    try:
        x, z = load_xml(xml_path)
        if len(x) < 100:
            return {'status': 'short', 'step': 0.0,
                    'xml': xml_path_str, 'feat': feat, 'dose': dose}
        det = detect_step_gmm(x, z, p_low=p_low, p_high=p_high)
        save_trace_plot(x, z, det, dose, feat, xml_path.stem, qc_dir)
        ok = det['step'] >= STEP_MIN_UM
        return {
            'status':      'ok' if ok else 'small',
            'xml':         xml_path_str,
            'feat':        feat,
            'dose':        dose,
            'step':        det['step'],
            'floor':       det['floor'],
            'top':         det['top'],
            'floor_std':   det['floor_std'],
            'top_std':     det['top_std'],
            'fill_factor': det['fill_factor'],
            'method':      det['method'],
            'bic_delta':   det['bic_delta'],
        }
    except Exception as exc:
        return {'status': 'error', 'step': 0.0,
                'xml': xml_path_str, 'feat': feat, 'dose': dose,
                'error': str(exc)}

# =============================================================================
# 10.  Main
# =============================================================================

def main():
    if not SKLEARN_OK:
        print('WARNING: scikit-learn not installed -- using percentile fallback.')
        print('         pip install scikit-learn  for the GMM-based algorithm.\n')

    OUT.mkdir(parents=True, exist_ok=True)
    qc_dir = OUT / 'qc_traces';  qc_dir.mkdir(exist_ok=True)
    hd_dir = OUT / 'hd_plots';   hd_dir.mkdir(exist_ok=True)

    dose_dirs = sorted(
        [d for d in ROOT.iterdir()
         if d.is_dir()
         and not d.name.startswith('.')
         and not any(tag in d.name.lower() for tag in EXCLUDE_FOLDER_TAGS)],
        key=lambda d: parse_dose(d.name))

    if not dose_dirs:
        print('No dose folders found (or all excluded).  Check ROOT path.')
        return

    # -- Build feature assignment and task list --------------------------------
    print()
    print('Feature assignment  (CSV group -> JPG name -> canonical):')
    print('-' * 70)
    all_tasks: list[tuple] = []

    for dose_dir in dose_dirs:
        dose   = parse_dose(dose_dir.name)
        groups = group_by_feature(dose_dir)
        print(f'  {dose:.0f} mJ/cm2  ({dose_dir.name}):')
        for g in groups:
            raw  = g['feature']
            feat = FEATURE_ALIASES.get(raw, raw)
            note = f'  -> {feat}' if feat != raw else ''
            print(f'    {raw:<22}  {len(g["xmls"])} scan(s){note}')
            p_low, p_high = FEATURE_PERCENTILES.get(feat, (P_LOW, P_HIGH))
            for xml_path in g['xmls']:
                all_tasks.append(
                    (str(xml_path), feat, dose, p_low, p_high, str(qc_dir)))
    print('-' * 70)
    print()

    # -- Parallel processing ---------------------------------------------------
    n_workers = max(1, min(os.cpu_count() or 1, len(all_tasks)))
    algo = 'GMM' if SKLEARN_OK else 'percentile fallback'
    print(f'Processing {len(all_tasks)} XML scans  [{algo}]  '
          f'{n_workers} parallel workers ...')

    raw_results: list[dict] = []
    with ProcessPoolExecutor(max_workers=n_workers) as ex:
        futures = {ex.submit(_process_xml, t): t for t in all_tasks}
        done = 0
        for fut in as_completed(futures):
            done += 1
            r = fut.result()
            raw_results.append(r)
            if r['status'] == 'error':
                print(f'  ERROR  {Path(r["xml"]).name}: {r.get("error", "?")}')
            elif r['status'] in ('short', 'small'):
                print(f'  SKIP   {Path(r["xml"]).name}  '
                      f'step={r["step"]:.4f} um  [{r["status"]}]')
            if done % 50 == 0 or done == len(all_tasks):
                print(f'  {done}/{len(all_tasks)} complete')
    print()

    # -- T0 auto-calibration ---------------------------------------------------
    t0 = T0_UM
    uncleared = [r for r in raw_results
                 if 'uncleared' in r['feat'].lower()
                 and r['status'] == 'ok'
                 and r['step'] > 0.3]
    if uncleared:
        t0 = float(np.median([r['step'] for r in uncleared]))
        print(f'T0 auto-calibrated from {len(uncleared)} "uncleared" scan(s): '
              f'{t0:.4f} um  (config: {T0_UM:.4f} um)')
    else:
        valid_steps = [r['step'] for r in raw_results
                       if r['status'] == 'ok' and r['step'] > STEP_MIN_UM]
        if valid_steps:
            t0_est = float(np.percentile(valid_steps, 98))
            print(f'T0 estimate (P98 of all valid steps): {t0_est:.4f} um  '
                  f'(config T0_UM = {T0_UM:.4f} um)')
            if abs(t0_est - T0_UM) / T0_UM > 0.10:
                print(f'  NOTE: estimate differs by > 10 % from T0_UM -- '
                      f'consider updating T0_UM in config')
        print(f'Using T0 = {t0:.4f} um')
    print()

    # -- Aggregate per (feature, dose) ----------------------------------------
    groups_fd: dict[tuple, list[float]] = defaultdict(list)
    for r in raw_results:
        if r['status'] == 'ok':
            groups_fd[(r['feat'], r['dose'])].append(r['step'])

    all_rows: list[dict] = []
    for (feat, dose), steps in sorted(groups_fd.items(),
                                      key=lambda kv: (kv[0][0], kv[0][1])):
        s_arr = np.array(steps)
        med   = float(np.median(s_arr))
        iqr   = float(np.percentile(s_arr, 75) - np.percentile(s_arr, 25))
        good  = np.abs(s_arr - med) <= OUTLIER_IQR_FACTOR * max(iqr, 0.005)
        s_ok  = s_arr[good]
        step_mean = float(np.mean(s_ok))
        step_std  = float(np.std(s_ok, ddof=1) if len(s_ok) > 1 else 0.0)
        t_rem     = max(t0 - step_mean, 0.0)
        all_rows.append(dict(
            dose=dose, feature=feat,
            n_total=len(steps), n_used=int(good.sum()),
            step_mean_um=step_mean, step_std_um=step_std,
            t_remaining_um=t_rem))

    # -- Console summary -------------------------------------------------------
    print(f"{'Dose':>6}  {'Feature':<20}  {'N':>5}  "
          f"{'Step +/- std (um)':>19}  {'T_rem (um)':>11}  {'%T0':>6}  zone")
    print('-' * 84)
    for r in all_rows:
        pct  = 100 * r['t_remaining_um'] / t0
        frac = r['t_remaining_um'] / t0
        zone = ('PLAT'  if frac >= UPPER_FRAC else
                'CLEAR' if frac <= LOWER_FRAC else 'TRANS')
        flag = '  <<' if r['t_remaining_um'] < 0 else ''
        print(f"  {r['dose']:4.0f}  {r['feature']:<20}  "
              f"{r['n_used']:>2}/{r['n_total']:<2}  "
              f"  {r['step_mean_um']:7.4f} +/- {r['step_std_um']:.4f}  "
              f"  {r['t_remaining_um']:+8.4f}    {pct:5.1f}%  {zone}{flag}")

    # -- CSV export ------------------------------------------------------------
    csv_path = OUT / 'hd_results.csv'
    try:
        with open(csv_path, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=[
                'dose', 'feature', 'n_total', 'n_used',
                'step_mean_um', 'step_std_um', 't_remaining_um'])
            w.writeheader()
            w.writerows(all_rows)
        print(f'\nResults CSV: {csv_path}')
    except PermissionError:
        print(f'\nWARNING: cannot write {csv_path} -- close it in Excel first.')

    # -- H-D fit per feature ---------------------------------------------------
    feature_names = sorted({r['feature'] for r in all_rows})
    print()
    print('H-D fit results:')
    print('-' * 45)
    for feat in feature_names:
        rows = sorted([r for r in all_rows if r['feature'] == feat],
                      key=lambda r: r['dose'])
        if len(rows) < 2:
            print(f'  {feat}: only {len(rows)} dose point -- skipping fit')
            continue
        doses  = [r['dose']           for r in rows]
        t_rems = [r['t_remaining_um'] for r in rows]
        t_stds = [r['step_std_um']    for r in rows]
        print(f'  {feat}:')
        eth, gamma, slope, intercept, in_fit = fit_hd(doses, t_rems, t0)
        if eth is not None:
            print(f'    E_th  = {eth:.1f} mJ/cm2')
            print(f'    gamma = {gamma:.2f}')
        else:
            print('    insufficient data for fit')
        out_path = save_hd_plot(feat, doses, t_rems, t_stds,
                                eth, gamma, slope, intercept, in_fit, hd_dir, t0)
        print(f'    plot  -> {out_path}')

    n_qc = len(list(qc_dir.glob('*.png')))
    print()
    print(f'QC trace plots: {qc_dir}  ({n_qc} files)')
    print('Done.')


if __name__ == '__main__':
    main()
