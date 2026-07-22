"""
DOE experiment suggestion, data comparison, and adaptive model fitting.
Operates on (dose, develop, CD_nm) triplets measured from real wafer runs.
"""

import numpy as np
import warnings

try:
    from scipy.optimize import curve_fit
    SCIPY_OK = True
except ImportError:
    SCIPY_OK = False

try:
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import RBF, WhiteKernel
    from sklearn.preprocessing import StandardScaler
    GP_AVAILABLE = True
except ImportError:
    GP_AVAILABLE = False

import resist_sim as sim

# ── Public constants ──────────────────────────────────────────────────────────

GOALS = [
    "Calibrate E_th (dose-to-clear)",
    "Map full process window (2D grid)",
    "CD vs. dose  (fixed nominal develop)",
    "CD vs. develop  (fixed nominal dose)",
    "Nominal + flanks  (6 targeted conditions)",
    "Standing wave / substrate comparison",
]

FIT_METHODS = [
    "LS: E_th + γ  (2-param, min 4 pts)",
    "LS: E_th + γ + diffusion  (3-param, min 6 pts)",
    "Gaussian Process  (predictive, requires scikit-learn)",
]


# ── Data record ───────────────────────────────────────────────────────────────

class ExperimentRecord:
    """One row in the experiment table."""

    def __init__(self, dose: float, develop: float, purpose: str,
                 predicted_cd_nm: float = None, measured_cd_nm: float = None):
        self.dose             = float(dose)
        self.develop          = float(develop)
        self.purpose          = purpose
        self.predicted_cd_nm  = predicted_cd_nm
        self.measured_cd_nm   = measured_cd_nm

    @property
    def residual_nm(self):
        if self.measured_cd_nm is not None and self.predicted_cd_nm is not None:
            return self.measured_cd_nm - self.predicted_cd_nm
        return None

    def as_dict(self):
        return dict(dose=self.dose, develop=self.develop, purpose=self.purpose,
                    predicted_cd_nm=self.predicted_cd_nm,
                    measured_cd_nm=self.measured_cd_nm)


# ── Engine ────────────────────────────────────────────────────────────────────

