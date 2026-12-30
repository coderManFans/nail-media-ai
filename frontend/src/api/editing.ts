/** 素材加工（editing）HTTP 客户端与类型。
 *
 * 约定（UI-003 / EDIT1-BR-008）：
 * - 错误只暴露可理解的中文原因与建议，不把原始响应体/JSON 写入界面；
 * - 领域错误 detail={code,message,retryable} 的 message 是后端写好的中文业务文案，可直接展示，
 *   但结构化字段（code/retryable）单独保留给调用方决策，不做字符串拼接原始 JSON。
 */

export type ToolCapability = {
  id: string
  version: string
  resource_class: string
  timeout_seconds: number
  available: boolean
  reason?: string
}

export type EditingCapabilities = {
  enabled: boolean
  tools: ToolCapability[]
}

export type RecipeStep = {tool: string; params: Record<string, unknown>}
export type EditingRecipeBody = {recipe_version: string; steps: RecipeStep[]}

export type RecipeRecord = {
  id: string
  name: string
  version: number
  recipe: EditingRecipeBody
  created_at?: string
}

export type EditingRunStep = {
  step_no: number
  tool_id: string
  status: string
  attempts?: number
  error_code?: string | null
}

export type EditingRun = {
  id: string
  task_id?: string
  source_sha?: string
  status: string
  fence?: number
  error_code?: string | null
  steps?: EditingRunStep[]
}

export type EditingTask = {
  id: string
  status: string
  cancel_requested: number
  created_at?: string
  updated_at?: string
  runs?: EditingRun[]
  run_count?: number
  runs_total?: number
  runs_succeeded?: number
  runs_failed?: number
  runs_cancelled?: number
  runs_running?: number
  runs_queued?: number
}

export type EditingDerivative = {
  id: string
  source_sha: string
  parent_id: string | null
  output_sha: string
  version: number
  derivative_type: string
  width: number
  height: number
  file_size: number
  review_status: 'PENDING' | 'APPROVED' | 'REJECTED' | string
  review_reason?: string | null
  reviewed_at?: string | null
  reviewed_by?: string | null
  created_at?: string
  publication_status?: string | null
  publication_id?: string | null
  published_work_id?: string | null
  recipe_name?: string | null
}

export type PublishPreview = {
  work_id: string
  slot: number
  derivative_id: string
  old_url: string
  new_url: string
  expected_manifest_sha: string
  dry_run: boolean
  status?: string
  publication_id?: string
  backup_path?: string
}

export class EditingApiError extends Error {
  status: number
  code: string
  retryable: boolean
  /** 面向用户的中文原因 + 建议（不是原始响应体） */
  hint: string
  constructor(status: number, code: string, hint: string, retryable = false) {
    super(hint)
    this.status = status
    this.code = code
    this.hint = hint
    this.retryable = retryable
  }
}

const STATUS_HINTS: Record<number, string> = {
  403: '写操作被拒绝：请确认已开启本地写入、从工作台页面访问，且该写入已获授权',
  404: '未找到对应记录；列表可能已变化，请刷新后重试',
  409: '当前状态不允许该操作（可能已被其他人修改），请刷新后重试',
  422: '提交内容不符合要求，请检查参数范围后重试',
  503: '素材加工功能尚未开启或服务不可用，请确认开关与本地服务状态',
}

type DetailShape = {code?: string; message?: string; retryable?: boolean}

async function readDetail(response: Response): Promise<DetailShape> {
  try {
    const body = (await response.json()) as {detail?: unknown}
    const detail = body?.detail
    if (detail && typeof detail === 'object') {
      const d = detail as DetailShape
      return {
        code: typeof d.code === 'string' ? d.code : '',
        message: typeof d.message === 'string' ? d.message : '',
        retryable: !!d.retryable,
      }
    }
  } catch {
    // 非结构化错误：丢弃响应体，只保留状态码映射（UI-003）
  }
  return {}
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init)
  if (!response.ok) {
    const detail = await readDetail(response)
    const code = detail.code || 'HTTP_' + response.status
    const hint = detail.message || STATUS_HINTS[response.status] || '请求失败，请稍后重试'
    throw new EditingApiError(response.status, code, hint, !!detail.retryable)
  }
  return (await response.json()) as T
}

