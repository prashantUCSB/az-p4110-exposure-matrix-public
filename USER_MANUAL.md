# User Manual — AZ P4110 / AZ400K Process Window Simulator

Audience: lab members with basic contact-lithography experience.  
This tool simulates how dose and development time interact to produce resist patterns on
wafers, using the MJB3 aligner + AZ P4110 positive photoresist + AZ400K (1:4) developer.

---

## 1. Quick Start

Windows (recommended): double-click `run_gui.bat`, or run it from a shell:

```sh
.\run_gui.bat
```

This launches the app with `pythonw.exe` (no console window) and writes any crash
output to `gui_error.log` in the project root.

Any platform, from an activated virtual environment:

```sh
python app_gui.py
```

The window is split into a **left control panel** and a **right figure canvas**.
Adjust any control and the matrix re-renders automatically (120 ms debounce).
Click **Generate Now** to force an immediate render.

---

## 2. Reading the Matrix

The exposure matrix is a 2-D grid:

| Axis                   | Meaning                                               |
| ---------------------- | ----------------------------------------------------- |
| Columns (left → right) | UV dose (mJ/cm²), under-exposed → over-exposed        |
| Rows (top → bottom)    | Development time (s), under-developed → over-developed |

**Column 0** — ideal mask pattern (dark-field: white = clear, black = chrome).  
**Column 1 (gold border)** — nominal condition, always rendered regardless of sweep range.  
**Columns 2 … N+1** — the parameter sweep grid.

A gold border also highlights any sweep cell that exactly matches the nominal condition.

**Bottom row** — compact 1-D resist-height profile strips.

- *Realistic mode:* all develop times overlaid as colored lines (blue = short, red = long);
  dashed gold = nominal profile; leftmost cell = mask geometry.
- *Pedagogical — Demo mode:* waterfall (ridge) plot — one filled band per develop time
  stacked vertically, giving a pseudo cross-section view of the full develop-time sweep.

### Process-window overlay (Pedagogical modes)

Each sweep cell is colour-coded by its dominant defect:

| Border / badge colour | Defect                                         |
| --------------------- | ---------------------------------------------- |
| Green                 | Nominal — within ±15 % CD                      |
| Yellow                | Marginal — CD deviation 15–30 %                |
| Orange                | CD loss — lines thinning, contacts widening    |
| Red-orange            | Bridging — resist bridging gaps                |
| Pink                  | Scum — resist residue in cleared areas         |
| Red                   | Collapsed — features dissolved or unresolved   |
| Grey                  | No pattern                                     |

A defect badge in the top-left corner of each non-nominal cell shows the label and
the signed CD % deviation (e.g. `CD loss / −31%`).

### Clicking a cell

Click **any simulation cell** (including the nominal column) to open the **Profile Detail**
dialog. It shows:

- Selected cell image vs. nominal image for direct comparison.
- **Horizontal profile** at the current cut row: resist height (white/dark), aerial
  exposure (orange dashed), clearing threshold (red dotted), nominal profile (gold dashed).
- **Vertical profile** at the image center column.

The dialog is **resizable and maximizable** — drag the corner or click the maximize button
to expand the plots for detailed inspection.

---

## 3. Control Panel Reference

### Mask Pattern

| Control              | Effect                                                                      |
| -------------------- | --------------------------------------------------------------------------- |
| Mixed L/S + Contacts | 2 µm and 1 µm line/space arrays (left half) + contact holes (right half)   |
| USAF 1951            | Three USAF groups centred on MFS; use USAF ref. MFS to set the group       |
| Squares Grid         | N×N array of squares from Min size to Max size                              |
| GDS / OASIS File     | Load a GDSII (.gds) or OASIS (.oas) mask — see §3a below                   |

Squares-only controls (visible when Squares is selected):

| Control  | Range       | Meaning                     |
| -------- | ----------- | --------------------------- |
| Grid N×N | 2–5         | Number of squares per side  |
| Min size | 0.05–20 µm  | Smallest square edge length |
| Max size | 0.05–20 µm  | Largest square edge length  |

---

### §3a  GDS / OASIS File Import

#### Loading a file

Click **Browse GDS…**, select a `.gds`, `.gds2`, or `.oas` file.
Format is detected automatically from the extension.
The label shows `FORMAT · X.XX MB` after loading.
Click **Stats** to compute the OASIS compression ratio vs equivalent GDSII (on demand).

#### Cell and layer selection

| Control     | Meaning                                                                  |
| ----------- | ------------------------------------------------------------------------ |
| Cell combo  | Top-level cell to simulate; auto-populated from the file                 |
| Layer combo | Layer : datatype pair to simulate (`Layer N : DT M`)                     |
| Dark-field  | Polygons = clear openings, the rest chrome. For files drawn as the openings, as UCSB TCR plates are (drawn = clear). The default |
| Light-field | Inverted: polygons = chrome, the rest clear. For files drawn as the chrome, such as the test GDS fixture below |

Pick the polarity from how the file was drawn, not from how much of the plate is chrome: a
mostly-chrome TCR plate is drawn as its openings, so it is Dark-field. If a crop prints
inverted (resist where you expect openings), switch the polarity.

#### Crop window

| Mode             | Pixel scale | Notes                                                           |
| ---------------- | ----------- | --------------------------------------------------------------- |
| Fixed (~25.6 µm) | 50 nm/px    | Fully calibrated — PSF and profile units match physical reality |
| Custom N µm      | N/512 nm/px | Pattern rescaled to fit; PSF uncalibrated; scale shown in label |

#### Interactive crop preview

Click **Set Crop Centre from Preview…**. The preview renders polygons as vector patches
(resolution-independent, no pixelation at any zoom level).

| Mode          | Interaction                                                                       |
| ------------- | --------------------------------------------------------------------------------- |
| 🔍 Zoom       | Drag box → zoom in (undo stack); scroll wheel → zoom; dbl-click → undo; ⌂ reset  |
| ✂ Crop        | Drag square box → sets crop centre + window; click → moves centre only            |
| Close on crop | Checkbox to auto-close the dialog after each crop drag                            |

The rubber-band overlay is drawn using matplotlib blitting so full polygon
re-render is not triggered on every mouse-move — the dialog stays smooth even
for large OAS files with thousands of polygons.

The crop square displayed during the drag is identical to the crop window that
the simulator will use: both enforce `size = max(|dx|, |dy|)` so the result is
always a square, and the centre is computed from the squared coordinates (not
the raw mouse release coordinates).

#### Crop Region display panel

After setting a crop, the **Crop Region** panel (bottom of column 0) shows a
512 px rasterisation of the GDS geometry inside the crop window.  This is
separate from the 200 px simulation mask used by the physics engine and gives
a faithful reproduction of the GDS at fine spatial scales.

