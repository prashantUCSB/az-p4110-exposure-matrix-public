"""
Shared resist simulation + rendering for generate_matrix.py and app_gui.py.

Optical model: Fresnel near-field diffraction (contact / proximity lithography).
  PSF sigma = 0.5 * sqrt(lambda * gap)

Defect physics modelled:
  - CD erosion / line narrowing at overdose (sigmoid softened to sharpness=12)
  - Mouse bites at feature corners via 2-D corner-dose accumulation
  - Scumming (resist residue in cleared areas) at under-development
  - Resist thinning in masked areas at over-development
  - Dose-dependent PSF broadening (acid/dye diffusion at high dose)
  - Soft-bake effects: E_th scaling, γ degradation, scumming, thickness
  - Post-exposure bake (PEB): additional diffusion blur for DNQ/Novolak
  - Hard-bake effects: resist reflow (edge rounding) and shrinkage
  - HMDS-induced ammonia bubble defects: full voids or partial blisters
"""

import math
import numpy as np
from scipy.ndimage import gaussian_filter, sobel

# ── Grid / cell constants ─────────────────────────────────────────────────────
PIXEL_UM = 0.05
CELL_UM  = 10.0
CELL_PX  = int(CELL_UM / PIXEL_UM)   # 200 px

# ── Resist model constants (AZ P4110) ─────────────────────────────────────────
DEV_EXPONENT       = 0.40
RESIST_SHARPNESS      = 12.0   # sigmoid steepness; lower = softer edge, more visible CD loss
CORNER_SENSITIVITY    = 0.65   # 2-D corner-dose enhancement → mouse bites at overdose
SCUM_MAX              = 0.18   # max resist residue (frac. of thickness) at zero develop
DARK_ETCH_MAX         = 0.12   # max resist thinning in masked areas at extreme over-develop
DIFFUSION_SIGMA_PX    = 2.0    # intrinsic resist diffusion blur (pixels); 2 px = 100 nm
                                # models PAC/acid molecular diffusion — active even at gap=0
                                # ensures penumbra exists for defect effects at perfect contact

# ── Aligner wavelengths ───────────────────────────────────────────────────────
WAVELENGTH_UM = 0.365

WAVELENGTHS = {
    "i-line  365 nm": 0.365,
    "g-line  436 nm": 0.436,
    "DUV     248 nm": 0.248,
}

# ── MJB3 defaults (calibrated to 90 mJ/cm² → 1 µm features) ─────────────────
DEFAULT_GAP_UM       =  2.0
DEFAULT_E_TH         = 65.0
DEFAULT_NOMINAL_DOSE = 90.0
DEFAULT_NOMINAL_DEV  = 60.0


# ── Broadband Hg lamp spectral model (cold-mirror band 320-460 nm) ───────────
# Source: OSRAM HBO 100W/2 typical spectral irradiance + Mack (1987) DNQ data.
# Irradiance fractions are relative to total power within 320-460 nm.
# DNQ sensitivity is the molar extinction coefficient relative to i-line.

HG_LINE_NAMES  = ["i-line", "h-line", "g-line"]
HG_WAVELENGTHS = [0.3650,   0.4047,   0.4358]   # µm
HG_IRR_FRACS   = [0.45,     0.22,     0.33]      # typical Hg lamp fractions
HG_DNQ_SENS    = [1.00,     0.60,     0.28]       # relative DNQ absorption

H_LINE_FRAC       = 0.22    # h-line is held fixed in the i/g slider model
HG_DEFAULT_SLIDER = HG_IRR_FRACS[0] / (HG_IRR_FRACS[0] + HG_IRR_FRACS[2])  # ≈ 0.577


