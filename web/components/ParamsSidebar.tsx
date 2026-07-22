'use client'

import { useRef } from 'react'
import clsx from 'clsx'
import type { SimParams } from '@/lib/types'
import { uploadGds } from '@/lib/api'
import toast from 'react-hot-toast'

interface Props {
  params:    SimParams
  onChange:  (p: Partial<SimParams>) => void
  isRunning: boolean
  onGdsUpload?: (b64: string) => void
}

function Label({ children }: { children: React.ReactNode }) {
  return <label className="block text-xs text-gray-400 mb-0.5">{children}</label>
}

function Slider({
  label, value, min, max, step, unit, onChange,
}: {
  label: string; value: number; min: number; max: number; step: number; unit?: string;
  onChange: (v: number) => void;
}) {
  return (
    <div className="mb-3">
      <Label>{label}</Label>
      <div className="flex items-center gap-2">
        <input
          type="range" min={min} max={max} step={step} value={value}
          onChange={e => onChange(Number(e.target.value))}
          className="flex-1 h-1.5 rounded appearance-none bg-border accent-accent cursor-pointer"
        />
        <span className="text-xs text-gray-300 w-16 text-right font-mono">
          {value.toFixed(step < 1 ? 2 : 0)}{unit}
        </span>
      </div>
    </div>
  )
}

function NumInput({
  label, value, min, max, step, unit, onChange,
}: {
  label: string; value: number; min?: number; max?: number; step?: number; unit?: string;
  onChange: (v: number) => void;
}) {
  return (
    <div className="mb-3">
      <Label>{label}</Label>
      <div className="flex items-center gap-1">
        <input
          type="number" value={value} min={min} max={max} step={step ?? 1}
          onChange={e => onChange(Number(e.target.value))}
          className="w-full bg-surface border border-border rounded px-2 py-1 text-sm text-gray-100 font-mono focus:border-accent outline-none"
        />
        {unit && <span className="text-xs text-gray-500 shrink-0">{unit}</span>}
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mb-4">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-gray-500 mb-2 border-b border-border pb-1">
        {title}
      </div>
      {children}
    </div>
  )
}