- Features ≥ 0.4 µm (8 px at 50 nm/px) render correctly because the rasteriser
  uses up to 4× adaptive supersampling, box-averaged down so each output pixel
  holds the exact polygon area coverage fraction.
- A red horizontal line marks the profile cut row scaled to display resolution.
- The panel is cached: changing dose or development time does not re-rasterise
  the mask; only a new crop window, cell, or layer triggers a recalculation.

#### Save crop as OAS + PNG

The footer button in the crop dialog clips polygons to the crop window (boolean
intersection) and saves two files:

- An OASIS vector file with a single cell `CROP_REGION`
- A PNG raster of the simulation mask at 512 × 512 px

#### Test GDS fixture

Run `python generate_test_gds.py` to create `test_files/test_mask.gds` with cells
`MIXED_MASK`, `SQUARES_GRID`, and `LS_ARRAY` for verifying the import pipeline
against known geometry. Its polygons are the chrome, so load it with **Light-field**
polarity; with Dark-field every cell prints inverted.

---

### Profile Cut Row

A **horizontal slider** between "Top (0)" and "Bot (N−1)" labels selects the y-row used
for all 1-D profile strips at the bottom of the matrix.

- A **red line** is drawn across every cell image at the current cut row so you always
  know which features are being profiled.
- A live label shows `row N px · y = X.XX µm`.
- Switching mask type resets the row to a sensible default (first tile centre for Squares,
  CELL_PX/4 for USAF and Mixed).
- Clicking any matrix cell also snaps the cut row automatically.

---

### Aligner / Optics

| Control           | Range             | Meaning                                                                                                                        |
| ----------------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Wavelength        | i / h / g / DUV   | Illumination wavelength                                                                                                        |
| Mask-wafer gap    | 0–200 µm          | Physical gap. 0 = ideal contact. MJB3 soft contact ≈ 1–5 µm. Even at gap = 0 a 100 nm diffusion blur floor is applied.       |
| E_th              | 5–500 mJ/cm²      | Dose-to-clear in fully open areas. AZ P4110 ≈ 50–80 mJ/cm² at 1 µm thickness.                                                |
| Resist sharpness γ | 3–30             | Sigmoid steepness of the clearing threshold. **Lower = softer edges, more visible CD loss and bridging.** Mode sets this automatically. |
| Mask λ (scale)    | 0.1–10×           | Multiplies all mask feature and pitch sizes. λ < 1 shrinks, λ > 1 enlarges.                                                   |
| USAF ref. MFS     | 0.1–20 µm         | Minimum feature size for automatic USAF group selection (USAF mask only).                                                      |

The live readout below the gap control shows:

- At gap > 0: `PSF σ_eff ≈ X.XXX µm | R_lim ≈ X.XXX µm` (effective σ = optical + diffusion in quadrature)
- At gap = 0: `PSF σ = 0 µm  +  diffusion 0.100 µm  (ideal contact)`

**R_lim** is the Fresnel contact resolution limit: R ≈ √(λ · gap) / 2.

---

### UV Dose Axis

| Control   | Meaning                                                              |
| --------- | -------------------------------------------------------------------- |
| Min / Max | Dose range for the sweep (mJ/cm²)                                   |
| Steps     | Number of dose columns (2–8)                                        |
| Nominal   | Working dose. The pinned nominal column is always rendered at this value. |

---

### Development Time Axis

| Control   | Meaning                                                       |
| --------- | ------------------------------------------------------------- |
| Min / Max | Develop time range for the sweep (s)                         |
| Steps     | Number of develop-time rows (2–8)                            |
| Nominal   | Working develop time. Marked with ★ on the row label.        |

---

### Bake Conditions

Nominal soft-bake for AZ P4110 on the MJB3 hot plate: **95 °C / 60 s**.

#### Soft Bake

| Control | Range | Effect |
| ------- | ----- | ------ |
| Temperature | 70–130 °C | Over-bake (> 95 °C): DNQ thermal decomposition raises E_th (up to 2.4× at 130 °C) and degrades γ. Under-bake (< 95 °C): residual solvent increases scumming and swells film. |
| Duration | 20–180 s | Same trends as temperature, weaker scaling. |
| Sweep bake T | checkbox | Replaces the dose axis with a soft-bake temperature sweep. Column titles show °C instead of mJ/cm². Use this to visualise the bake process window. |

#### Post-Exposure Bake (PEB)

AZ P4110 is a DNQ/Novolak resist — PEB causes only minor indene-carboxylic-acid (ICA) lateral
diffusion; there is no acid amplification. The effect onset is ~80 °C with a maximum of ~1.2 px
additional PSF blur at 115 °C / 3 min. Enable PEB for completeness; leave disabled for most runs.

#### Hard Bake

Applied **after development** (e.g. as an etch-mask anneal). Onset temperature: 110 °C.

| Effect | Model |
| ------ | ----- |
| Reflow | Gaussian edge rounding, σ up to 3.5 px at 150 °C / 30 min |
| Shrinkage | Uniform resist thinning up to 10 % at maximum severity |

---

### Defect Overlays — HMDS Ammonia Bubbles

HMDS (hexamethyldisilazane) surface priming can trap ammonia gas at the resist–substrate
interface. Outgassing during soft bake nucleates circular voids or subsurface blisters.

| Control | Range | Meaning |
| ------- | ----- | ------- |
| Enable | checkbox | Toggles the HMDS bubble defect model |
| Full void | radio | Resist = 0 inside each bubble (complete delamination) |
| Partial blister | radio | Gaussian depression; max 75 % thinning at centre (thin resist layer still present) |
| Density | 0.0001–0.01 /µm² | Mean bubbles per unit area — Poisson process |
| Mean radius | 0.1–5 µm | Log-normal distribution mean radius |
| Radius spread σ | 0.1–1.0 | Log-normal σ; higher = wider size distribution |

Bubbles appear as dark circular features in the 2-D images and as dips in the profile strip
wherever a bubble crosses the cut row. The random seed is fixed (42) so the spatial pattern
stays stable while other parameters are varied; changing any bubble parameter reshuffles
the placement.

---

### Render Style

| Style          | Description                                                     |
| -------------- | --------------------------------------------------------------- |
| SEM (grayscale) | Simulates SEM image: bright resist, dark substrate, noisy edges |
| False color    | Amber resist on dark blue substrate; saturated and high-contrast |
| Schematic      | Binary red/white; best for printing or measuring CD by eye      |

---

### Simulation Mode *(toggle button)*

The **Mode** button cycles through three presets. Click once to advance; the button
label always shows the current mode and the next one.

| Mode                  | γ | Diffusion floor | Corner sens. | Defect overlay    | Profile strip   |
| --------------------- | - | --------------- | ------------ | ----------------- | --------------- |
| **Realistic**         | 12 | 2 px (100 nm)  | 0.65         | off               | colored lines   |
| **Pedagogical — Lab** | 8  | 4 px (200 nm)  | 1.0          | borders + badges  | colored lines   |
| **Pedagogical — Demo**| 5  | 6 px (300 nm)  | 1.5          | borders + badges  | waterfall ridges |