def spectral_weights(ig_slider: float,
                     h_frac: float = H_LINE_FRAC,
                     flat_sensitivity: bool = False) -> list:
    """
    Build spectral line list from the i/g balance slider.

    ig_slider : 0 = all g-line, 1 = all i-line (h-line fraction is fixed)
    h_frac    : fraction of total dose attributed to h-line (fixed)
    flat_sensitivity : True → equal DNQ sensitivity per line (spectral-flat model)

    Returns list of (wavelength_um, irradiance_fraction, dnq_sensitivity).
    """
    remaining = 1.0 - h_frac
    w_i = ig_slider * remaining
    w_g = (1.0 - ig_slider) * remaining
    sens = [1.0, 1.0, 1.0] if flat_sensitivity else list(HG_DNQ_SENS)
    return [
        (HG_WAVELENGTHS[0], w_i,    sens[0]),
        (HG_WAVELENGTHS[1], h_frac, sens[1]),
        (HG_WAVELENGTHS[2], w_g,    sens[2]),
    ]


def broadband_aerial(mask: np.ndarray,
                     gap_um: float,
                     lines: list,
                     pixel_um: float = PIXEL_UM,
                     diffusion_sigma_px: float = DIFFUSION_SIGMA_PX,
                     dose_ratio: float = 1.0) -> np.ndarray:
    """
    Compute the DNQ-weighted, PSF-combined aerial image for broadband illumination.

    Each spectral line contributes its own Gaussian PSF (sigma ∝ sqrt(λ·gap)).
    The result is weighted by irradiance fraction × DNQ sensitivity and normalised
    so that open field = 1.0, regardless of spectral composition.

    lines : list of (wavelength_um, irradiance_fraction, dnq_sensitivity)
    """
    num   = np.zeros_like(mask, dtype=np.float32)
    denom = 0.0
    for wl, wt, sens in lines:
        if wt < 1e-4:
            continue
        opt_sigma = contact_psf_sigma_px(gap_um, wl, pixel_um)
        if dose_ratio > 1.5 and opt_sigma > 0.0:
            extra     = opt_sigma * 0.30 * (dose_ratio - 1.5)
            opt_sigma = math.sqrt(opt_sigma**2 + extra**2)
        eff_sigma = math.sqrt(opt_sigma**2 + diffusion_sigma_px**2)
        aerial_k  = gaussian_filter(mask, sigma=eff_sigma)
        num      += wt * sens * aerial_k
        denom    += wt * sens
    return (num / denom).astype(np.float32) if denom > 1e-8 else np.zeros_like(mask)


def effective_sigma_range(gap_um: float, lines: list,
                           pixel_um: float = PIXEL_UM) -> tuple:
    """Return (sigma_min_um, sigma_max_um) across active spectral lines."""
    sigmas = [
        0.5 * math.sqrt(wl * gap_um)
        for wl, wt, _ in lines if wt > 1e-4
    ] if gap_um > 0 else [0.0]
    return min(sigmas), max(sigmas)


# ── Optical PSF ───────────────────────────────────────────────────────────────

def contact_psf_sigma_px(gap_um: float,
                          wavelength_um: float = WAVELENGTH_UM,
                          pixel_um: float = PIXEL_UM) -> float:
    """Gaussian-equivalent PSF sigma (pixels) for contact/proximity lithography."""
    if gap_um <= 0.0:
        return 0.0
    return 0.5 * math.sqrt(wavelength_um * gap_um) / pixel_um


def resolution_limit_um(gap_um: float,
                         wavelength_um: float = WAVELENGTH_UM) -> float:
    """Printable half-pitch (µm): R ≈ sqrt(lambda * gap) / 2."""
    if gap_um <= 0.0:
        return 0.0
    return 0.5 * math.sqrt(wavelength_um * gap_um)


# ── Mask: Mixed L/S + contacts ────────────────────────────────────────────────

