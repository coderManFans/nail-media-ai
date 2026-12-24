export type ContentTypeValue = 'finished' | 'process' | 'product' | 'unrelated' | 'unknown'

export type ContentTypeReviewItem = {
  image_sha: string
  width: number | null
  height: number | null
  status: string
  content_type: ContentTypeValue
  content_type_original: string
  content_type_source: string
  has_face: boolean
  has_face_source: string
  text: string
  text_source: string
  description: string
  visual_evidence: string
  review_reasons: string[]
  need_review: boolean
  recommendation_eligible: boolean
  qualified: boolean
  needs_content_type_review: boolean
}

export type ContentTypeReviewStats = {
  total: number
  counts: Record<ContentTypeValue, number>
  has_face: number
  qualified: number
  manual: number
  pending_review: number
  auto_corrected: number
}

export type ContentTypeReviewQueue = {
  total: number
  items: ContentTypeReviewItem[]
  stats: ContentTypeReviewStats
}

export type ContentTypeReviewDecision = {
  content_type: ContentTypeValue
  has_face?: boolean
  note?: string
}

const STATUS_HINTS: Record<number, string> = {
  403: '写操作被拒绝：请确认已开启本地写入并从前端地址访问',
  404: '未找到该素材，请刷新后重试',
  409: '后台任务运行中，请稍后重试',
  422: '提交内容不符合要求，请检查内容类型与是否有人脸',
  503: '素材库尚未初始化或服务暂不可用',
}

export class ReviewApiError extends Error {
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
    throw new ReviewApiError(response.status, STATUS_HINTS[response.status] || '请求失败，请稍后重试')
  }
  return response.json() as Promise<T>
}

export function describeReviewError(exception: unknown): string {
  if (exception instanceof ReviewApiError) return exception.hint + '（HTTP ' + exception.status + '）'
  return '无法连接本地服务，请确认后端已启动'
}

export const fetchContentTypeQueue = (selected = 'review', limit = 24, offset = 0) =>
  request<ContentTypeReviewQueue>(
    '/content-type-review/queue?' + new URLSearchParams({
      filter: selected, limit: String(limit), offset: String(offset),
    }),
  )

export const submitContentTypeReview = (sha: string, payload: ContentTypeReviewDecision) =>
  request<{image_sha: string; content_type: string; has_face: boolean; qualified: boolean; status: string}>(
    '/content-type-review/' + encodeURIComponent(sha) + '/review', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    },
  )