- **Realistic** — accurate to MJB3 / AZ P4110 calibration; use for process verification.
- **Pedagogical — Lab** — moderately exaggerated; defects appear at ≈1.5–2× nominal
  deviation. Good for lab-manual demonstrations.
- **Pedagogical — Demo** — maximum exaggeration; defects appear even at ≈1.2× nominal.
  Use for classroom or first-pass teaching where the effect must be obvious.

Switching mode also updates the γ spinbox so you can see and further adjust the value.

---

## 4. Interpreting Defect Modes

### Under-exposure (left columns)

- Features are **wider than nominal** (positive resist: unexposed areas stay).
- Contacts may not open — the gap is still resist-covered.
- Extreme under-exposure: wafer surface fully coated, no pattern.

### Over-exposure (right columns)

- Features are **narrower** (lines thin, contacts widen). This is CD loss.
- At 2–3× nominal dose, **mouse bites** appear at the corners of square contacts: corners
  receive light from two sides, clearing before the straight edges.
- At extreme over-exposure, lines disappear entirely (collapsed).
- The dose-dependent PSF broadening adds a slight additional blur above 1.5× nominal.
- *Note: positive resist narrows at overdose; negative resist would broaden.*

### Under-development (top rows)

- Similar to under-exposure: features wider, gaps may not clear.
- **Scumming** — thin resist residue remains in nominally-cleared areas. Visible as a
  grey tint in SEM mode. Scales linearly from 0 (at nominal develop) to 18 % resist
  thickness (at zero develop time).

### Over-development (bottom rows)

- Similar to over-exposure: features narrow, edges recede.
- **Dark-area erosion** — unexposed resist thins slightly. Visible as reduced brightness
  in SEM mode. Maximum 12 % thinning at 2× nominal develop.
- Fine isolated features can dissolve completely.

### Bridging (under-exposure + tight pitch)

- Adjacent features fail to separate — resist bridges the gap.
- Most visible at low γ and 1 µm L/S pitch.
- In Pedagogical mode the badge reads `bridging / +XX%` (CD wider than nominal).

---

## 5. Recommended Workflows

### Finding the process window

1. Set Nominal dose and develop to your lab recipe.
2. Set Min/Max dose to ±50 % of nominal (e.g. 45–135 mJ/cm² for 90 mJ/cm² nominal).
3. Set Min/Max develop to ±50 % of nominal (e.g. 30–90 s for 60 s nominal).
4. Steps = 4 gives a 4×4 grid.
5. The gold nominal column shows the target; cells to the left/right/top/bottom show the
   effect of each perturbation.

### Checking resolution limits

1. Select USAF 1951 mask.
2. Set USAF ref. MFS to your target feature size.
3. Vary gap from 0 to 10 µm and watch the PSF σ_eff readout and the matrix images.
4. The finest USAF group label (right = "fine") shows where resolution breaks down.

### Teaching / defect demonstration

1. Click the **Mode** button until it shows `Mode: Pedagogical — Demo`.
2. Set dose range to 30–400 mJ/cm² with Steps = 6.
3. Set develop range to 10–180 s with Steps = 6.
4. The matrix cells are immediately colour-coded by defect with percentage labels.
5. Click any red or pink cell to open the profile detail and show the threshold
   crossing and resist erosion quantitatively.
6. Switch to **Pedagogical — Lab** for a less exaggerated view closer to real process
   behaviour.

### Comparing with a laboratory H-D contrast curve

Run `python plot_hd_curve.py` to generate `hd_curve_az_p4110.png` — a simulated
H-D (Hurter-Driffield) contrast curve using the same sigmoid model as the simulator.

**Procedure:**

1. Expose a blank resist chip at 4 doses that span the clearing region
   (e.g. 30, 50, 70, 110 mJ/cm²). Develop at your fixed recipe time.
2. Measure remaining resist thickness at each dose with a profilometer.
   Use a bare-substrate reference next to each dose zone (scratch, over-exposed strip,
   or the highest-dose zone if it clears completely).
3. Plot your measured points on `hd_curve_az_p4110.png`. White circles = transition region;
   grey circles = plateau or fully cleared (exclude from fit).
4. Fit a line through the transition points on the log-dose axis.
   Extrapolate to T = 0 → read off **E_th** (dose-to-clear).
5. Compute **γ = |slope (µm/decade)| / T₀** from your fitted line.
6. Enter your measured E_th and γ into the simulator's **E_th** and **Resist sharpness γ**
   spinboxes. The dose matrix will then predict your actual CD measurements.

---

### Matching a real wafer matrix

1. Set Mode to **Realistic**.
2. Dial in your actual exposure doses and develop times.
3. Adjust E_th to match the dose-to-clear you measured in a flood-exposure test.
4. Adjust γ (resist sharpness) until the nominal cell matches what you see on the wafer.
5. The cells around nominal then predict your real process window margins.

---

## 6. Saving Output

Click **Save PNG…** to export the current matrix figure at **600 DPI** (print quality).
PDF is also supported via the same dialog.

The Profile Detail popup is resizable and maximizable — maximize it before saving a
screenshot for the best resolution.

For batch generation (all styles, all masks), run:

```sh
python generate_matrix.py
```

Output goes to `figures/`.

---

## 7. Distribution (EXE)

See **[DISTRIBUTION.md](DISTRIBUTION.md)** for the complete guide — which file to
send, what recipients need to do, and what the protection levels mean.

Two build scripts are provided:

| Script                | File produced                         | Protection level |
| --------------------- | ------------------------------------- | ---------------- |
| `build_exe.bat`       | `dist\ProcessWindowSim.exe`           | Bytecode — source not visible, but theoretically decompilable |
| `build_exe_nuitka.bat`| `dist\ProcessWindowSim_secure.exe`    | Native machine code — not decompilable |

**Recommended:** use `build_exe_nuitka.bat` for any distribution outside your immediate team.

To build: double-click `build_exe_nuitka.bat` (no C compiler required; Zig is
auto-downloaded ~50 MB on first run; build takes 5–10 minutes).

> **Note:** The Nuitka EXE requires the **Microsoft Visual C++ Redistributable 2015–2022**
> on the target PC. It is pre-installed on virtually all Windows machines that have
> Office, Visual Studio, or any commercial software. Download if needed:
> `https://aka.ms/vs/17/release/vc_redist.x64.exe`.

---

## 8. Physical Theory

### 8.1 Fresnel Near-Field Diffraction

In contact (proximity) lithography the mask sits a small gap *g* (µm) above the
wafer surface. Light diffracts at chrome edges in the **Fresnel (near-field) regime**.
The intensity point-spread function (PSF) is approximated as a Gaussian:

```
σ_opt = 0.5 × √(λ · g)   [µm]
```