def make_mixed_mask(cell_px: int = CELL_PX,
                    pixel_um: float = PIXEL_UM,
                    scale: float = 1.0) -> np.ndarray:
    """Dark-field mixed mask: 2 µm & 1 µm L/S (left half) + square contacts (right half)."""
    N    = cell_px
    half = N // 2
    mask = np.zeros((N, N), dtype=np.float32)

    def stripe_cols(n, pitch_um, open_um):
        pitch = int(round(pitch_um * scale / pixel_um))
        open_ = int(round(open_um  * scale / pixel_um))
        if pitch < 1:
            return np.array([], dtype=int)
        idx = np.arange(n)
        return idx[idx % pitch < open_]

    def contact_idx(n, pitch_um, hole_um):
        pitch = int(round(pitch_um * scale / pixel_um))
        hole  = int(round(hole_um  * scale / pixel_um))
        if pitch < 1:
            return np.array([], dtype=int), np.array([], dtype=int)
        idx = np.arange(n)
        ok  = idx[idx % pitch < hole]
        return np.meshgrid(ok, ok, indexing='ij')

    cc = stripe_cols(half, 4.0, 2.0)
    if len(cc): mask[:half, cc] = 1.0
    cc = stripe_cols(half, 2.0, 1.0)
    if len(cc): mask[half:, cc] = 1.0
    rr, cc = contact_idx(half, 4.0, 2.0)
    if len(rr): mask[rr, half + cc] = 1.0
    rr, cc = contact_idx(half, 2.0, 1.0)
    if len(rr): mask[half + rr, half + cc] = 1.0
    return mask


# ── Internal helpers ──────────────────────────────────────────────────────────

def _compute_aerial(mask: np.ndarray,
                    gap_um: float,
                    wavelength_um: float = WAVELENGTH_UM,
                    pixel_um: float = PIXEL_UM,
                    dose_ratio: float = 1.0,
                    diffusion_sigma_px: float = DIFFUSION_SIGMA_PX) -> np.ndarray:
    """
    PSF-blurred aerial image with dose-dependent broadening above 1.5× nominal.

    Effective sigma = sqrt(sigma_optical² + sigma_diffusion²).
    sigma_diffusion (default DIFFUSION_SIGMA_PX) is the intrinsic resist chemistry
    blur floor — ensures a penumbra exists even at gap=0.
    In Pedagogical mode the caller passes a larger value to exaggerate edge effects.
    """
    opt_sigma = contact_psf_sigma_px(gap_um, wavelength_um, pixel_um)
    if dose_ratio > 1.5 and opt_sigma > 0.0:
        extra     = opt_sigma * 0.30 * (dose_ratio - 1.5)
        opt_sigma = math.sqrt(opt_sigma**2 + extra**2)
    eff_sigma = math.sqrt(opt_sigma**2 + diffusion_sigma_px**2)
    return gaussian_filter(mask, sigma=eff_sigma)


# ── Simulation ────────────────────────────────────────────────────────────────

def apply_standing_wave(aerial: np.ndarray,
                         R: float,
                         wavelength_um: float = WAVELENGTH_UM,
                         n_resist: float = 1.65,
                         pixel_um: float = PIXEL_UM) -> np.ndarray:
    """
    Sinusoidal standing-wave modulation strongest in the penumbra (aerial ≈ 0.5).
    Period ≈ λ/(2n) ≈ 110 nm for i-line on Si.
    R is the substrate reflectance fraction (0.0–1.0).
    """
    if R <= 0.0:
        return aerial
    period_um = wavelength_um / (2.0 * n_resist)
    period_px = period_um / pixel_um
    H, W = aerial.shape
    x = np.arange(W, dtype=np.float32)[None, :]
    y = np.arange(H, dtype=np.float32)[:, None]
    sw = R * (np.sin(2 * np.pi * x / period_px) +
              np.sin(2 * np.pi * y / period_px)) * 0.5
    penumbra_w = 4.0 * aerial * (1.0 - aerial)
    return np.clip(aerial + sw * penumbra_w, 0.0, 1.0).astype(np.float32)