function jsonBody(payload: unknown): RequestInit {
  return {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  }
}

export function editingImageUrl(derivativeId: string): string {
  return '/api/editing/derivatives/' + encodeURIComponent(derivativeId) + '/image'
}

export function fetchCapabilities(): Promise<EditingCapabilities> {
  return request<EditingCapabilities>('/editing/capabilities')
}

export function createRecipe(name: string, recipe: EditingRecipeBody): Promise<RecipeRecord> {
  return request<RecipeRecord>('/editing/recipes', jsonBody({name, recipe}))
}

export function listRecipes(limit = 20, offset = 0): Promise<{items: RecipeRecord[]; total: number}> {
  return request('/editing/recipes?' + new URLSearchParams({limit: String(limit), offset: String(offset)}))
}

export function createTask(input: {
  source_shas: string[]
  recipe_id: string
  request_key: string
  force?: boolean
}): Promise<EditingTask & {created?: boolean}> {
  return request('/editing/tasks', jsonBody(input))
}

export function listTasks(params: {status?: string; limit?: number; offset?: number} = {}): Promise<{
  items: EditingTask[]
  total: number
}> {
  const query = new URLSearchParams()
  query.set('limit', String(params.limit ?? 20))
  query.set('offset', String(params.offset ?? 0))
  if (params.status) query.set('status', params.status)
  return request('/editing/tasks?' + query.toString())
}

export function getTask(taskId: string): Promise<EditingTask> {
  return request('/editing/tasks/' + encodeURIComponent(taskId))
}

export function cancelTask(taskId: string): Promise<EditingTask> {
  return request('/editing/tasks/' + encodeURIComponent(taskId) + '/cancel', jsonBody({}))
}

export function retryRun(runId: string, requestKey: string): Promise<EditingRun> {
  return request('/editing/runs/' + encodeURIComponent(runId) + '/retry',
    jsonBody({request_key: requestKey}))
}

export function listDerivatives(sourceSha: string, limit = 20, offset = 0): Promise<{
  items: EditingDerivative[]
  total: number
}> {
  return request('/editing/assets/' + encodeURIComponent(sourceSha) + '/derivatives?' +
    new URLSearchParams({limit: String(limit), offset: String(offset)}))
}

export function listApprovedDerivatives(params: {limit?: number; offset?: number; sourceSha?: string} = {}): Promise<{
  items: EditingDerivative[]
  total: number
}> {
  const query = new URLSearchParams({
    review_status: 'APPROVED',
    limit: String(params.limit ?? 24),
    offset: String(params.offset ?? 0),
  })
  if (params.sourceSha) query.set('source_sha', params.sourceSha)
  return request('/editing/derivatives?' + query.toString())
}

export function reviewDerivative(derivativeId: string, decision: 'APPROVED' | 'REJECTED',
  reason?: string): Promise<EditingDerivative> {
  return request('/editing/derivatives/' + encodeURIComponent(derivativeId) + '/review',
    jsonBody({decision, reason: reason ?? undefined}))
}

export function previewPublish(derivativeId: string, workId: string, slot: number,
  expectedManifestSha?: string): Promise<PublishPreview> {
  return request('/editing/derivatives/' + encodeURIComponent(derivativeId) + '/publish',
    jsonBody({work_id: workId, slot, dry_run: true, expected_manifest_sha: expectedManifestSha}))
}

export function commitPublish(derivativeId: string, workId: string, slot: number,
  expectedManifestSha: string): Promise<PublishPreview> {
  return request('/editing/derivatives/' + encodeURIComponent(derivativeId) + '/publish',
    jsonBody({
      work_id: workId, slot, dry_run: false, confirm_authorized: true,
      expected_manifest_sha: expectedManifestSha,
    }))
}