export default function ParamsSidebar({ params, onChange, isRunning, onGdsUpload }: Props) {
  const fileRef = useRef<HTMLInputElement>(null)

  async function handleGdsFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    const tid = toast.loading('Uploading GDS…')
    try {
      const { image_b64 } = await uploadGds(file)
      onGdsUpload?.(image_b64)
      onChange({ mask_type: 'custom' })
      toast.success('GDS loaded', { id: tid })
    } catch (err) {
      toast.error(String(err), { id: tid })
    }
    e.target.value = ''
  }

  return (
    <aside className="w-60 shrink-0 bg-panel border-r border-border h-full overflow-y-auto p-3 text-sm">
      <div className="font-semibold text-gray-100 mb-4 text-base">Parameters</div>

      <Section title="Mask">
        <div className="flex flex-col gap-1 mb-3">
          {(['usaf', 'squares'] as const).map(m => (
            <button
              key={m}
              onClick={() => onChange({ mask_type: m })}
              className={clsx(
                'px-3 py-1.5 rounded text-xs font-medium text-left',
                params.mask_type === m
                  ? 'bg-accent text-white'
                  : 'bg-surface text-gray-400 hover:text-gray-200 border border-border',
              )}
            >
              {m === 'usaf' ? 'USAF 1951' : 'Squares grid'}
            </button>
          ))}
          <button
            onClick={() => fileRef.current?.click()}
            className={clsx(
              'px-3 py-1.5 rounded text-xs font-medium text-left border',
              params.mask_type === 'custom'
                ? 'bg-accent text-white border-accent'
                : 'bg-surface text-gray-400 hover:text-gray-200 border-border',
            )}
          >
            {params.mask_type === 'custom' ? '✓ Custom GDS' : 'Upload GDS…'}
          </button>
          <input ref={fileRef} type="file" accept=".gds,.gds2,.oas,.oasis" className="hidden" onChange={handleGdsFile} />
        </div>
      </Section>

      <Section title="Optics">
        <Slider label="Wavelength" value={params.wavelength_um * 1000} min={248} max={436} step={1}
          unit=" nm" onChange={v => onChange({ wavelength_um: v / 1000 })} />
        <Slider label="Gap" value={params.gap_um} min={0} max={20} step={0.5}
          unit=" µm" onChange={v => onChange({ gap_um: v })} />
      </Section>

      <Section title="Resist / Developer">
        <NumInput label="E_th (dose-to-clear)" value={params.e_th} min={10} max={200} step={1}
          unit="mJ/cm²" onChange={v => onChange({ e_th: v })} />
        <NumInput label="Nominal dose" value={params.nominal_dose} min={10} max={500} step={5}
          unit="mJ/cm²" onChange={v => onChange({ nominal_dose: v })} />
        <NumInput label="Nominal develop" value={params.nominal_develop} min={10} max={300} step={5}
          unit="s" onChange={v => onChange({ nominal_develop: v })} />
        <Slider label="Sharpness (γ)" value={params.resist_sharpness} min={1} max={25} step={0.5}
          onChange={v => onChange({ resist_sharpness: v })} />
        <Slider label="Corner sensitivity" value={params.corner_sensitivity} min={0} max={3} step={0.05}
          onChange={v => onChange({ corner_sensitivity: v })} />
        <Slider label="Diffusion (px)" value={params.diffusion_sigma_px} min={0} max={10} step={0.5}
          onChange={v => onChange({ diffusion_sigma_px: v })} />
      </Section>

      <Section title="Standing Waves">
        <Slider label="Substrate reflectance R" value={params.standing_wave_R} min={0} max={1} step={0.01}
          onChange={v => onChange({ standing_wave_R: v })} />
        {params.standing_wave_R > 0 && (
          <p className="text-[10px] text-yellow-400">Standing waves active</p>
        )}
      </Section>

      <Section title="Matrix sweep">
        <NumInput label="Dose points" value={params.n_doses} min={2} max={9} step={1}
          onChange={v => onChange({ n_doses: v })} />
        <div className="flex gap-2 mb-3">
          <div className="flex-1">
            <Label>Dose min ×nom</Label>
            <input type="number" value={params.dose_min_frac} min={0.1} max={1} step={0.05}
              onChange={e => onChange({ dose_min_frac: Number(e.target.value) })}
              className="w-full bg-surface border border-border rounded px-2 py-1 text-sm font-mono text-gray-100 focus:border-accent outline-none" />
          </div>
          <div className="flex-1">
            <Label>Dose max ×nom</Label>
            <input type="number" value={params.dose_max_frac} min={1} max={5} step={0.1}
              onChange={e => onChange({ dose_max_frac: Number(e.target.value) })}
              className="w-full bg-surface border border-border rounded px-2 py-1 text-sm font-mono text-gray-100 focus:border-accent outline-none" />
          </div>
        </div>
        <NumInput label="Develop points" value={params.n_develops} min={2} max={9} step={1}
          onChange={v => onChange({ n_develops: v })} />
        <div className="flex gap-2">
          <div className="flex-1">
            <Label>Dev min ×nom</Label>
            <input type="number" value={params.develop_min_frac} min={0.1} max={1} step={0.05}
              onChange={e => onChange({ develop_min_frac: Number(e.target.value) })}
              className="w-full bg-surface border border-border rounded px-2 py-1 text-sm font-mono text-gray-100 focus:border-accent outline-none" />
          </div>
          <div className="flex-1">
            <Label>Dev max ×nom</Label>
            <input type="number" value={params.develop_max_frac} min={1} max={5} step={0.1}
              onChange={e => onChange({ develop_max_frac: Number(e.target.value) })}
              className="w-full bg-surface border border-border rounded px-2 py-1 text-sm font-mono text-gray-100 focus:border-accent outline-none" />
          </div>
        </div>
      </Section>

      {isRunning && (
        <div className="mt-2 text-xs text-accent flex items-center gap-1.5">
          <div className="w-2 h-2 rounded-full bg-accent animate-ping" />
          Simulating…
        </div>
      )}
    </aside>
  )
}