def simulate(mask: np.ndarray,
             dose: float,
             develop: float,
             nominal_dose: float        = DEFAULT_NOMINAL_DOSE,
             nominal_develop: float     = DEFAULT_NOMINAL_DEV,
             gap_um: float              = DEFAULT_GAP_UM,
             e_th: float                = DEFAULT_E_TH,
             wavelength_um: float       = WAVELENGTH_UM,
             pixel_um: float            = PIXEL_UM,
             resist_sharpness: float    = RESIST_SHARPNESS,
             corner_sensitivity: float  = CORNER_SENSITIVITY,
             diffusion_sigma_px: float  = DIFFUSION_SIGMA_PX,
             spectral_lines: list       = None,
             broadband_sensor: bool     = True,
             scum_max_override: float   = None,
             thickness_scale: float     = 1.0,
             standing_wave_R: float     = 0.0) -> np.ndarray:
    """
    Simulate resist pattern for given dose and develop time.

    Physics
    -------
    1. PSF: Gaussian, sigma = 0.5*sqrt(lambda*gap); broadens at dose > 1.5× nominal.
    2. Corner-dose: |∇x(aerial)| × |∇y(aerial)| enhances exposure at 2-D corners,
       producing mouse bites at overdose.
    3. Clearing: sigmoid threshold — resist_sharpness controls CD-loss visibility.
    4. Scumming: thin resist floor in cleared areas at under-development.
    5. Dark erosion: slight resist thinning everywhere at over-development.

    Returns
    -------
    resist : float32 array in [0, 1]  (1 = full resist height, 0 = cleared)
    """
    dev_ratio = develop / nominal_develop

    if spectral_lines is not None:
        # ── Broadband path ────────────────────────────────────────────────────
        if not broadband_sensor:
            # dose is an i-line-only sensor reading; correct to total dose
            w_i = next((wt for wl, wt, _ in spectral_lines
                         if abs(wl - 0.365) < 0.01), H_LINE_FRAC)
            effective_dose = dose / max(w_i, 1e-3)
        else:
            effective_dose = dose
        dose_ratio = effective_dose / nominal_dose
        aerial = broadband_aerial(mask, gap_um, spectral_lines,
                                   pixel_um, diffusion_sigma_px, dose_ratio)
    else:
        # ── Monochromatic path (original) ─────────────────────────────────────
        dose_ratio = dose / nominal_dose
        aerial = _compute_aerial(mask, gap_um, wavelength_um, pixel_um,
                                  dose_ratio, diffusion_sigma_px)

    if standing_wave_R > 0.0:
        aerial = apply_standing_wave(aerial, standing_wave_R, wavelength_um,
                                     pixel_um=pixel_um)

    exposure  = aerial * dose_ratio
    threshold = (e_th / nominal_dose) * (nominal_develop / develop) ** DEV_EXPONENT

    # ── Corner-dose enhancement → mouse bites ────────────────────────────────
    if corner_sensitivity > 0.0 and dose_ratio > 1.0:
        gx         = np.gradient(aerial, axis=1)
        gy         = np.gradient(aerial, axis=0)
        corner_map = np.abs(gx) * np.abs(gy)
        peak       = corner_map.max()
        if peak > 1e-8:
            od_factor = (dose_ratio - 1.0) ** 1.5
            exposure  = exposure + od_factor * corner_sensitivity * (corner_map / peak) * threshold

    cleared = 1.0 / (1.0 + np.exp(-resist_sharpness * (exposure - threshold)))
    resist  = 1.0 - cleared

    _scum_max = scum_max_override if scum_max_override is not None else SCUM_MAX

    # ── Scumming at under-development ─────────────────────────────────────────
    if dev_ratio < 1.0:
        scum   = _scum_max * (1.0 - dev_ratio)
        resist = resist + scum * cleared

    # ── Dark erosion at over-development ──────────────────────────────────────
    if dev_ratio > 1.0:
        dark_etch = DARK_ETCH_MAX * min(1.0, (dev_ratio - 1.0) ** 0.6)
        resist    = resist * (1.0 - dark_etch)

    # ── Bake-induced thickness scaling ────────────────────────────────────────
    if thickness_scale != 1.0:
        resist = resist * thickness_scale

    return np.clip(resist, 0.0, 1.0).astype(np.float32)