export function rollbackPublication(publicationId: string, expectedManifestSha: string): Promise<{
  status: string; work_id: string; slot: number
}> {
  return request('/editing/publications/' + encodeURIComponent(publicationId) + '/rollback',
    jsonBody({dry_run: false, confirm_authorized: true, expected_manifest_sha: expectedManifestSha}))
}

export function previewRollback(publicationId: string): Promise<{
  expected_manifest_sha: string; old_url: string; new_url: string
}> {
  return request('/editing/publications/' + encodeURIComponent(publicationId) + '/rollback',
    jsonBody({dry_run: true}))
}

// --- 拼图切图（EDIT1-BR-016）-----------------------------------------------

export type CollageSplitTile = {
  index: number
  width: number
  height: number
  image_url: string
}

export type CollageSplitPreview = {
  plan_id: string
  source_sha: string
  mode: 'auto' | 'grid'
  rows: number
  cols: number
  tile_count: number
  trim: boolean
  warnings: string[]
  tiles: CollageSplitTile[]
}

export type CollageSplitAsset = {
  tile_index: number
  image_sha: string
  width: number
  height: number
  created: boolean
  already_exists: boolean
  image_url: string
}

export type CollageSplitCommitResult = {
  plan_id: string
  source_sha: string
  created_count: number
  existing_count: number
  assets: CollageSplitAsset[]
}

export function previewCollageSplit(input: {
  source_sha: string
  mode: 'auto' | 'grid'
  rows?: number
  cols?: number
  trim: boolean
}): Promise<CollageSplitPreview> {
  return request<CollageSplitPreview>('/editing/splits/preview', jsonBody(input))
}

export function commitCollageSplit(planId: string, input: {
  source_sha: string
  tile_indexes: number[]
  confirm_reviewed: boolean
}): Promise<CollageSplitCommitResult> {
  return request<CollageSplitCommitResult>(
    '/editing/splits/' + encodeURIComponent(planId) + '/commit', jsonBody(input))
}

// --- 第二期：自然语言计划（EDIT2-BR-007）-----------------------------------

export type LocalModelCapability = {
  id: string
  role?: string
  available: boolean
  digest?: string | null
  reason?: string | null
  code?: string | null
}

export type EditingModels = {
  enabled?: boolean
  models: LocalModelCapability[]
  tools?: ToolCapability[]
  manual_fallback: boolean
  manual_template: EditingRecipeBody
  local_only?: boolean
  budget?: Record<string, unknown>
}

export type EditingPlan = {
  id: string
  status: string
  recipe: EditingRecipeBody | null
  risk_flags: string[]
  error_code?: string | null
  model_id?: string
  skill_digest?: string
  source_sha?: string
  input_sha?: string
  parent_id?: string | null
  request_text?: string
  task_id?: string | null
  created_at?: string
  confirmed_at?: string | null
}

export type PlanConfirmResult = {
  id: string
  task_id: string
  status: string
  plan_id: string
  plan_status: string
  created: boolean
  runs?: string[]
}

export function listEditingModels(): Promise<EditingModels> {
  return request<EditingModels>('/editing/models')
}

export function createPlan(input: {
  source_sha: string
  request_text: string
  parent_id?: string
}): Promise<{id: string; status: string}> {
  return request('/editing/plans', jsonBody(input))
}

export function getPlan(planId: string): Promise<EditingPlan> {
  return request<EditingPlan>('/editing/plans/' + encodeURIComponent(planId))
}

export function confirmPlan(planId: string, input: {
  recipe: EditingRecipeBody
  request_key: string
}): Promise<PlanConfirmResult> {
  return request<PlanConfirmResult>(
    '/editing/plans/' + encodeURIComponent(planId) + '/confirm', jsonBody(input))
}