At *g = 0* (ideal contact) σ_opt → 0. The live status bar shows
`R_lim ≈ √(λ·g) / 2` — the smallest half-pitch that can reliably be printed.

### 8.2 Broadband Hg Illumination

The MJB3 uses a mercury arc lamp. Three spectral lines dominate the UV output,
each with a different molar extinction in the DNQ photoactive compound (PAC):

| Line   | λ (nm) | DNQ weight (AZ P4110) |
| ------ | ------ | --------------------- |
| i-line | 365    | ~65 % (highest)       |
| h-line | 405    | ~22 % (fixed)         |
| g-line | 436    | ~13 % (lowest)        |

Each line produces its own aerial image with `σ_k ∝ √(λ_k · g)`. The total
normalised exposure integrates all three contributions:

```
E(x,y) = (D / D₀) × Σ_k  w_k × [mask ⊛ Gauss(σ_k)]
```

The *i/g balance slider* sets the power split; the *DNQ-weighted* option
multiplies each line by its PAC extinction coefficient (closer to real chemistry).

### 8.3 Resist Diffusion Floor (PAC Diffusion)

Even at perfect contact, photo-acid generated by DNQ exposure diffuses ~50–300 nm
laterally during the post-exposure bake (PEB), blurring the latent image. This is
modelled as an additional Gaussian blur applied in quadrature with the optical PSF:

```
σ_eff = √(σ_opt² + σ_diff²)
```

σ_diff by mode: 100 nm (Realistic) · 200 nm (Lab) · 300 nm (Demo). Without this
floor a gap = 0 image would be perfectly binary — all defects would be invisible.

### 8.4 Dose-to-Clear Threshold

E_th is the minimum dose that fully solubilises the DNQ film in open areas.
AZ P4110 at 1 µm film thickness: E_th ≈ 55–80 mJ/cm².

Shorter develop time raises the effective threshold (the developer cannot remove
resist fast enough even if it was well-exposed):

```
E_th*(t) = (E_th / D₀) × (t₀ / t)^0.4
```

### 8.5 Resist Response — Sigmoid (Dill Model)

Remaining resist height R ∈ [0, 1] follows a logistic sigmoid that models the
sharp dissolution rate vs. exposure curve of DNQ–Novolak systems:

```
R(x,y) = 1 − 1 / (1 + exp(−γ × (E(x,y) − E_th*)))
```

**γ (contrast / sharpness):**

- High γ (> 12): nearly binary response — resist either fully intact or gone.
  Closest to real AZ P4110 behaviour.
- Low γ (< 8): gradual transition — CD loss and bridging are exaggerated.
  Used in Pedagogical modes to make defects obvious at small dose deviations.

### 8.6 Dose-Dependent PSF Broadening

Above 1.5 × nominal dose, optical flare and resist secondary exposure broaden
the effective PSF:

```
σ_broad = √(σ_eff² + (0.3 × σ_opt × (D/D₀ − 1.5))²)
```

### 8.7 Corner Dose — Mouse-Bite Physics

At convex corners of chrome features, light diffracts from two perpendicular
edges simultaneously. The additional local dose enhancement is proportional to
the product of orthogonal image gradients:

```
ΔE ∝ γ_c × max(D/D₀ − 1, 0)^1.5 × ‖∂ₓI‖ · ‖∂ᵧI‖ / max(‖∂ₓI‖ · ‖∂ᵧI‖)
```

γ_c (corner sensitivity): 0.65 · 1.0 · 1.5 for Realistic · Lab · Demo mode.
This term produces the characteristic rounded corners and "mouse bites" seen on
square contact holes at 2–3× nominal dose.

### 8.8 Scumming (Under-development)

Incomplete development leaves a thin resist residue in nominally cleared areas:

```
R += 0.18 × (1 − t/t₀) × (1 − R)     [only when t < t₀]
```

Peaks at 18 % of resist thickness at t = 0; vanishes at t = t₀.
Visible as a grey haze in SEM mode.

### 8.9 Dark-Area Erosion (Over-development)

Developer slowly attacks even unexposed resist:

```
R ×= 1 − 0.12 × min(1, (t/t₀ − 1)^0.6)     [only when t > t₀]
```

Maximum 12 % thinning at 2 × nominal develop time.

### 8.10 Model Parameter Table

| Step               | Expression                                    | Notes                                  |
| ------------------ | --------------------------------------------- | -------------------------------------- |
| Optical PSF        | σ_opt = 0.5√(λ·g)                             | Fresnel; 0 at ideal contact            |
| Diffusion floor    | σ_diff = 100–300 nm (mode-dependent)          | PAC diffusion during PEB               |
| Effective PSF      | σ_eff = √(σ_opt² + σ_diff²)                  | Quadrature combination                 |
| Dose broadening    | active above 1.5 × D₀                        | Flare / secondary exposure             |
| Aerial image       | I = mask ⊛ Gauss(σ_eff)                       | Per spectral line; then weighted sum   |
| Corner dose        | ΔE ∝ ‖∂ₓI‖·‖∂ᵧI‖ · (D/D₀−1)^1.5           | Mouse bites; γ_c mode-dependent        |
| Total exposure     | E = (D/D₀) × Σ w_k I_k + ΔE                 | Normalised to nominal dose             |
| Threshold          | E_th* = (E_th/D₀) · (t₀/t)^0.4              | Rises at shorter develop time          |
| Resist response    | R = 1 − sigmoid(γ · (E − E_th*))             | γ = contrast (mode-dependent)          |
| Scumming           | R += 0.18·(1−t/t₀)·(1−R) when t < t₀        | Under-development residue              |
| Dark erosion       | R ×= 1−0.12·min(1,(t/t₀−1)^0.6) when t > t₀ | Over-development attack on dark resist |

All lengths in µm; dose in mJ/cm²; time in s; D₀ = nominal dose; t₀ = nominal develop.

### 8.11 Soft-Bake Modifiers (AZ P4110)

Empirical corrections relative to nominal (95 °C / 60 s).  ΔT = T − 95, Δt = t − 60:

| Parameter | Over-bake (ΔT > 0 or Δt > 0) | Under-bake (ΔT < 0 or Δt < 0) |
| --------- | ----------------------------- | ------------------------------ |
| E_th scale | exp(0.025 ΔT + 0.003 Δt) — up to 2.4× at 130 °C | exp(0.008 ΔT + 0.001 Δt) — slight reduction |
| γ scale | exp(−0.0012 ΔT² − 5×10⁻⁵ Δt²); floor 0.30 | Same expression — symmetric |
| Scum boost | 0 | 0.008 |ΔT| + 0.001 |Δt| added to SCUM_MAX |
| Thickness | 1 − 0.002 ΔT − 0.0005 Δt; clamped [0.85, 1.15] | 1 + 0.004 |ΔT| + 0.001 |Δt| |