class ExperimentEngine:
    """
    DOE engine: suggests protocols, stores measurements, fits model parameters.

    Workflow
    --------
    1. engine.set_sim_params(sp)            — call after each main render
    2. protocol = engine.suggest_protocol(goal)
    3. engine.set_measurement(row_idx, cd_nm)   — one row per real wafer data point
    4. result = engine.fit(method)          — runs when N ≥ n_min_for_fit
    5. text = engine.diagnose()             — human-readable comparison
    """

    N_MIN_DEFAULT = 4

    def __init__(self):
        self.protocol: list[ExperimentRecord] = []
        self.sim_params: dict = {}
        self.fitted_params: dict = {}
        self.n_min_for_fit: int = self.N_MIN_DEFAULT
        self._gp_model = None   # cached GP for active-learning suggestions

    # ── Sim params ────────────────────────────────────────────────────────────

    def set_sim_params(self, sp: dict):
        self.sim_params = sp
        # Recompute predicted CDs when params change (if protocol exists)
        for rec in self.protocol:
            rec.predicted_cd_nm = self._predict_cd_nm(rec.dose, rec.develop)

    # ── CD prediction ─────────────────────────────────────────────────────────

    def _predict_cd_nm(self, dose: float, develop: float,
                       override: dict = None) -> float:
        sp   = {**self.sim_params, **(override or {})}
        mask = sp.get("mask")
        if mask is None or mask.size == 0:
            return 0.0
        try:
            resist = sim.simulate(
                mask, dose, develop,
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
            cut_row = sp.get("cut_row", sim.CELL_PX // 4)
            return float(sim.compute_cd(resist, cut_row) * sim.PIXEL_UM * 1000)
        except Exception:
            return 0.0

    # ── Protocol generation ───────────────────────────────────────────────────

    def suggest_protocol(self, goal: str) -> list[ExperimentRecord]:
        sp    = self.sim_params
        nom_d = sp.get("nominal_dose", 90.0)
        nom_t = sp.get("nominal_develop", 60.0)
        e_th  = sp.get("e_th", 65.0)
        records: list[ExperimentRecord] = []

        def _rec(d, t, purpose):
            return ExperimentRecord(
                dose=round(d), develop=round(t), purpose=purpose,
                predicted_cd_nm=self._predict_cd_nm(round(d), round(t)))

        if "Calibrate E_th" in goal:
            pts = [
                (e_th * 0.40, "Far below E_th — all resist retained"),
                (e_th * 0.65, "Below E_th — expect no clearing"),
                (e_th * 0.90, "Just below E_th — partial clearing onset"),
                (e_th * 1.00, "At E_th — threshold condition"),
                (e_th * 1.25, "+25 % overdose"),
                (e_th * 1.60, "+60 % overdose"),
                (e_th * 2.00, "2× overdose — strong CD loss"),
            ]
            for d, p in pts:
                records.append(_rec(d, nom_t, p))

        elif "Map full process window" in goal:
            for dose_f in [0.70, 0.85, 1.00, 1.15, 1.30]:
                for dev_f in [0.70, 0.85, 1.00, 1.15, 1.30]:
                    d, t = nom_d * dose_f, nom_t * dev_f
                    if abs(dose_f - 1.0) < 0.01 and abs(dev_f - 1.0) < 0.01:
                        p = "Nominal condition"
                    else:
                        pd = (dose_f - 1.0) * 100
                        pt = (dev_f  - 1.0) * 100
                        p  = f"D{pd:+.0f}% / t{pt:+.0f}%"
                    records.append(_rec(d, t, p))

        elif "CD vs. dose" in goal:
            for f, tag in [(0.50, "−50%"), (0.65, "−35%"), (0.80, "−20%"),
                           (0.90, "−10%"), (1.00, "nominal"), (1.10, "+10%"),
                           (1.25, "+25%"), (1.50, "+50%"), (2.00, "+100%")]:
                records.append(_rec(nom_d * f, nom_t, f"Dose {tag}"))

        elif "CD vs. develop" in goal:
            for f, tag in [(0.33, "1/3×"), (0.50, "1/2×"), (0.67, "2/3×"),
                           (0.80, "−20%"), (1.00, "nominal"), (1.25, "+25%"),
                           (1.50, "+50%"), (2.00, "2×"), (3.00, "3×")]:
                records.append(_rec(nom_d, nom_t * f, f"Develop {tag}"))

        elif "Nominal + flanks" in goal:
            pts = [
                (nom_d * 0.75, nom_t,        "Under-exposed (−25%)"),
                (nom_d,        nom_t,         "Nominal"),
                (nom_d * 1.25, nom_t,         "Over-exposed (+25%)"),
                (nom_d,        nom_t * 0.60,  "Under-developed (−40%)"),
                (nom_d,        nom_t * 1.50,  "Over-developed (+50%)"),
                (nom_d * 1.25, nom_t * 1.25,  "Both over: dose+dev +25%"),
            ]
            for d, t, p in pts:
                records.append(_rec(d, t, p))

        elif "Standing wave" in goal:
            for substrate, R in [("SiO₂/Si thermal (R≈0.05)",  nom_d),
                                  ("Bare Si (R≈0.35)",           nom_d),
                                  ("Al metal (R≈0.85)",          nom_d)]:
                records.append(ExperimentRecord(
                    dose=round(nom_d), develop=round(nom_t),
                    purpose=f"Nominal on {substrate} — inspect sidewall scallop",
                    predicted_cd_nm=self._predict_cd_nm(nom_d, nom_t)))

        self.protocol = records
        return records

    # ── Measurement management ────────────────────────────────────────────────

    def set_measurement(self, row_idx: int, cd_nm: float):
        if 0 <= row_idx < len(self.protocol):
            self.protocol[row_idx].measured_cd_nm = cd_nm if cd_nm > 0 else None

    def clear_measurements(self):
        for r in self.protocol:
            r.measured_cd_nm = None
        self.fitted_params = {}
        self._gp_model     = None

    def measured_records(self) -> list:
        return [r for r in self.protocol if r.measured_cd_nm is not None]

    # ── Model fitting ─────────────────────────────────────────────────────────

    def fit(self, method: str) -> dict:
        measured = self.measured_records()
        n_min    = 6 if "3-param" in method else self.n_min_for_fit
        if len(measured) < n_min:
            return {"error": f"Need ≥ {n_min} measurements for this method "
                             f"({len(measured)} entered so far)."}
        if "GP" in method:
            return self._fit_gp(measured)
        return self._fit_ls(measured, three_param="3-param" in method)

    def _fit_ls(self, measured: list, three_param: bool = False) -> dict:
        if not SCIPY_OK:
            return {"error": "scipy not installed — cannot run LS fit."}

        sp      = self.sim_params
        mask    = sp.get("mask")
        nom_d   = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
        nom_t   = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)
        gap_um  = sp.get("gap_um",          sim.DEFAULT_GAP_UM)
        wl_um   = sp.get("wavelength_um",   sim.WAVELENGTH_UM)
        c_sens  = sp.get("corner_sensitivity", sim.CORNER_SENSITIVITY)
        diff_px = sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX)
        sl      = sp.get("spectral_lines")
        bb      = sp.get("broadband_sensor", True)
        sw_R    = sp.get("standing_wave_R", 0.0)
        cut_row = sp.get("cut_row", sim.CELL_PX // 4)
        e0      = sp.get("e_th", sim.DEFAULT_E_TH)
        g0      = sp.get("resist_sharpness", sim.RESIST_SHARPNESS)

        doses   = np.array([r.dose          for r in measured])
        devs    = np.array([r.develop       for r in measured])
        cds_nm  = np.array([r.measured_cd_nm for r in measured])

        def _model(X, *args):
            e_th   = args[0]
            gamma  = args[1]
            d_px   = args[2] if len(args) > 2 else diff_px
            out    = []
            for d, t in zip(X[0], X[1]):
                try:
                    r  = sim.simulate(
                        mask, float(d), float(t),
                        nominal_dose=nom_d, nominal_develop=nom_t,
                        gap_um=gap_um, e_th=float(e_th),
                        wavelength_um=wl_um,
                        resist_sharpness=float(gamma),
                        corner_sensitivity=c_sens,
                        diffusion_sigma_px=float(d_px),
                        spectral_lines=sl, broadband_sensor=bb,
                        standing_wave_R=sw_R)
                    cd = sim.compute_cd(r, cut_row) * sim.PIXEL_UM * 1000
                except Exception:
                    cd = 0.0
                out.append(cd)
            return np.array(out)

        try:
            if three_param:
                p0     = [e0, g0, diff_px]
                bounds = ([5.0, 1.0, 0.5], [500.0, 30.0, 20.0])
            else:
                p0     = [e0, g0]
                bounds = ([5.0, 1.0], [500.0, 30.0])

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                popt, pcov = curve_fit(_model, (doses, devs), cds_nm,
                                       p0=p0, bounds=bounds, maxfev=3000)

            perr   = np.sqrt(np.diag(np.clip(pcov, 0, 1e12)))
            cd_hat = _model((doses, devs), *popt)
            rms    = float(np.sqrt(np.mean((cd_hat - cds_nm) ** 2)))

            result = dict(
                method=f"LS {'3-param' if three_param else '2-param'}",
                e_th=float(popt[0]),       e_th_err=float(perr[0]),
                gamma=float(popt[1]),      gamma_err=float(perr[1]),
                rms_nm=rms, converged=True,
            )
            if three_param:
                result["diffusion_px"]  = float(popt[2])
                result["diff_err"]      = float(perr[2])

            self.fitted_params = result
            # Update predicted CDs in all protocol rows
            override = {"e_th": result["e_th"], "resist_sharpness": result["gamma"]}
            if three_param:
                override["diffusion_sigma_px"] = result["diffusion_px"]
            for rec in self.protocol:
                rec.predicted_cd_nm = self._predict_cd_nm(
                    rec.dose, rec.develop, override=override)

        except Exception as exc:
            result = {"error": str(exc), "converged": False}
            self.fitted_params = result

        return result

    def _fit_gp(self, measured: list) -> dict:
        if not GP_AVAILABLE:
            return {"error": ("scikit-learn not installed — "
                              "pip install scikit-learn  to enable GP fitting.")}

        sp    = self.sim_params
        nom_d = sp.get("nominal_dose",    sim.DEFAULT_NOMINAL_DOSE)
        nom_t = sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)

        doses  = np.array([[r.dose, r.develop] for r in measured])
        cds_nm = np.array([r.measured_cd_nm    for r in measured])

        scaler = StandardScaler().fit(doses)
        X_sc   = scaler.transform(doses)

        kernel = (RBF(length_scale=[1.0, 1.0],
                      length_scale_bounds=(0.05, 20.0))
                  + WhiteKernel(noise_level=500.0,
                                noise_level_bounds=(10.0, 1e5)))
        gp = GaussianProcessRegressor(kernel=kernel, n_restarts_optimizer=6,
                                       normalize_y=True)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            gp.fit(X_sc, cds_nm)

        # Active-learning: grid search for highest-uncertainty next condition
        d_grid = np.linspace(nom_d * 0.5, nom_d * 2.0, 20)
        t_grid = np.linspace(nom_t * 0.3, nom_t * 2.5, 20)
        DD, TT = np.meshgrid(d_grid, t_grid)
        X_grid = np.column_stack([DD.ravel(), TT.ravel()])
        X_g_sc = scaler.transform(X_grid)

        _, std = gp.predict(X_g_sc, return_std=True)
        best   = int(np.argmax(std))
        next_d = float(X_grid[best, 0])
        next_t = float(X_grid[best, 1])

        self._gp_model   = (gp, scaler)
        result = dict(
            method="GP",
            converged=True,
            next_dose=round(next_d),
            next_develop=round(next_t),
            max_uncertainty_nm=float(std[best]),
        )
        self.fitted_params = result
        return result

    # ── Diagnosis text ────────────────────────────────────────────────────────

    def diagnose(self) -> str:
        measured = self.measured_records()
        if not measured:
            return "No measurements entered yet.  Enter values in the 'Measured CD (nm)' column."

        lines = [f"Data: {len(measured)} of {len(self.protocol)} conditions measured.\n"]

        fp = self.fitted_params
        if not fp:
            # Raw comparison against original model
            lines.append("── Predicted vs. measured (original model parameters) ──")
            resids = []
            for r in measured:
                diff = (r.measured_cd_nm or 0) - (r.predicted_cd_nm or 0)
                resids.append(diff)
                flag = "  ⚠" if abs(diff) > 100 else ""
                lines.append(f"  D={r.dose:.0f} mJ/cm²  t={r.develop:.0f} s"
                             f"  pred={r.predicted_cd_nm or 0:.0f} nm"
                             f"  meas={r.measured_cd_nm:.0f} nm"
                             f"  Δ={diff:+.0f} nm{flag}")
            if resids:
                rms = float(np.sqrt(np.mean(np.array(resids)**2)))
                lines.append(f"\nRMS residual (original model): {rms:.1f} nm")
                if rms > 150:
                    lines.append("→ Large residuals suggest model parameters "
                                 "differ from your process.  Try running a fit.")
            return "\n".join(lines)

        if fp.get("error"):
            lines.append(f"Fit error: {fp['error']}")
            return "\n".join(lines)

        method = fp.get("method", "")
        lines.append(f"── Fit method: {method} ──")

        if method == "GP":
            lines.append(f"GP converged with {len(measured)} data points.")
            lines.append(f"\nNext suggested measurement (highest GP uncertainty):")
            lines.append(f"  Dose = {fp['next_dose']} mJ/cm²"
                         f"  Develop = {fp['next_develop']} s")
            lines.append(f"  Predicted CD uncertainty: ±{fp['max_uncertainty_nm']:.0f} nm (1σ)")
            lines.append("\nNote: GP does not directly revise E_th or γ.")
            lines.append("Run LS fit once you have ≥ 4 points to update physical params.")
        else:
            sp      = self.sim_params
            orig_e  = sp.get("e_th",              sim.DEFAULT_E_TH)
            orig_g  = sp.get("resist_sharpness",  sim.RESIST_SHARPNESS)
            fit_e   = fp.get("e_th",  orig_e)
            fit_g   = fp.get("gamma", orig_g)
            de      = fit_e - orig_e
            dg      = fit_g - orig_g

            lines.append(f"  E_th:  {orig_e:.1f} → {fit_e:.1f} mJ/cm²"
                         f"  ({de:+.1f}) ±{fp.get('e_th_err', 0):.1f}")
            lines.append(f"  γ:     {orig_g:.1f} → {fit_g:.1f}"
                         f"  ({dg:+.1f}) ±{fp.get('gamma_err', 0):.2f}")
            if "diffusion_px" in fp:
                orig_d = sp.get("diffusion_sigma_px", sim.DIFFUSION_SIGMA_PX)
                fit_d  = fp["diffusion_px"]
                lines.append(f"  σ_diff: {orig_d:.1f} → {fit_d:.1f} px"
                             f"  ({fit_d-orig_d:+.1f}) ±{fp.get('diff_err', 0):.2f}")
            lines.append(f"  RMS residual: {fp.get('rms_nm', 0):.1f} nm\n")

            if abs(de) > 5:
                direction = "harder" if de > 0 else "easier"
                lines.append(f"→ E_th shift {de:+.1f} mJ/cm²: resist is {direction} to "
                             f"clear than the default model assumes.  "
                             f"Common causes: {'over-baked' if de > 0 else 'under-baked'} "
                             f"resist, aged developer, or batch variation.")
            else:
                lines.append("→ E_th matches model well (within ±5 mJ/cm²).")

            if abs(dg) > 2:
                direction = "sharper" if dg > 0 else "softer"
                lines.append(f"→ γ shift {dg:+.1f}: resist edge response is {direction} than "
                             f"modelled.  {'Check developer concentration.' if dg > 0 else 'Check soft-bake uniformity.'}")
            else:
                lines.append("→ γ matches model well (within ±2).")

            if "diffusion_px" in fp:
                diff_nm = fp["diffusion_px"] * sim.PIXEL_UM * 1000
                if diff_nm > 130:
                    lines.append(f"→ Fitted diffusion σ = {diff_nm:.0f} nm (>100 nm default): "
                                 f"consider enabling PEB or checking resist age.")
            lines.append("\nClick [Apply Fitted Params] to update E_th and γ spinboxes.")

        return "\n".join(lines)
