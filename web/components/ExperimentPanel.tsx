'use client'

import { useState, useEffect } from 'react'
import toast from 'react-hot-toast'
import type { SimParams, ExperimentRecord } from '@/lib/types'
import { fetchGoals, fetchFitMethods, suggestProtocol, fitModel } from '@/lib/api'
import { saveExperiment } from '@/lib/supabase'

interface Props { params: SimParams }

export default function ExperimentPanel({ params }: Props) {
  const [goals,       setGoals]       = useState<string[]>([])
  const [methods,     setMethods]     = useState<string[]>([])
  const [goal,        setGoal]        = useState('')
  const [method,      setMethod]      = useState('')
  const [protocol,    setProtocol]    = useState<ExperimentRecord[]>([])
  const [fitResult,   setFitResult]   = useState<Record<string, unknown> | null>(null)
  const [diagnosis,   setDiagnosis]   = useState('')
  const [loading,     setLoading]     = useState(false)
  const [saveName,    setSaveName]    = useState('')

  useEffect(() => {
    fetchGoals().then(g => { setGoals(g); setGoal(g[0] ?? '') })
    fetchFitMethods().then(m => { setMethods(m); setMethod(m[0] ?? '') })
  }, [])

  async function handleSuggest() {
    if (!goal) return
    setLoading(true)
    try {
      const rows = await suggestProtocol(params, goal)
      setProtocol(rows)
      setFitResult(null)
      setDiagnosis('')
    } catch (e) { toast.error(String(e)) }
    finally { setLoading(false) }
  }

  async function handleFit() {
    if (!protocol.length) { toast.error('Generate a protocol first'); return }
    const measurements = protocol
      .map((r, i) => r.measured_cd_nm != null ? { row_idx: i, cd_nm: r.measured_cd_nm } : null)
      .filter(Boolean) as { row_idx: number; cd_nm: number }[]
    if (!measurements.length) { toast.error('Enter at least one measured CD value'); return }
    setLoading(true)
    try {
      const { result, diagnosis: diag } = await fitModel(params, goal, measurements, method)
      setFitResult(result)
      setDiagnosis(diag)
    } catch (e) { toast.error(String(e)) }
    finally { setLoading(false) }
  }

  async function handleSave() {
    if (!saveName.trim()) { toast.error('Enter a name'); return }
    await saveExperiment(saveName, goal, protocol, fitResult, params)
    toast.success('Experiment saved')
    setSaveName('')
  }

  function updateMeasured(i: number, val: string) {
    const v = parseFloat(val)
    setProtocol(prev => prev.map((r, idx) =>
      idx === i ? { ...r, measured_cd_nm: isNaN(v) ? null : v } : r
    ))
  }

  return (
    <div className="flex flex-col gap-4 p-4 h-full overflow-y-auto">
      <div className="flex flex-wrap gap-3 items-end">
        <div>
          <label className="block text-xs text-gray-400 mb-1">Goal</label>
          <select value={goal} onChange={e => setGoal(e.target.value)}
            className="bg-surface border border-border rounded px-2 py-1.5 text-sm text-gray-100 focus:border-accent outline-none">
            {goals.map(g => <option key={g}>{g}</option>)}
          </select>
        </div>
        <button onClick={handleSuggest} disabled={loading}
          className="px-4 py-1.5 rounded bg-accent text-white text-sm hover:bg-blue-500 disabled:opacity-50">
          Suggest protocol
        </button>
      </div>

      {protocol.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="text-gray-400 border-b border-border">
                  <th className="text-left py-1 pr-3">#</th>
                  <th className="text-left py-1 pr-3">Dose</th>
                  <th className="text-left py-1 pr-3">Develop</th>
                  <th className="text-left py-1 pr-3">Purpose</th>
                  <th className="text-left py-1 pr-3">Pred. CD (nm)</th>
                  <th className="text-left py-1">Meas. CD (nm)</th>
                </tr>
              </thead>
              <tbody>
                {protocol.map((r, i) => (
                  <tr key={i} className="border-b border-border/40 hover:bg-panel/60">
                    <td className="py-1 pr-3 text-gray-500">{i + 1}</td>
                    <td className="py-1 pr-3 font-mono">{r.dose.toFixed(1)}</td>
                    <td className="py-1 pr-3 font-mono">{r.develop.toFixed(0)}</td>
                    <td className="py-1 pr-3 text-gray-300">{r.purpose}</td>
                    <td className="py-1 pr-3 font-mono text-blue-300">
                      {r.predicted_cd_nm != null ? r.predicted_cd_nm.toFixed(0) : '—'}
                    </td>
                    <td className="py-1">
                      <input
                        type="number" placeholder="—"
                        value={r.measured_cd_nm ?? ''}
                        onChange={e => updateMeasured(i, e.target.value)}
                        className="w-20 bg-surface border border-border rounded px-1.5 py-0.5 font-mono text-xs focus:border-accent outline-none"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap gap-3 items-end">
            <div>
              <label className="block text-xs text-gray-400 mb-1">Fit method</label>
              <select value={method} onChange={e => setMethod(e.target.value)}
                className="bg-surface border border-border rounded px-2 py-1.5 text-sm text-gray-100 focus:border-accent outline-none">
                {methods.map(m => <option key={m}>{m}</option>)}
              </select>
            </div>
            <button onClick={handleFit} disabled={loading}
              className="px-4 py-1.5 rounded bg-green-700 text-white text-sm hover:bg-green-600 disabled:opacity-50">
              Fit model
            </button>
          </div>

          {fitResult && (
            <div className="bg-surface rounded border border-border p-3 text-xs font-mono space-y-1">
              {Object.entries(fitResult).map(([k, v]) => (
                <div key={k}>
                  <span className="text-gray-400">{k}:</span>{' '}
                  <span className="text-blue-300">{typeof v === 'number' ? v.toFixed(3) : String(v)}</span>
                </div>
              ))}
              {diagnosis && <div className="text-yellow-300 mt-2 whitespace-pre-wrap">{diagnosis}</div>}
            </div>
          )}

          <div className="flex gap-2 items-center mt-2">
            <input
              placeholder="Save as…"
              value={saveName}
              onChange={e => setSaveName(e.target.value)}
              className="flex-1 bg-surface border border-border rounded px-2 py-1.5 text-sm text-gray-100 focus:border-accent outline-none"
            />
            <button onClick={handleSave}
              className="px-3 py-1.5 rounded border border-border text-sm text-gray-300 hover:text-gray-100 hover:border-gray-400">
              Save
            </button>
          </div>
        </>
      )}
    </div>
  )
}