### 8.12 PEB Blur (DNQ/Novolak)

Additional PSF σ from ICA lateral diffusion during post-exposure bake:

```
σ_PEB = 0.06 × max(0, (T_PEB − 80) / 35) × min(t_PEB / 60, 3)^0.5   [px]
```

Onset at 80 °C; maximum ~1.2 px at 115 °C / 3 min.  Combined with optical σ in quadrature.

### 8.13 Hard-Bake Reflow and Shrinkage

Post-development severity (onset 110 °C; T in °C, t in minutes):

```
severity = min((T − 110) / 40, 1.0) × min(t / 30, 2.0)^0.5
σ_reflow = 3.5 × severity   [px]     (Gaussian edge rounding)
shrinkage = 0.10 × severity           (uniform subtraction from resist height)
```

### 8.14 HMDS Ammonia Bubble Defects

Bubble count per cell: Poisson(density_per_µm² × cell_area_µm²).  
Radii: lognormal(log(r_mean), r_std) µm.

```
Full void:       resist = 0          inside circle of radius r
Partial blister: resist -= 0.75 × exp(−0.5 × (dist / (0.4 r))²)
```

---

## 9. Graph Legends

### 9.1 Main Matrix

**Render styles:**

| Style          | Resist          | Substrate    | Notes                              |
| -------------- | --------------- | ------------ | ---------------------------------- |
| SEM (grayscale) | Bright grey     | Dark / black | Grain noise ∝ edge gradient        |
| False color    | Amber / gold    | Dark blue    | High contrast                      |
| Schematic      | Red             | White        | Binary; best for CD measurement    |

**Column 0 — mask reference:**

| Mask type          | Column 0 content                                                         |
| ------------------ | ------------------------------------------------------------------------ |
| Built-in masks     | Single panel: ideal mask image with thin divider lines (no text labels)  |
| GDS / OASIS        | Two stacked panels: Full Layer overview (dashed red crop box) + Crop Region |

**Cell decorations:**

| Element                   | Meaning                                                           |
| ------------------------- | ----------------------------------------------------------------- |
| Red horizontal line       | Profile Cut Row — the y-slice used for bottom profile strips      |
| Thick gold border         | Nominal condition (D₀, t₀)                                       |
| Coloured border + badge   | Defect class (Pedagogical modes only — see below)                 |

**Process-window defect colours (Pedagogical modes):**

| Colour     | Label      | Criterion                                          |
| ---------- | ---------- | -------------------------------------------------- |
| Green      | Nominal    | CD within ±15 % of target                         |
| Yellow     | Marginal   | CD 15–30 % off                                    |
| Orange     | CD loss    | Features narrower than −30 %                      |
| Red-orange | Bridging   | Features wider than +30 % (gaps not resolved)     |
| Pink       | Scum       | Residual resist > 8 % in cleared areas            |
| Red        | Collapsed  | CD < 10 % or > 90 % of nominal                   |
| Grey       | No pattern | Entire image is resist                            |

**Profile strip row (bottom row):**

| Element                | Meaning                                                          |
| ---------------------- | ---------------------------------------------------------------- |
| Grey fill (leftmost)   | Mask 1-D profile: 1 = clear, 0 = chrome                         |
| Gold line (col 1)      | Nominal resist profile R(x) at D₀, t₀                          |
| Blue → red lines       | R(x) for each develop time; blue = short, red = long            |
| Dashed gold overlay    | Nominal profile repeated for reference                           |
| Dotted line (R = 0.5)  | Clearing threshold; features open where R < 0.5                 |
| Waterfall ridges       | Demo mode: stacked filled bands, one per develop time            |

### 9.2 Profile Detail Popup

**Cell images (panels 1 & 2):**

| Element                  | Meaning                                          |
| ------------------------ | ------------------------------------------------ |
| Green horizontal line    | Profile Cut Row (horizontal profile extraction)  |
| Blue vertical line       | Centre column (vertical profile extraction)      |
| Red border               | Clicked / selected cell                          |
| Gold border              | Nominal reference cell                           |

**Profile curves (panels 3 & 4):**

| Curve                 | Colour / style    | Meaning                                                        |
| --------------------- | ----------------- | -------------------------------------------------------------- |
| Mask opening          | Grey fill         | 1 = clear aperture; 0 = chrome. Intended feature geometry.    |
| Aerial exposure       | Orange dashed     | Normalised optical dose after diffraction; before development. |
| Clearing threshold    | Red dotted        | E_th* — resist clears above this line. Drops at longer develop. |
| Nominal resist        | Gold dashed       | Target R(x) at recipe conditions.                             |
| Selected resist       | White solid       | R(x) at clicked dose / develop. Compare width to gold line for CD shift. |

---

---

## 9. Analysis Tab

The **Analysis** tab (tab 1 in the right panel) is activated by clicking the "Analysis" tab label.
It contains three sub-panels in a vertical split:

### 9.1 Bossung Curves (top)

Two curves sharing the y-axis (CD in nm):

| Curve | Colour | x-axis |
|---|---|---|
| CD vs. dose | Blue solid | Bottom x-axis: dose (mJ/cm²) |
| CD vs. develop | Orange dashed | Top x-axis: develop time (s) |

- Green band: ±10% tolerance around nominal CD.
- Yellow band: ±20% tolerance.
- Dashed vertical lines mark the nominal dose and nominal develop.
- Click **↺ Refresh** to recompute (also auto-updates when parameters change).

### 9.2 H-D Sensitivity Curve (bottom-left)

Semi-log plot of log₁₀(dose) vs. normalised remaining resist thickness, computed with
a flood (uniform) mask. Shows:

- The sharp S-curve characteristic of high-contrast DNQ resists.
- A yellow dashed vertical at E_th; a red dotted horizontal at 50% thickness.
- γ_resist estimated from the slope at 50% thickness (annotated in the corner).

Use this to calibrate E_th: the dose where the curve crosses 50% thickness.

### 9.3 Cross-Section View (bottom-right)

Three view modes, selectable via the combo box at the top:

| Mode | Description |
|---|---|
| **2D profile (filled)** | Filled area = resist height at cut row; orange dashed = aerial dose; red dotted = threshold |
| **3D surface** | Matplotlib 3D surface showing the full 2D resist height map (downsampled 4× for speed) |
| **SEM cross-section** | Synthetic grayscale SEM image with Sobel edge enhancement and noise |

---

## 10. Contour Tab

The **Contour** tab shows a 2D `contourf` of CD deviation (%) from nominal over the
(dose, develop) space.

- **Green bold contour** = ±10% boundary — the conventional process window.
- **Yellow dashed contour** = ±20% boundary.
- **★** marks the nominal condition.
- **+** marks each matrix sweep grid point.
- Colorbar shows % deviation, blue → green → red.

**Grid resolution** combo selects 10×10, 15×15, or 20×20 evaluation grid.
Click **↺ Recompute** to force refresh.

