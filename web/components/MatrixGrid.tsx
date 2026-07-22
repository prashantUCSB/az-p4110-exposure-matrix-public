'use client'

import { useState } from 'react'
import clsx from 'clsx'
import type { SimCell, NominalCell, SimParams } from '@/lib/types'
import { SEVERITY_COLOR } from '@/lib/types'

interface Props {
  params:    SimParams
  cells:     SimCell[]
  nominal:   NominalCell | null
  isRunning: boolean
}

interface DetailModal {
  cell: SimCell | NominalCell
  isNominal: boolean
}

export default function MatrixGrid({ params, cells, nominal, isRunning }: Props) {
  const [detail, setDetail] = useState<DetailModal | null>(null)

  const nR = params.n_develops
  const nC = params.n_doses

  // Index by (ri, ci)
  const grid = new Map<string, SimCell>()
  cells.forEach(c => grid.set(`${c.ri}-${c.ci}`, c))

  // Axis labels
  const doses   = Array.from({ length: nC }, (_, i) =>
    params.nominal_dose * (params.dose_min_frac +
      i * (params.dose_max_frac - params.dose_min_frac) / Math.max(nC - 1, 1)))
  const develops = Array.from({ length: nR }, (_, i) =>
    params.nominal_develop * (params.develop_min_frac +
      i * (params.develop_max_frac - params.develop_min_frac) / Math.max(nR - 1, 1)))

  function CellBox({ cell, onClick }: { cell: SimCell | null; onClick?: () => void }) {
    return (
      <div
        onClick={onClick}
        className={clsx(
          'relative aspect-square rounded border overflow-hidden',
          'border-border bg-panel cursor-pointer hover:border-accent transition-colors',
          cell ? 'opacity-100' : 'opacity-40',
        )}
      >
        {cell ? (
          <>
            <img
              src={`data:image/png;base64,${cell.image_b64}`}
              alt={cell.label}
              className="w-full h-full object-cover"
            />
            <span
              className={clsx(
                'absolute bottom-0 left-0 right-0 text-center text-[9px] font-medium',
                'bg-black/60 py-px truncate',
                SEVERITY_COLOR[cell.label] ?? 'text-gray-300',
              )}
            >
              {cell.label}
            </span>
          </>
        ) : (
          isRunning && (
            <div className="absolute inset-0 flex items-center justify-center">
              <div className="w-3 h-3 rounded-full bg-accent/30 animate-pulse" />
            </div>
          )
        )}
      </div>
    )
  }

  return (
    <div className="flex gap-4 h-full overflow-auto p-2">
      {/* Nominal column */}
      <div className="flex flex-col gap-1 shrink-0">
        <div className="text-[10px] text-gray-500 text-center">Nominal</div>
        <div
          className="w-20 aspect-square rounded border border-green-600 overflow-hidden bg-panel cursor-pointer hover:border-green-400 transition-colors"
          onClick={() => nominal && setDetail({ cell: nominal, isNominal: true })}
        >
          {nominal ? (
            <img
              src={`data:image/png;base64,${nominal.image_b64}`}
              alt="nominal"
              className="w-full h-full object-cover"
            />
          ) : (
            isRunning && <div className="w-full h-full flex items-center justify-center">
              <div className="w-3 h-3 rounded-full bg-green-500/30 animate-pulse" />
            </div>
          )}
        </div>
        <div className="text-[9px] text-green-400 text-center">
          {nominal ? `${nominal.cd_pct.toFixed(0)}%` : '—'}
        </div>
      </div>

      {/* Matrix */}
      <div className="flex flex-col gap-1 min-w-0">
        {/* Column headers (dose) */}
        <div className={`grid gap-1`} style={{ gridTemplateColumns: `repeat(${nC}, minmax(60px, 1fr))` }}>
          {doses.map((d, ci) => (
            <div key={ci} className="text-[9px] text-gray-500 text-center truncate">{d.toFixed(0)} mJ</div>
          ))}
        </div>

        {/* Rows (develop) */}
        {Array.from({ length: nR }, (_, ri) => (
          <div key={ri} className="flex gap-1 items-center">
            <div className="text-[9px] text-gray-500 w-8 shrink-0 text-right">
              {develops[ri].toFixed(0)}s
            </div>
            <div className={`grid gap-1`} style={{ gridTemplateColumns: `repeat(${nC}, minmax(60px, 1fr))` }}>
              {Array.from({ length: nC }, (_, ci) => {
                const cell = grid.get(`${ri}-${ci}`) ?? null
                return (
                  <CellBox
                    key={ci}
                    cell={cell}
                    onClick={() => cell && setDetail({ cell, isNominal: false })}
                  />
                )
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Detail modal */}
      {detail && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70"
          onClick={() => setDetail(null)}
        >
          <div
            className="bg-panel border border-border rounded-xl p-4 max-w-xs w-full"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex justify-between items-start mb-3">
              <div>
                <div className={clsx('font-semibold', SEVERITY_COLOR[detail.cell.label] ?? 'text-gray-100')}>
                  {detail.isNominal ? 'Nominal condition' : `${(detail.cell as SimCell).label}`}
                </div>
                {!detail.isNominal && (
                  <div className="text-xs text-gray-400 mt-0.5">
                    Dose {(detail.cell as SimCell).dose} mJ/cm² · Develop {(detail.cell as SimCell).develop} s
                  </div>
                )}
              </div>
              <button onClick={() => setDetail(null)} className="text-gray-500 hover:text-gray-200 text-lg leading-none">✕</button>
            </div>
            <img
              src={`data:image/png;base64,${detail.cell.image_b64}`}
              alt="cell detail"
              className="w-full aspect-square rounded object-cover border border-border"
            />
            <div className="mt-2 text-sm text-gray-300">
              CD deviation: <span className={clsx('font-mono', detail.cell.cd_pct < -5 ? 'text-orange-400' : detail.cell.cd_pct > 5 ? 'text-red-400' : 'text-green-400')}>
                {detail.cell.cd_pct > 0 ? '+' : ''}{detail.cell.cd_pct.toFixed(1)}%
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
