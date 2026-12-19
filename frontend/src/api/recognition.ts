export type ReasonItem = { code: string; label: string }

export type RecognitionRun = {
  run_id: string
  image_sha: string
  status: 'success' | 'review' | 'failed'
  status_label: string
  strategy_version: string
  model: string
  created: number | null
  shape: string | null
  length: string | null
  ratio: number | null
  visible_nails: number | null
  shape_evidence: string | null
  length_evidence: string | null
  review_reasons: ReasonItem[]
  issues: ReasonItem[]
  error: string | null
}

export type SkillStatus = {
  ready: boolean
  name?: string
  version?: string
  hash?: string
  files?: number
  assets?: { label: string; approved: boolean }[]
  code?: string
  detail?: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init)
  if (!response.ok) {
    throw new Error('请求失败 HTTP ' + response.status + ' ' + (await response.text()).slice(0, 200))
  }
  return response.json() as Promise<T>
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export const fetchSkill = () => request<SkillStatus>('/recognition/skill')
export const fetchRuns = (imageSha: string, limit = 5) =>
  request<{ items: RecognitionRun[] }>(
    '/recognition/runs?' + new URLSearchParams({ image_sha: imageSha, limit: String(limit) }),
  )
export const runRecognition = (imageSha: string, contentType?: string) =>
  request<RecognitionRun>('/recognition/runs', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ image_sha: imageSha, content_type: contentType || null }),
  })
