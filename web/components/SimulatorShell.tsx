'use client'

import { useState, useEffect, useRef, useCallback } from 'react'
import clsx from 'clsx'
import toast from 'react-hot-toast'

import type { SimParams, SimCell, NominalCell, AnalysisPayload, PlotlyFigure } from '@/lib/types'
import { DEFAULT_PARAMS } from '@/lib/types'
import { streamSimulate, downloadReport } from '@/lib/api'

import ParamsSidebar   from './ParamsSidebar'
import MatrixGrid      from './MatrixGrid'
import PlotlyChart     from './PlotlyChart'
import ExperimentPanel from './ExperimentPanel'
import QuizPanel       from './QuizPanel'

const TABS = ['Matrix', 'Bossung', 'Contour', 'Tornado', 'Experiment', 'Quiz'] as const
type Tab   = typeof TABS[number]

export default function SimulatorShell() {
  const [params,      setParams]      = useState<SimParams>(DEFAULT_PARAMS)
  const [activeTab,   setActiveTab]   = useState<Tab>('Matrix')
  const [cells,       setCells]       = useState<SimCell[]>([])
  const [nominal,     setNominal]     = useState<NominalCell | null>(null)
  const [analysis,    setAnalysis]    = useState<AnalysisPayload | null>(null)
  const [isRunning,   setIsRunning]   = useState(false)
  const [customMask,  setCustomMask]  = useState<string | null>(null)

  const abortRef  = useRef<AbortController | null>(null)
  const debounce  = useRef<ReturnType<typeof setTimeout> | null>(null)

  const run = useCallback((p: SimParams) => {
    // Cancel any in-flight simulation
    abortRef.current?.abort()
    abortRef.current = new AbortController()

    setCells([])
    setNominal(null)
    setAnalysis(null)
    setIsRunning(true)

    streamSimulate(p, {
      onNominal:  cell => setNominal(cell),
      onCell:     cell => setCells(prev => [...prev, cell]),
      onAnalysis: data => setAnalysis(data),
      onDone:     ()   => setIsRunning(false),
      onError:    err  => { setIsRunning(false); if (err.name !== 'AbortError') toast.error(err.message) },
    }, abortRef.current.signal)
  }, [])

  // Debounce: 400 ms after last param change
  useEffect(() => {
    if (debounce.current) clearTimeout(debounce.current)
    debounce.current = setTimeout(() => run(params), 400)
    return () => { if (debounce.current) clearTimeout(debounce.current) }
  }, [params, run])

  function updateParams(patch: Partial<SimParams>) {
    setParams(prev => ({ ...prev, ...patch }))
  }

  async function handleReport() {
    if (!cells.length) { toast.error('Run a simulation first'); return }
    const tid = toast.loading('Generating PDF…')
    try {
      await downloadReport(params, cells, nominal?.image_b64 ?? '')
      toast.success('PDF downloaded', { id: tid })
    } catch (e) { toast.error(String(e), { id: tid }) }
  }

  function chartFor(key: 'bossung' | 'contour' | 'tornado'): PlotlyFigure | null {
    return analysis ? analysis[key] : null
  }

  return (
    <div className="flex h-screen overflow-hidden">
      {/* ── Left sidebar ────────────────────────────────────────────────────── */}
      <ParamsSidebar
        params={params}
        onChange={updateParams}
        isRunning={isRunning}
        onGdsUpload={b64 => setCustomMask(b64)}
      />

      {/* ── Main area ───────────────────────────────────────────────────────── */}
      <div className="flex flex-col flex-1 min-w-0 overflow-hidden">
        {/* Header */}
        <header className="flex items-center justify-between px-4 py-2 border-b border-border bg-panel shrink-0">
          <h1 className="font-semibold text-gray-100 text-sm">
            AZ P4110 Process Window Simulator
            <span className="ml-2 text-xs text-gray-500 font-normal">v2.0.0</span>
          </h1>
          <div className="flex items-center gap-2">
            {isRunning && (
              <div className="flex items-center gap-1.5 text-xs text-accent">
                <div className="w-2 h-2 rounded-full bg-accent animate-ping" />
                Simulating…
              </div>
            )}
            <button
              onClick={handleReport}
              disabled={!cells.length}
              className="px-3 py-1 text-xs rounded border border-border text-gray-300 hover:text-gray-100 hover:border-gray-400 disabled:opacity-30"
            >
              Export PDF
            </button>
          </div>
        </header>

        {/* Tab strip */}
        <div className="flex border-b border-border bg-panel shrink-0 overflow-x-auto">
          {TABS.map(tab => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={clsx(
                'px-4 py-2 text-sm font-medium whitespace-nowrap transition-colors',
                activeTab === tab
                  ? 'text-accent border-b-2 border-accent'
                  : 'text-gray-400 hover:text-gray-200',
              )}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Tab content */}
        <div className="flex-1 overflow-hidden">
          {activeTab === 'Matrix' && (
            <MatrixGrid params={params} cells={cells} nominal={nominal} isRunning={isRunning} />
          )}

          {activeTab === 'Bossung' && (
            <div className="h-full p-2">
              {chartFor('bossung')
                ? <PlotlyChart figure={chartFor('bossung')!} className="w-full h-full" />
                : <Empty label="Run simulation to see Bossung curves" running={isRunning} />}
            </div>
          )}

          {activeTab === 'Contour' && (
            <div className="h-full p-2">
              {chartFor('contour')
                ? <PlotlyChart figure={chartFor('contour')!} className="w-full h-full" />
                : <Empty label="Run simulation to see process window contour" running={isRunning} />}
            </div>
          )}

          {activeTab === 'Tornado' && (
            <div className="h-full p-2">
              {chartFor('tornado')
                ? <PlotlyChart figure={chartFor('tornado')!} className="w-full h-full" />
                : <Empty label="Run simulation to see tornado sensitivity chart" running={isRunning} />}
            </div>
          )}

          {activeTab === 'Experiment' && (
            <ExperimentPanel params={params} />
          )}

          {activeTab === 'Quiz' && (
            <QuizPanel params={params} cells={cells} />
          )}
        </div>
      </div>
    </div>
  )
}

function Empty({ label, running }: { label: string; running: boolean }) {
  return (
    <div className="h-full flex items-center justify-center text-gray-500 text-sm">
      {running ? (
        <div className="flex items-center gap-2">
          <div className="w-3 h-3 rounded-full bg-accent/40 animate-pulse" />
          Computing…
        </div>
      ) : label}
    </div>
  )
}
