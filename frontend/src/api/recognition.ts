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
  writes_enabled?: boolean
  name?: string
  version?: string
  hash?: string
  files?: number
  assets?: { label: string; approved: boolean }[]
  code?: string
  detail?: string
}

/** HTTP 状态到可执行中文提示的映射；原始响应体不进入界面（UI-003）。 */
const STATUS_HINTS: Record<number, string> = {
  403: '写操作被拒绝：请确认已开启本地写入并从前端地址访问',
  404: '未找到对应接口或素材；若提示接口不存在，后端可能仍是旧版本，请重启本地服务',
  422: '参数不合法，请检查素材编号是否为 64 位十六进制',
  503: '识别链路暂不可用：请确认本地模型服务可用、素材库已初始化、识别资源包完整',
}

export class ApiError extends Error {
  status: number
  hint: string
  constructor(status: number, hint: string) {
    super('请求失败（HTTP ' + status + '）')
    this.status = status
    this.hint = hint
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init)
  if (!response.ok) {
    // 只保留状态与建议；响应体可能含原始 JSON，不写入界面
    throw new ApiError(response.status, STATUS_HINTS[response.status] || '请求失败，请稍后重试')
  }
  return response.json() as Promise<T>
}

export function describeError(exception: unknown): string {
  if (exception instanceof ApiError) return exception.hint + '（HTTP ' + exception.status + '）'
  return '无法连接本地服务，请确认后端已启动'
}

export type ReviewDecision = 'accepted' | 'corrected' | 'rejected'

const jsonHeaders = { 'Content-Type': 'application/json' }

export const fetchSkill = () => request<SkillStatus>('/recognition/skill')
export const fetchRuns = (imageSha: string, limit = 5) =>
  request<{ items: RecognitionRun[] }>(
    '/recognition/runs?' + new URLSearchParams({ image_sha: imageSha, limit: String(limit) }),
  )
export const fetchQueue = (limit = 20, offset = 0) =>
  request<{ total: number; items: RecognitionRun[] }>(
    '/recognition/queue?' + new URLSearchParams({limit: String(limit), offset: String(offset)}),
  )
export const submitReview = (runId: string,
  payload: { decision: ReviewDecision; nail_shape?: string | null; nail_length?: string | null; note?: string }) =>
  request<{ run_id: string; decision: string }>('/recognition/runs/' + runId + '/review', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

// 保留给命令行/后续“识别任务”入口使用；当前界面不再有单张试用入口。
export const runRecognition = (imageSha: string, contentType?: string) =>
  request<RecognitionRun>('/recognition/runs', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ image_sha: imageSha, content_type: contentType || null }),
  })