def get_aerial_and_threshold(mask: np.ndarray,
                              dose: float,
                              develop: float,
                              nominal_dose: float       = DEFAULT_NOMINAL_DOSE,
                              nominal_develop: float    = DEFAULT_NOMINAL_DEV,
                              gap_um: float             = DEFAULT_GAP_UM,
                              e_th: float               = DEFAULT_E_TH,
                              wavelength_um: float      = WAVELENGTH_UM,
                              pixel_um: float           = PIXEL_UM,
                              diffusion_sigma_px: float = DIFFUSION_SIGMA_PX,
                              spectral_lines: list      = None,
                              broadband_sensor: bool    = True,
                              standing_wave_R: float    = 0.0):
    """Return (exposure_image, threshold_scalar) for profile visualization."""
    if spectral_lines is not None:
        if not broadband_sensor:
            w_i = next((wt for wl, wt, _ in spectral_lines
                         if abs(wl - 0.365) < 0.01), H_LINE_FRAC)
            dose = dose / max(w_i, 1e-3)
        dose_ratio = dose / nominal_dose
        aerial = broadband_aerial(mask, gap_um, spectral_lines,
                                   pixel_um, diffusion_sigma_px, dose_ratio)
    else:
        dose_ratio = dose / nominal_dose
        aerial     = _compute_aerial(mask, gap_um, wavelength_um, pixel_um,
                                     dose_ratio, diffusion_sigma_px)
    if standing_wave_R > 0.0:
        aerial = apply_standing_wave(aerial, standing_wave_R, wavelength_um,
                                     pixel_um=pixel_um)
    threshold = (e_th / nominal_dose) * (nominal_develop / develop) ** DEV_EXPONENT
    return aerial * dose_ratio, threshold


# ── Defect classification (used by pedagogical mode) ─────────────────────────

def compute_cd(resist: np.ndarray, cut_row: int, threshold: float = 0.5) -> int:
    """Total resist-present pixels along a horizontal cut. Proxy for summed line widths."""
    return int((resist[cut_row, :] > threshold).sum())


def classify_defect(resist: np.ndarray,
                    nom_resist: np.ndarray,
                    cut_row: int,
                    threshold: float = 0.5):
    """
    Classify the dominant process defect for a single simulated cell.

    Returns
    -------
    label    : str   — one of 'nominal', 'marginal', 'CD loss', 'bridging',
                       'scum', 'collapsed', 'no pattern'
    severity : float — 0.0 (nominal) … 1.0 (maximum defect)
    cd_pct   : float — signed CD deviation from nominal (%), e.g. -30 = 30% thinner
    """
    profile     = resist[cut_row, :]
    nom_profile = nom_resist[cut_row, :]

    nom_cd = int((nom_profile > threshold).sum())
    cd     = int((profile     > threshold).sum())

    if nom_cd == 0:
        return "no pattern", 1.0, 0.0

    cd_pct   = (cd - nom_cd) / nom_cd * 100.0
    cd_ratio = cd / nom_cd

    # Scum: resist present in nominally-cleared areas
    open_px = nom_profile < threshold
    scum_level = float(profile[open_px].mean()) if open_px.any() else 0.0

    if cd_ratio < 0.05:
        return "collapsed", 1.0, cd_pct
    if cd_ratio > 1.50:
        return "bridging", min(1.0, (cd_ratio - 1.0)), cd_pct
    if scum_level > 0.12:
        return "scum", min(1.0, scum_level / 0.25), cd_pct
    if cd_ratio < 0.70:
        return "CD loss", min(1.0, (1.0 - cd_ratio) / 0.5), cd_pct
    if cd_ratio > 1.20:
        return "bridging", min(1.0, (cd_ratio - 1.0) / 0.5), cd_pct
    if cd_ratio < 0.85 or cd_ratio > 1.15:
        return "marginal", min(1.0, abs(1.0 - cd_ratio) / 0.15), cd_pct

    return "nominal", 0.0, cd_pct


# ── Bake condition constants (AZ P4110, MJB3 hot plate) ──────────────────────
NOMINAL_SOFT_BAKE_T = 95.0    # °C
NOMINAL_SOFT_BAKE_t = 60.0    # seconds
HARD_BAKE_ONSET_T   = 110.0   # °C — thermal flow begins above this


