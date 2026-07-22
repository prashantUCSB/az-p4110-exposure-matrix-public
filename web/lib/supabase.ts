import { createClient } from '@supabase/supabase-js'

const url = process.env.NEXT_PUBLIC_SUPABASE_URL!
const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!

export const supabase = createClient(url, key)

// ── Session ID ─────────────────────────────────────────────────────────────────
// A UUID stored in localStorage — identifies this browser without requiring login.

export function getSessionId(): string {
  if (typeof window === 'undefined') return ''
  let id = localStorage.getItem('sim_session_id')
  if (!id) {
    id = crypto.randomUUID()
    localStorage.setItem('sim_session_id', id)
  }
  return id
}

// ── Presets ───────────────────────────────────────────────────────────────────

export async function savePreset(name: string, params: object) {
  return supabase.from('presets').insert({ name, params })
}

export async function loadPresets() {
  return supabase.from('presets').select('*').order('created_at', { ascending: false })
}

// ── Experiments ───────────────────────────────────────────────────────────────

export async function saveExperiment(
  name: string, goal: string,
  records: object[], fit_result: object | null,
  sim_params: object,
) {
  const session_id = getSessionId()
  return supabase.from('experiments').insert({
    session_id, name, goal, records, fit_result, sim_params,
  })
}

export async function loadExperiments() {
  const session_id = getSessionId()
  return supabase
    .from('experiments')
    .select('*')
    .eq('session_id', session_id)
    .order('created_at', { ascending: false })
}
