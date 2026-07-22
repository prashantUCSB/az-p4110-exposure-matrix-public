import type { SimParams, SimCell, NominalCell, AnalysisPayload, ExperimentRecord } from './types'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

// ── Simulation (SSE) ──────────────────────────────────────────────────────────

export interface SimCallbacks {
  onNominal:  (cell: NominalCell) => void
  onCell:     (cell: SimCell)     => void
  onAnalysis: (data: AnalysisPayload) => void
  onDone:     () => void
  onError:    (err: Error)        => void
}

export async function streamSimulate(
  params: SimParams,
  callbacks: SimCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(`${API}/simulate`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(params),
    signal,
  })

  if (!resp.ok || !resp.body) {
    callbacks.onError(new Error(`Simulate failed: ${resp.status}`))
    return
  }

  const reader  = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer    = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const event = JSON.parse(line.slice(6))
        if      (event.type === 'nominal')  callbacks.onNominal(event)
        else if (event.type === 'cell')     callbacks.onCell(event)
        else if (event.type === 'analysis') callbacks.onAnalysis(event)
        else if (event.type === 'done')     callbacks.onDone()
      }
    }
  } catch (err) {
    if ((err as Error).name !== 'AbortError') {
      callbacks.onError(err as Error)
    }
  }
}

// ── Experiment ─────────────────────────────────────────────────────────────────

export async function fetchGoals(): Promise<string[]> {
  const r = await fetch(`${API}/experiment/goals`)
  const j = await r.json()
  return j.goals
}

export async function fetchFitMethods(): Promise<string[]> {
  const r = await fetch(`${API}/experiment/fit-methods`)
  const j = await r.json()
  return j.methods
}

export async function suggestProtocol(
  sim_params: SimParams, goal: string,
): Promise<ExperimentRecord[]> {
  const r = await fetch(`${API}/experiment/suggest`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ sim_params, goal }),
  })
  const j = await r.json()
  return j.protocol
}

export async function fitModel(
  sim_params: SimParams,
  goal: string,
  measurements: { row_idx: number; cd_nm: number }[],
  method: string,
) {
  const r = await fetch(`${API}/experiment/fit`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ sim_params, goal, measurements, method }),
  })
  return r.json()
}

// ── Masks ──────────────────────────────────────────────────────────────────────

export async function uploadGds(file: File): Promise<{ image_b64: string }> {
  const form = new FormData()
  form.append('file', file)
  const r = await fetch(`${API}/masks/upload`, { method: 'POST', body: form })
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

// ── Quiz ───────────────────────────────────────────────────────────────────────

export async function createQuiz(
  sim_params: SimParams, cells: SimCell[], title: string,
) {
  const r = await fetch(`${API}/quiz`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ sim_params, cells, title }),
  })
  return r.json()
}

export async function getQuiz(quiz_id: string) {
  const r = await fetch(`${API}/quiz/${quiz_id}`)
  return r.json()
}

export async function submitQuiz(
  quiz_id: string, student_name: string, answers: Record<string, string>,
) {
  const r = await fetch(`${API}/quiz/${quiz_id}/submit`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ student_name, answers }),
  })
  return r.json()
}

export async function getQuizResults(quiz_id: string, token: string) {
  const r = await fetch(`${API}/quiz/${quiz_id}/results?token=${token}`)
  return r.json()
}

// ── PDF report ─────────────────────────────────────────────────────────────────

export async function downloadReport(
  sim_params: SimParams, cells: SimCell[], nom_image_b64: string,
): Promise<void> {
  const r = await fetch(`${API}/report`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ sim_params, cells, nom_image_b64 }),
  })
  if (!r.ok) throw new Error('Report generation failed')
  const blob = await r.blob()
  const url  = URL.createObjectURL(blob)
  const a    = document.createElement('a')
  a.href     = url
  a.download = 'ProcessWindowReport.pdf'
  a.click()
  URL.revokeObjectURL(url)
}