---

## 11. Tornado Tab

The **Tornado** tab shows how much each process parameter moves CD when perturbed
by ±10/20/30% (selectable) from its current nominal value.

| Bar colour | Meaning |
|---|---|
| Blue | CD at +perturbation |
| Red | CD at −perturbation |

Parameters shown (sorted by |ΔCD| descending):
`Dose D₀`, `Develop t₀`, `E_th`, `γ (sharpness)`, `Gap (PSF)`, `σ_diff`.

Use this to identify which parameter to tighten to reduce CD variability.

---

## 12. Animation

Click **▶ Play** in the Matrix tab toolbar to animate through the dose axis at nominal
develop time.

- The fps spinner (1–30 fps) controls playback speed.
- The animation label shows the current dose and CD.
- Click **⏹ Stop** to return to the static matrix.
- Animation uses pre-computed frames for smooth playback.

---

## 13. Standing Waves

Enable with the **Standing waves R = …** checkbox in the Aligner/Optics group.

- **R** is the substrate reflectance (0.0–1.0). Silicon at i-line: R ≈ 0.30–0.35.
- The sinusoidal modulation has period λ/(2n_resist) ≈ 110 nm at i-line.
- It is strongest in the penumbra (aerial dose ≈ 0.5) and zero in fully exposed or
  fully blocked regions.
- Visible as a fine striped texture in the resist profiles at the cut row.

Physically, standing waves arise from the interference of the forward-propagating
UV wave with the wave reflected off the substrate surface.

---

## 14. Exporting Data

### 14.1 CSV Export

Click **Export CD Table CSV…** to save a spreadsheet with columns
`Dose (mJ/cm²), Develop (s), CD (nm)` for every cell in the current matrix.

### 14.2 Save PNG/PDF

Click **Save PNG…** for a 600 DPI bitmap of the full matrix figure.
The same dialog accepts `.pdf` for vector output.

### 14.3 Lab Report PDF

Click **Generate Lab Report PDF…** for a 4-page scientific report:

| Page | Content |
|---|---|
| 1 | Full exposure matrix (all cells at current settings) |
| 2 | Bossung curves + H-D sensitivity curve |
| 3 | Process window contour map (12×12 grid) |
| 4 | Parameters summary table (12 rows including E_th, γ, gap, σ_diff, standing wave R, report date, version) |

---

## 15. Experiment Tab

The **Experiment** tab guides you through a three-phase workflow for designing and
interpreting real wafer experiments.

### Phase 1 — Design Experiment

1. Select an **Experiment Goal** from the dropdown:
   - `Calibrate E_th (dose-to-clear)` — dose matrix at fixed develop
   - `Map full process window (2D grid)` — full grid, max coverage
   - `CD vs. dose  (fixed nominal develop)` — Bossung dose axis
   - `CD vs. develop  (fixed nominal dose)` — Bossung develop axis
   - `Nominal + flanks  (6 targeted conditions)` — nominal ±dose, ±develop, ±both
   - `Standing wave / substrate comparison` — same conditions with/without standing waves

2. Set **Min pts for fit** (default 4) — the minimum number of measurements before
   the model auto-revises.

3. Click **Generate Protocol** to populate the table with suggested (dose, develop)
   conditions and their predicted CDs.

4. Click **Export Protocol CSV** to download the protocol as a spreadsheet you can
   print out for the lab.

### Phase 2 — Enter Measurements

After running the wafer experiments:

1. Measure each condition's CD (e.g. from SEM or optical microscope).
2. Type the measured CD (nm) in the green **Measured CD (nm)** column.
3. Press Enter to move to the next row.

The counter below the table tracks `N / total measured`. When N reaches the
minimum, the model **auto-fits** and the comparison plot updates automatically.

### Phase 3 — Model Comparison & Revision

Select a **Fit method** and click **Fit Model** (or let auto-fit trigger it):

| Method | Parameters fitted | Min points |
|---|---|---|
| `LS: E_th + γ (2-param)` | E_th, gamma | 4 |
| `LS: E_th + γ + diffusion (3-param)` | E_th, gamma, σ_diff | 6 |
| `Gaussian Process (predictive)` | GP kernel hyperparameters | 3 (active learning) |

The **comparison plot** shows residuals (measured − predicted CD) as coloured dots
(green = within 100 nm, red = outside). The fitted model overlay appears in green dashed.

The **Diagnosis text** reports:
- Fit convergence and fitted parameter values.
- RMS residual and worst-case outlier.
- Next recommended experiment (GP: highest uncertainty point; LS: undersampled region).

Click **Apply Fitted Params →** to push the fitted E_th and γ back to the main
E_th and Contrast γ spinboxes so the matrix re-renders with improved model parameters.

> **Note:** The Gaussian Process method requires `scikit-learn>=1.3`.
> Install with `pip install scikit-learn`. If not installed, the method is listed but
> returns an error message in the Diagnosis text.

---

## 16. Quiz Tab

The **Quiz** tab provides an interactive quiz overlay for the exposure matrix.

### Mode A — Self-Assessment

1. Select **Self-assessment** radio button.
2. Click any cell in the matrix — a "?" overlay appears; a field at the top prompts for
   your CD guess in nm.
3. Type your guess and press **Submit** or Enter.
4. Feedback appears colour-coded:
   - Green: within ±5% of actual CD
   - Yellow: within ±15%
   - Red: outside ±15%
5. Score tracked as `N correct / total within 15%`.

### Mode B — Professor Export PDF

1. Select **Professor export (PDF)**.
2. Click **Export Quiz PDF**.
3. Enter an optional course/section label.
4. Choose a save path.

The exported PDF has two pages:
- **Page 1** — Quiz sheet: matrix images with "?" overlays, name/date/score line.
- **Page 2** — Answer key: same grid with actual CDs annotated in gold.

### Mode C — Live Class Reveal

1. Select **Live class reveal**.
2. Project the window on a classroom screen.
3. Click cells one by one to reveal their CDs as the class discusses each condition.
4. Click **Reveal All** to show the entire grid at once.

**Reset Quiz** clears all guesses and re-hides all cells in any mode.

---

## 17. File Reference

### Desktop application

