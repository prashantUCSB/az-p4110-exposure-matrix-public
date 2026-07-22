export interface SimParams {
  mask_type:           'usaf' | 'squares' | 'custom'
  wavelength_um:       number
  gap_um:              number
  e_th:                number
  nominal_dose:        number
  nominal_develop:     number
  resist_sharpness:    number
  corner_sensitivity:  number
  diffusion_sigma_px:  number
  standing_wave_R:     number
  spectral_lines:      [number, number, number][] | null
  broadband_sensor:    boolean
  n_doses:             number
  dose_min_frac:       number
  dose_max_frac:       number
  n_develops:          number
  develop_min_frac:    number
  develop_max_frac:    number
  cut_row:             number
}

export const DEFAULT_PARAMS: SimParams = {
  mask_type:           'usaf',
  wavelength_um:       0.365,
  gap_um:              2.0,
  e_th:                65.0,
  nominal_dose:        90.0,
  nominal_develop:     60.0,
  resist_sharpness:    12.0,
  corner_sensitivity:  0.65,
  diffusion_sigma_px:  2.0,
  standing_wave_R:     0.0,
  spectral_lines:      null,
  broadband_sensor:    true,
  n_doses:             5,
  dose_min_frac:       0.5,
  dose_max_frac:       2.0,
  n_develops:          5,
  develop_min_frac:    0.5,
  develop_max_frac:    2.0,
  cut_row:             100,
}

export interface SimCell {
  type:       'cell'
  ri:         number
  ci:         number
  dose:       number
  develop:    number
  image_b64:  string
  label:      string
  severity:   number
  cd_pct:     number
}

export interface NominalCell {
  type:       'nominal'
  image_b64:  string
  label:      string
  cd_pct:     number
}

export interface PlotlyFigure {
  data:   object[]
  layout: object
}

export interface AnalysisPayload {
  bossung: PlotlyFigure
  contour: PlotlyFigure
  tornado: PlotlyFigure
}

export interface ExperimentRecord {
  dose:             number
  develop:          number
  purpose:          string
  predicted_cd_nm:  number | null
  measured_cd_nm:   number | null
}

export interface QuizQuestion {
  id:      string
  type:    string
  text:    string
  choices: string[]
  // answer is omitted in student view
  answer?: string
}

export type DefectLabel =
  | 'nominal' | 'marginal' | 'CD loss'
  | 'bridging' | 'scum' | 'collapsed' | 'no pattern'

export const SEVERITY_COLOR: Record<string, string> = {
  nominal:    'text-green-400',
  marginal:   'text-yellow-400',
  'CD loss':  'text-orange-400',
  bridging:   'text-red-400',
  scum:       'text-purple-400',
  collapsed:  'text-red-600',
  'no pattern': 'text-gray-500',
}