def soft_bake_modifiers(T_bake: float, t_bake: float,
                         T_nom: float = NOMINAL_SOFT_BAKE_T,
                         t_nom: float = NOMINAL_SOFT_BAKE_t) -> dict:
    """
    Compute resist parameter modifiers from soft-bake conditions (AZ P4110).

    Over-bake  (T > T_nom or t > t_nom):
      Thermal DNQ decomposition consumes PAC before exposure → raises E_th.
      Disrupted PAC/novolak matrix → lower γ.

    Under-bake (T < T_nom or t < t_nom):
      Residual solvent → swollen film (higher thickness), elevated scumming,
      and non-uniform PAC distribution → lower γ.

    Returns dict: eth_scale, gamma_scale, scum_boost, thickness.
    """
    dT = T_bake - T_nom
    dt = t_bake - t_nom

    # E_th: Arrhenius-like over-bake increase; small reduction at under-bake
    eth_scale = (math.exp(0.025 * max(dT, 0.0) + 0.003 * max(dt, 0.0)) *
                 math.exp(0.008 * min(dT, 0.0) + 0.001 * min(dt, 0.0)))

    # γ: symmetric Gaussian reduction around nominal conditions
    gamma_scale = max(0.30, math.exp(-0.0012 * dT**2 - 0.00005 * dt**2))

    # Scum: only increases at under-bake (residual solvent)
    scum_boost = 0.008 * max(-dT, 0.0) + 0.001 * max(-dt, 0.0)

    # Thickness: under-bake → swollen; over-bake → slightly denser
    thickness = (1.0 + 0.004 * max(-dT, 0.0) - 0.002 * max(dT, 0.0)
                     + 0.001 * max(-dt, 0.0) - 0.0005 * max(dt, 0.0))
    thickness = max(0.85, min(1.15, thickness))

    return dict(eth_scale=eth_scale, gamma_scale=gamma_scale,
                scum_boost=scum_boost, thickness=thickness)


def peb_additional_sigma_px(T_peb: float, t_peb: float,
                              pixel_um: float = PIXEL_UM) -> float:
    """
    Extra PSF blur (pixels) from post-exposure bake for DNQ/Novolak resists.

    For DNQ resists PEB causes slight ICA lateral diffusion (no acid
    amplification).  Effect onset ~85 °C; returns 0.0 when T_peb <= 0.
    """
    if T_peb <= 0.0:
        return 0.0
    T_factor = max(0.0, (T_peb - 80.0) / 35.0)   # 0 at 80 °C, 1 at 115 °C
    t_factor = min(t_peb / 60.0, 3.0) ** 0.5
    return 0.06 * T_factor * t_factor / pixel_um   # max ~1.2 px at 115 °C


def apply_hard_bake(resist: np.ndarray,
                    T_hard: float,
                    t_hard_min: float,
                    T_onset: float = HARD_BAKE_ONSET_T,
                    pixel_um: float = PIXEL_UM) -> np.ndarray:
    """
    Apply hard-bake effects to a developed resist pattern.

    Reflow: Gaussian blur rounds feature edges (novolak softens above T_onset).
    Shrinkage: slight uniform subtraction narrows features at their edges
               (thermal cross-linking densifies the film).

    T_hard in °C; t_hard_min in minutes.  Pass T_hard=0 to skip.
    """
    if T_hard <= T_onset or t_hard_min <= 0.0:
        return resist.copy()

    T_excess = min((T_hard - T_onset) / 40.0, 1.0)   # 0 at 110 °C, 1 at 150 °C
    t_factor = min(t_hard_min / 30.0, 2.0) ** 0.5
    severity = T_excess * t_factor

    sigma_px = 3.5 * severity
    result   = gaussian_filter(resist.astype(np.float64),
                               sigma=sigma_px).astype(np.float32)
    shrink   = 0.10 * severity
    return np.maximum(result - shrink, 0.0).astype(np.float32)