| File                     | Purpose                                                        |
| ------------------------ | -------------------------------------------------------------- |
| `app_gui.py`             | PyQt6 GUI — run this for interactive use                       |
| `resist_sim.py`          | Core simulation and rendering functions (includes `apply_standing_wave`) |
| `analysis_panels.py`     | `AnalysisPanel`, `ContourPanel`, `TornadoPanel` — Analysis, Contour, Tornado tabs |
| `experiment_engine.py`   | `ExperimentEngine` — DOE protocol generation, LS/GP fitting, diagnosis |
| `experiment_tab.py`      | `ExperimentTab` QWidget — 3-phase Experiment tab UI            |
| `pdf_report.py`          | `generate_report()` — 4-page matplotlib PdfPages lab report    |
| `quiz_mode.py`           | `QuizPanel`, `export_quiz_pdf()` — Quiz tab + PDF export       |
| `generate_matrix.py`     | Batch CLI — generates all styles to `figures/`                 |
| `mask_usaf.py`           | USAF 1951 mask pattern generator                               |
| `mask_squares.py`        | Squares grid mask generator                                    |
| `mask_gds.py`            | GDS / OASIS loader, rasteriser, and OAS export                 |
| `generate_test_gds.py`   | Creates `test_files/test_mask.gds` test fixture                |
| `ProcessWindowSim.spec`  | PyInstaller spec — standard EXE build                          |
| `build_exe.bat`          | Standard build: PyInstaller → `dist\ProcessWindowSim.exe`      |
| `build_exe_nuitka.bat`   | Secure build: Nuitka → native binary (no C compiler required)  |
| `requirements.txt`       | Python dependencies (numpy, matplotlib, scipy, PyQt6, gdstk, scikit-learn) |

### Web application

| File / folder              | Purpose                                                      |
| -------------------------- | ------------------------------------------------------------ |
| `api/main.py`              | FastAPI app — CORS, router mounts, sys.path fix              |
| `api/routes/simulate.py`   | `POST /simulate` — SSE stream of cell images + chart data    |
| `api/routes/experiment.py` | `POST /experiment/suggest` and `/fit`                        |
| `api/routes/quiz.py`       | Quiz CRUD — create / student view / submit / professor results |
| `api/routes/report.py`     | `POST /report` — PDF download                                |
| `api/routes/masks.py`      | GDS file upload + built-in mask previews                     |
| `api/Dockerfile`           | Container for Railway deployment                             |
| `api/requirements.txt`     | API-only Python deps (no PyQt6)                              |
| `web/components/SimulatorShell.tsx` | 6-tab shell, SSE consumer, debounce               |
| `web/components/MatrixGrid.tsx`     | Progressive cell grid with click-to-inspect modal |
| `web/components/ParamsSidebar.tsx`  | All parameter sliders + mask/GDS selector         |
| `web/components/PlotlyChart.tsx`    | react-plotly.js wrapper, dark theme               |
| `web/components/ExperimentPanel.tsx`| Protocol table + fit + Supabase save              |
| `web/components/QuizPanel.tsx`      | Quiz creation + link sharing                      |
| `web/app/quiz/[id]/page.tsx`        | Student quiz page                                 |
| `web/app/quiz/[id]/admin/page.tsx`  | Professor results dashboard                       |
| `web/lib/api.ts`           | Typed client for all API routes                              |
| `web/lib/supabase.ts`      | Supabase client + session ID + save/load helpers             |
| `web/lib/types.ts`         | Shared TypeScript types (SimParams, SimCell, etc.)           |
| `supabase/schema.sql`      | Database schema — run once in Supabase SQL editor            |

### Documentation

| File                | Purpose                          |
| ------------------- | -------------------------------- |
| `CHANGELOG.md`      | Version history                  |
| `USER_MANUAL.md`    | This file                        |
| `DISTRIBUTION.md`   | EXE build + web deploy guide     |
| `PROMPT_ENGINEERING.md` | AI prompting reference       |

---

## 18. Web App

The web app provides the same simulation capabilities as the desktop app in any
browser on any OS (Windows, Mac, Linux, iPad). It does not replace the desktop
app — both run independently.

### Running locally

**Prerequisites:** `.venv` with dependencies installed (same venv as the desktop app).

```bat
rem Terminal 1 — FastAPI backend
.venv\Scripts\pip install fastapi uvicorn[standard] python-multipart supabase
uvicorn api.main:app --reload
rem → http://localhost:8000  (Swagger UI at /docs)

rem Terminal 2 — Next.js frontend
cd web
npm install
copy .env.local.example .env.local
rem Edit .env.local: NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
rem → http://localhost:3000
```

The simulation runs as soon as the page loads (400 ms debounce on any parameter
change). No "Generate" button needed.

### Tabs

| Tab | What it shows |
|---|---|
| Matrix | Exposure matrix — cells stream in one-by-one as they complete |
| Bossung | CD deviation vs. dose for each develop time (Plotly, interactive) |
| Contour | Process window as a filled contour map |
| Tornado | Parameter sensitivity — which knob moves CD the most |
| Experiment | DOE protocol table, measured CD entry, model fitting, save to Supabase |
| Quiz | Generate quiz from current sim results; copy student/professor links |

### Matrix streaming

The simulation streams results cell-by-cell via Server-Sent Events (SSE) on a
POST request. The matrix fills in progressively — faster cells appear first. A
spinning indicator shows in empty cells while the simulation runs. Click any cell
(including the nominal column) to open a full-size inspect modal.

### Quiz workflow

1. Run a simulation to populate the matrix.
2. Open the **Quiz** tab → enter a title → click **Generate quiz**.
3. Two links appear:
   - **Student link** — share with students; they answer questions and see their score immediately.
   - **Admin link** (keep private) — shows all student submissions, names, scores, and class average.
4. Quiz questions are auto-generated from the simulation results (defect identification, worst-CD condition, CD% at nominal, process window direction).

### Saving experiments

In the **Experiment** tab, enter a name and click **Save** after fitting a model.
The experiment (protocol, measurements, fit result, and sim params) is stored in
Supabase and tied to a browser session ID (UUID in `localStorage`). No login required.

### Deploying to the web

See **[DISTRIBUTION.md](DISTRIBUTION.md)** → Web app section for step-by-step
Railway + Vercel + Supabase deployment instructions.

---

## 19. H-D Contrast Curve — Lab Measurement Tools

Three standalone Python scripts help you measure the H-D (Hurter-Driffield) contrast
curve for AZ P4110 resist with the KLA D500 contact profilometer.  Running the fit gives
**E_th** and **gamma** values you can enter directly into the simulator's E_th and
Resist sharpness spinboxes to calibrate the model to your actual resist batch and process.

---

### 19.1  fit_hd_simple.py — Quick student entry (recommended starting point)

The simplest tool.  You enter your measurements at the top of the file and run it.

**Measurement procedure:**

1. Expose a blank resist chip at 3–5 doses that span the clearing region
   (e.g. 30, 40, 50, 65, 80 mJ/cm²). Develop at your fixed recipe time.
2. Place each chip under the profilometer.  Scan across the edge of a feature —
   the stylus should start on top of the intact resist and step DOWN into the
   cleared area.
3. Record the **step height** displayed by the instrument (the vertical drop in µm).
   This is the amount of resist that was removed — not the remaining thickness.
4. Edit `DOSES_mJ_cm2`, `STEP_HEIGHTS_um`, and `T0_um` at the top of the script.
5. Run:

   ```sh
   python fit_hd_simple.py
   ```

**What it does:**

- Converts step heights to remaining thicknesses: `T_remaining = T0 - step_height`.
- Classifies each dose as plateau (> 90 % of T0), cleared (< 10 % of T0), or
  transition (in between).
- Fits a line through the transition points in log₁₀(dose) space.
- Extrapolates to T = 0 to find E_th; computes gamma = |slope| / T0.
- Falls back to a bracketing fit (best plateau + best transition + best cleared) if
  fewer than 2 transition points are available.
- Prints E_th and gamma, and saves `hd_fit_simple.png`.

---

### 19.2  fit_hd_curve.py — Publication-quality dark-theme plot

Same fitting logic as `fit_hd_simple.py` but produces a dark-background
publication-style plot (`hd_fit_student.png`) and optionally overlays the
simulator's model curve for comparison.

Edit the three configuration variables at the top (`DOSE_mJ_cm2`, `THICKNESS_um`,
`T0_UM`) and run:

```sh
python fit_hd_curve.py
```

---

### 19.3  parse_hd_kla.py — Batch extraction from KLA D500 XML files

For automated extraction from large profilometer datasets organised in dose-labeled
folders.  No manual entry of step heights is required — the script reads the raw XML
trace files directly and auto-detects step heights.

**Folder layout required:**

```
ROOT/
  30 mJ_cm2/
    *.xml          KLA D500 raw traces
    *.csv          KLA step-height reports (one per feature, marks group end)
    *.jpg          Camera reference images (alphabetical = feature name order)
  40mJ_cm2/
    ...
  65mJ_cm2/
    ...
```

Folders whose name contains any tag listed in `EXCLUDE_FOLDER_TAGS` (default: `['bad']`)
are silently skipped (e.g. `13mJ_cm2_bad`).

**Run:**

```sh
python parse_hd_kla.py
```

All XML files are processed in parallel using `ProcessPoolExecutor` (one worker per
logical CPU core).  QC trace PNGs are written from within the worker processes.

**Full processing pipeline:**

| Step | What it does |
|---|---|
| XML parsing | Regex extraction of X (mm) and Z (Angstrom) — ~10x faster than ElementTree |
| Tilt correction | Weighted-derivative leveling: estimates sample tilt from flat plateau regions only, ignoring step edges (which would bias the slope estimate) |
| Smoothing | Median filter (101 pts ≈ 2.5 µm) to suppress stylus noise without blurring step edges |
| Step detection | **GMM**: fits 1-component and 2-component Gaussian Mixture Models to the de-tilted Z distribution; BIC model selection decides bimodal vs. unimodal (see below) |
| Feature grouping | CSV timestamps mark end of each feature session; JPG filenames (sorted alphabetically) name each group; extra groups get auto-names |
| Feature aliasing | `FEATURE_ALIASES` maps raw names to canonical names before grouping (e.g. `border1 → border`, `big_cap → cap`) |
| Dose parsing | Always from the folder name (never the filename prefix) |
| T0 calibration | Auto-calibrates from features with "uncleared" in the name if available; else falls back to `T0_UM` from config |
| Outlier rejection | IQR-based rejection of bad scans within each feature group |
| H-D fit | Linear regression in log₁₀(dose) space through transition-zone points |

**GMM step detection details:**

Two Gaussian Mixture Models are fitted to the distribution of smoothed Z values for
each scan — one with a single component and one with two components.  BIC (Bayesian
Information Criterion) model selection chooses between them:

- **BIC(1-comp) − BIC(2-comp) > GMM_BIC_DELTA (default 50)** → bimodal distribution →
  step exists; `step = µ_top − µ_floor`.
- Otherwise → unimodal distribution → scan is entirely in one zone; `step = 0`.

The GMM approach is fill-factor independent — it works correctly whether the cleared
area covers 3 % or 97 % of the scan, without any percentile thresholds.  Each
component's standard deviation (σ) estimates surface roughness + instrument noise for
that zone; both are visible in the QC plots.

**Three fit quality checks** (applied in sequence):

1. **Minimum points**: if fewer than 2 transition points exist, falls back to a
   bracketing fit using the highest-dose plateau, the single best transition point,
   and the lowest-dose cleared point.  Only one transition point is used to avoid
   noisy near-zero scatter from contaminating the bracketing line.
2. **Positive slope guard**: a positive slope means all doses are above E_th and
   there is no transition visible.  The fit is discarded with a message suggesting
   lower-dose measurements.
3. **R² quality check** (≥ 3 points): if R² < 0.70, the "transition" points are
   noise scatter around T_remaining ≈ 0, not a real transition.  The script retries
   with the bracketing strategy automatically.

**Dark-field mask geometry note:**  The stylus steps DOWN from the resist plateau
into the cleared trench, so:

```
T_remaining = T0 − step_height       (NOT T0 + step_height)
```

**Outputs** (written to `ROOT/../hd_analysis/`):

| File / folder | Content |
|---|---|
| `hd_results.csv` | One row per (dose, feature): step height, T_remaining, fill factor, GMM BIC delta, scan count |
| `qc_traces/` | Per-scan two-panel PNG: left = Z trace with floor/top mean lines and ±1σ bands; right = rotated Z-distribution histogram with fitted GMM component curves (floor in red, top in green) |
| `hd_plots/` | Per-feature H-D curve plot with fit line, E_th, and gamma annotations |

**Configuration** (edit in the script's config block):

| Parameter | Default | Meaning |
|---|---|---|
| `T0_UM` | 1.24 | Initial resist thickness in µm — used if auto-calibration from uncleared features fails |
| `GMM_N_INIT` | 10 | Number of random restarts for the 2-component GMM fit |
| `GMM_MAX_ITER` | 300 | Maximum EM iterations per GMM fit |
| `GMM_BIC_DELTA` | 50 | BIC threshold for bimodal/unimodal decision — lower = more sensitive to small steps |
| `FEATURE_ALIASES` | `{'big_cap':'cap', 'border1':'border', 'border2':'border'}` | Maps raw feature names to canonical names before grouping |
| `EXCLUDE_FOLDER_TAGS` | `['bad']` | Dose folders whose name contains any of these strings are skipped |
| `SMOOTH_WIN` | 101 | Median filter window (must be odd; 101 pts ≈ 2.5 µm) |
| `STEP_MIN_UM` | 0.05 | Minimum credible step — smaller values are flagged and excluded |
| `OUTLIER_IQR_FACTOR` | 2.0 | Reject scans beyond this many IQRs from the group median |

---

### 19.4  Entering results into the simulator

After running any of the three scripts, enter the printed values into:

- **E_th spinbox** — dose-to-clear (mJ/cm²)
- **Resist sharpness γ spinbox** — H-D contrast (dimensionless)

The dose matrix will then predict your actual CD measurements using your measured
resist parameters instead of the default model values.

| `PROMPT_ENGINEERING.md`  | Notes on using AI assistance with this project                 |