def apply_hmds_bubbles(resist: np.ndarray,
                        density_per_um2: float,
                        radius_mean_um:  float,
                        radius_std:      float,
                        void_type:       str = "full",
                        rng: np.random.Generator = None,
                        pixel_um: float = PIXEL_UM) -> np.ndarray:
    """
    Superimpose HMDS-induced ammonia bubble defects on a resist pattern.

    Residual HMDS reacts during soft-bake to release NH₃, forming microbubbles
    at the resist-substrate interface that appear as circular voids after develop.

    density_per_um2 : Poisson-rate bubble density (typical 0.001–0.1 µm⁻²).
    radius_mean_um  : mean bubble radius (µm), lognormally distributed.
    radius_std      : lognormal σ of radius (dimensionless spread).
    void_type       : 'full'    — zero resist inside bubble (delamination).
                      'partial' — Gaussian depression (subsurface blister).
    rng             : numpy Generator for reproducibility.
    """
    if rng is None:
        rng = np.random.default_rng()

    H, W      = resist.shape
    cell_area = H * W * pixel_um ** 2
    n         = int(rng.poisson(max(density_per_um2 * cell_area, 0.0)))
    if n == 0:
        return resist.copy()

    result = resist.copy()
    Y_idx  = np.arange(H, dtype=np.float32)[:, None]
    X_idx  = np.arange(W, dtype=np.float32)[None, :]

    for _ in range(n):
        cx    = rng.uniform(0.0, W)
        cy    = rng.uniform(0.0, H)
        r_um  = float(rng.lognormal(math.log(max(radius_mean_um, 0.02)),
                                    max(radius_std, 0.01)))
        r_px  = r_um / pixel_um
        dist2 = (X_idx - cx) ** 2 + (Y_idx - cy) ** 2

        if void_type == "full":
            result[dist2 <= r_px ** 2] = 0.0
        else:
            thinning = 0.75 * np.exp(-0.5 * dist2 / (0.4 * r_px) ** 2)
            result   = np.maximum(result * (1.0 - thinning), 0.0)

    return np.clip(result, 0.0, 1.0).astype(np.float32)


# ── Renderers ─────────────────────────────────────────────────────────────────

def render_sem(resist: np.ndarray, rng: np.random.Generator = None) -> np.ndarray:
    if rng is None:
        rng = np.random.default_rng(42)
    gray = (22 + 138 * resist).astype(np.float32)
    edge = np.hypot(sobel(resist, axis=0), sobel(resist, axis=1))
    gray = np.clip(gray + edge * 65, 0, 255)
    gray = np.clip(gray + rng.normal(0, 7, gray.shape), 0, 255).astype(np.uint8)
    return np.stack([gray, gray, gray], axis=-1)


def render_color(resist: np.ndarray, **_) -> np.ndarray:
    r_c = np.array([0.83, 0.51, 0.04], np.float32)
    s_c = np.array([0.06, 0.12, 0.22], np.float32)
    img = resist[..., None] * r_c + (1 - resist[..., None]) * s_c
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def render_schematic(resist: np.ndarray, **_) -> np.ndarray:
    hard = (resist > 0.5).astype(np.float32)
    r_c  = np.array([0.76, 0.12, 0.12], np.float32)
    s_c  = np.array([0.96, 0.97, 0.98], np.float32)
    img  = hard[..., None] * r_c + (1 - hard[..., None]) * s_c
    return (img * 255).astype(np.uint8)


RENDERERS = {
    "SEM (grayscale)": render_sem,
    "False color":     render_color,
    "Schematic":       render_schematic,
}

STYLE_BG = {
    "SEM (grayscale)": "#080808",
    "False color":     "#0C1526",
    "Schematic":       "#F3F4F5",
}

STYLE_TXT = {
    "SEM (grayscale)": "white",
    "False color":     "white",
    "Schematic":       "#111111",
}

LEGEND_COLORS = {
    "SEM (grayscale)": [("#A8A8A8", "Resist (AZ P4110)"), ("#121212", "Substrate")],
    "False color":     [("#D48208", "Resist (AZ P4110)"), ("#0F1F38", "Substrate")],
    "Schematic":       [("#C21F1F", "Resist (AZ P4110)"), ("#F5F6F7", "Substrate")],
}
