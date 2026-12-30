/** 素材加工工作台状态（EDIT1-BR-008）。
 *
 * - 模块级单例：素材管理页/详情弹窗可把选中素材送入加工工作台；
 * - 任务轮询 2 秒一次，离开页面（组件卸载）停止，任务全部到终态后自动停止；
 * - 所有写操作带 busy 闸门，禁止重复点击；失败保留当前输入。
 */
import {computed, ref} from 'vue'
import {
  EditingApiError,
  cancelTask,
  confirmPlan,
  createPlan,
  createRecipe,
  createTask,
  fetchCapabilities,
  getPlan,
  getTask,
  listDerivatives,
  listEditingModels,
  listRecipes,
  listTasks,
  retryRun,
  reviewDerivative,
  type EditingCapabilities,
  type EditingDerivative,
  type EditingPlan,
  type EditingRecipeBody,
  type EditingTask,
  type LocalModelCapability,
  type RecipeRecord,
  type RecipeStep,
  type ToolCapability,
} from '../api/editing'

export const TERMINAL_TASK_STATES = ['SUCCEEDED', 'FAILED', 'CANCELLED', 'PARTIAL']
export const DEFAULT_RECIPE_NAME = '默认方案'
export const POLL_INTERVAL_MS = 2000
export const TOOL_LABELS: Record<string, string> = {
  quality_inspect: '质量检查',
  crop: '裁剪',
  resize: '缩放',
  sharpen: '锐化',
  denoise: '降噪',
  super_resolution: '超分辨率',
  watermark_removal: '去水印',
  text_removal: '去除文字',
  smart_crop: '智能构图',
  background_blur: '背景虚化',
  background_remove: '背景去除',
  display_export: '成品导出',
}
export const TASK_STATUS_LABELS: Record<string, string> = {
  QUEUED: '排队中',
  RUNNING: '处理中',
  SUCCEEDED: '已完成',
  PARTIAL: '部分完成',
  FAILED: '失败',
  CANCELLED: '已取消',
}
export const VERSION_TYPE_LABELS: Record<string, string> = {
  edited: '精修',
  upscaled: '超分',
  cropped: '裁剪',
  preview: '预览',
}
export const REVIEW_LABELS: Record<string, string> = {
  PENDING: '待审核',
  APPROVED: '已批准',
  REJECTED: '已拒绝',
}
export const PUBLICATION_LABELS: Record<string, string> = {
  PREPARED: '发布准备中',
  UPLOADED: '已上传待生效',
  PUBLISHED: '已发布',
  FAILED: '发布失败',
  RECONCILIATION_REQUIRED: '发布待人工核对',
  ROLLED_BACK: '已回滚',
}
export const PLAN_STATUS_LABELS: Record<string, string> = {
  PROPOSED: '已受理',
  CONFIRMED: '已确认',
  INVALID: '方案无效',
  FAILED: '生成失败',
}
export const PLAN_TERMINAL_STATES = ['CONFIRMED', 'INVALID', 'FAILED']
export const RISK_FLAG_LABELS: Record<string, string> = {
  manual_confirmation_required: '需人工确认',
  low_resolution: '原图分辨率偏低',
  upscale_may_change_style: '超分可能改变款式',
  smart_crop_review_required: '智能构图需人工核对',
  transparent_background_review: '透明背景需人工核对',
  ai_plan_invalid: '方案生成结果无效，可手工调整',
  ai_plan_unavailable: '本地规划模型不可用，可手工模板',
  ai_review_unavailable: 'AI 复核不可用，需人工复核',
  ai_review_invalid: 'AI 复核结果无效，需人工复核',
}
export const MODEL_STATUS_LABELS: Record<string, string> = {
  available: '本地模型可用',
  unavailable: '本地规划模型不可用',
  unknown: '模型状态未知',
}
export const MANUAL_FALLBACK_STEPS: RecipeStep[] = [
  {tool: 'quality_inspect', params: {}},
  {tool: 'sharpen', params: {amount: 0.3}},
  {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
]
export function planStatusLabel(status: string): string {
  return PLAN_STATUS_LABELS[status] || '处理中'
}
export function riskFlagLabel(flag: string): string {
  return RISK_FLAG_LABELS[flag] || '其他风险提示'
}
export function cloneRecipeSteps(steps: RecipeStep[]): RecipeStep[] {
  return steps.map((step) => ({tool: step.tool, params: {...step.params}}))
}

export const ERROR_CODE_LABELS: Record<string, string> = {
  TIMEOUT: '处理超时',
  RESOURCE_BUSY: '资源被占用',
  IO_ERROR: '读写失败',
  QUALITY_FAILED: '质量检查未通过',
  INVALID_PARAMS: '参数不合法',
  MODEL_UNAVAILABLE: '模型不可用',
  INPUT_CHANGED: '原图已变化',
  INPUT_MISSING: '原图缺失',
  CANCELLED: '已取消',
  INTERNAL: '内部错误',
}

export function emptySteps(): RecipeStep[] {
  return [
    {tool: 'quality_inspect', params: {}},
    {tool: 'sharpen', params: {amount: 0.5}},
    {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
  ]
}

function newRequestKey(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 8)
  return `${prefix}-${Date.now().toString(36)}-${rand}`
}

// --- 模块级状态（单例）-----------------------------------------------------
const enabled = ref(false)
const capabilitiesLoaded = ref(false)
const tools = ref<ToolCapability[]>([])

const recipes = ref<RecipeRecord[]>([])
const activeRecipeId = ref('')
const recipeName = ref('')
const recipeSteps = ref<RecipeStep[]>(emptySteps())
const recipeBusy = ref(false)
const recipeError = ref('')

const assets = ref<any[]>([])
const assetTotal = ref(0)
const assetPage = ref(1)
const assetState = ref('')
const assetsBusy = ref(false)
const assetsError = ref('')

const pendingSources = ref<string[]>([])
const selectedSha = ref('')
const derivatives = ref<EditingDerivative[]>([])
const derivativesTotal = ref(0)
const selectedDerivativeId = ref('')
const derivativesBusy = ref(false)
const derivativesError = ref('')

const tasks = ref<EditingTask[]>([])
const tasksTotal = ref(0)
const activeTask = ref<EditingTask | null>(null)
const tasksBusy = ref(false)
const tasksError = ref('')
const submitBusy = ref(false)
const taskActionBusy = ref(false)
const reviewBusy = ref(false)
const reviewError = ref('')

// 第二期：本地模型能力与自然语言计划
const editingModels = ref<LocalModelCapability[]>([])
const modelsLoaded = ref(false)
const modelsBusy = ref(false)
const modelsError = ref('')
const manualTemplate = ref<EditingRecipeBody>({
  recipe_version: '1.0', steps: cloneRecipeSteps(MANUAL_FALLBACK_STEPS)})
const activePlan = ref<EditingPlan | null>(null)
const planBusy = ref(false)
const planPolling = ref(false)
const planError = ref('')
const planRequestText = ref('')
let lastPlanConfirmKey = ''
let lastPlanConfirmRecipe = ''

let pollTimer: ReturnType<typeof setInterval> | null = null
let planPollTimer: ReturnType<typeof setInterval> | null = null

const anyActiveTask = computed(() =>
  tasks.value.some((task) => !TERMINAL_TASK_STATES.includes(task.status)))

const modelAvailable = computed(() => editingModels.value.some((model) => model.available))
const modelStatusText = computed(() => modelAvailable.value
  ? MODEL_STATUS_LABELS.available
  : MODEL_STATUS_LABELS.unavailable)


function taskCounts(task: EditingTask) {
  const runs = task.runs || []
  return {
    succeeded: runs.filter((r) => r.status === 'SUCCEEDED').length,
    failed: runs.filter((r) => r.status === 'FAILED').length,
    cancelled: runs.filter((r) => r.status === 'CANCELLED').length,
    running: runs.filter((r) => r.status === 'RUNNING').length,
    queued: runs.filter((r) => r.status === 'QUEUED').length,
  }
}

async function guarded<T>(busy: {value: boolean}, error: {value: string}, fn: () => Promise<T>,
  label: string): Promise<T | null> {
  if (busy.value) return null                              // 防重复点击
  busy.value = true
  error.value = ''
  try {
    return await fn()
  } catch (e) {
    error.value = e instanceof EditingApiError ? e.hint : `${label}失败，请稍后重试`
    return null
  } finally {
    busy.value = false
  }
}

async function loadCapabilities(): Promise<void> {
  try {
    const data = await fetchCapabilities()
    enabled.value = !!data?.enabled
    tools.value = Array.isArray(data?.tools) ? data.tools : []
  } catch {
    enabled.value = false
    tools.value = []
  } finally {
    capabilitiesLoaded.value = true
  }
}

function toolAvailable(toolId: string): boolean {
  const found = tools.value.find((tool) => tool.id === toolId)
  return found ? found.available : true
}

function toolReason(toolId: string): string {
  return tools.value.find((tool) => tool.id === toolId)?.reason || ''
}

async function loadAssets(): Promise<void> {
  assetsBusy.value = true
  assetsError.value = ''
  try {
    const query = new URLSearchParams({
      limit: '12', offset: String((assetPage.value - 1) * 12),
    })
    if (assetState.value) query.set('state', assetState.value)
    // 素材加工只处理美甲成品图片
    query.set('content_type', 'finished')
    const response = await fetch('/api/assets?' + query.toString())
    if (!response.ok) throw new Error('assets')
    const data = await response.json()
    assets.value = Array.isArray(data?.items) ? data.items : []
    assetTotal.value = Number(data?.total) || 0
  } catch {
    assets.value = []
    assetsError.value = '素材列表加载失败，请确认本地服务可用后重试'
  } finally {
    assetsBusy.value = false
  }
}

async function selectAsset(sha: string): Promise<void> {
  selectedSha.value = sha
  selectedDerivativeId.value = ''
  await loadDerivatives()
}

async function loadDerivatives(): Promise<void> {
  if (!selectedSha.value) {
    derivatives.value = []
    derivativesTotal.value = 0
    return
  }
  derivativesBusy.value = true
  derivativesError.value = ''
  try {
    const page = await listDerivatives(selectedSha.value, 20, 0)
    derivatives.value = page.items || []
    derivativesTotal.value = page.total || 0
    if (!derivatives.value.some((d) => d.id === selectedDerivativeId.value)) {
      // 默认选最新版本；切换版本不触发发布
      selectedDerivativeId.value = derivatives.value[0]?.id || ''
    }
  } catch (e) {
    derivativesError.value = e instanceof EditingApiError ? e.hint : '版本列表加载失败，请稍后重试'
  } finally {
    derivativesBusy.value = false
  }
}

async function loadRecipes(): Promise<void> {
  try {
    const page = await listRecipes(20, 0)
    recipes.value = page.items || []
    if (!activeRecipeId.value && recipes.value.length) {
      activeRecipeId.value = recipes.value[0].id
      recipeName.value = recipes.value[0].name
      recipeSteps.value = recipes.value[0].recipe?.steps?.map((s) => ({
        tool: s.tool, params: {...s.params},
      })) || emptySteps()
    } else if (!recipes.value.length && !recipeName.value.trim()) {
      // 还没有任何已保存方案时给默认名称，用户可直接保存/提交，无需先想名字
      recipeName.value = DEFAULT_RECIPE_NAME
    }
  } catch {
    recipes.value = []
    if (!recipeName.value.trim()) recipeName.value = DEFAULT_RECIPE_NAME
  }
}

function selectRecipe(recipeId: string): void {
  activeRecipeId.value = recipeId
  const found = recipes.value.find((r) => r.id === recipeId)
  if (found) {
    recipeName.value = found.name
    recipeSteps.value = found.recipe.steps.map((s) => ({tool: s.tool, params: {...s.params}}))
  }
}

/** 成品与原图差异提示：避免"超分后又被导出上限缩回原尺寸"等看不出效果的参数组合。 */
export function recipeScaleHint(
  steps: RecipeStep[], width?: number, height?: number,
): string {
  const exportStep = steps.find((s) => s.tool === 'display_export')
  if (!exportStep) return ''
  const exportMax = Number(exportStep.params.max_side ?? 1024)
  const sr = steps.find((s) => s.tool === 'super_resolution')
  const scale = sr ? Number(sr.params.scale ?? 2) : 0
  const resize = steps.find((s) => s.tool === 'resize')
  const hasCrop = steps.some((s) => s.tool === 'crop')
  const originalLong = width && height ? Math.max(width, height) : 0
  if (scale && originalLong) {
    let longSide = resize ? Math.min(originalLong, Number(resize.params.max_side ?? originalLong)) : originalLong
    longSide = Math.round(longSide * scale)
    if (exportMax < longSide) {
      return `导出长边上限 ${exportMax} 小于超分后的 ${longSide} 像素，成品会被缩回接近原图尺寸，几乎看不出超分效果；` +
        `建议把导出长边上限调到 ${longSide} 或更大`
    }
  }
  if (originalLong && !scale && !resize && !hasCrop && exportMax >= originalLong) {
    return `当前方案未裁剪、未缩放也未超分，导出尺寸与原图相同（${width}×${height}），` +
      '只做画质处理时左右差异会很小；想看出明显变化可加「裁剪」或调小「导出长边上限」'
  }
  return ''
}

function recipeProblem(steps: RecipeStep[]): string {
  if (!steps.length) return '至少需要一步处理'
  if (steps[0].tool !== 'quality_inspect') return '第一步必须是质量检查'
  const exports = steps.filter((s) => s.tool === 'display_export')
  if (exports.length !== 1 || steps[steps.length - 1].tool !== 'display_export') {
    return '最后一步必须是唯一的成品导出'
  }
  if (steps.length > 12) return '步骤不能超过 12 步'
  if (steps.filter((s) => s.tool === 'super_resolution').length > 1) return '超分辨率最多一步'
  return ''
}

async function saveRecipe(): Promise<RecipeRecord | null> {
  const problem = recipeProblem(recipeSteps.value)
  if (problem) {
    recipeError.value = problem
    return null
  }
  const name = recipeName.value.trim()
  if (!name) {
    recipeError.value = '请填写方案名称'
    return null
  }
  return guarded(recipeBusy, recipeError, async () => {
    const record = await createRecipe(name, {recipe_version: '1.0', steps: recipeSteps.value})
    // 接口字段缺失时用提交的名称兜底，避免下拉出现 undefined
    const saved = {...record, name: record.name || name}
    recipes.value = [saved, ...recipes.value]
    activeRecipeId.value = saved.id
    recipeName.value = saved.name
    return saved
  }, '保存方案')
}

async function submitTask(sourceShas?: string[]): Promise<EditingTask | null> {
  const shas = (sourceShas && sourceShas.length ? sourceShas : pendingSources.value).slice()
  if (!shas.length && selectedSha.value) shas.push(selectedSha.value)
  if (!shas.length) {
    tasksError.value = '请先在左侧选择要加工的素材'
    return null
  }
  if (!activeRecipeId.value) {
    tasksError.value = '请先保存处理方案'
    return null
  }
  const problem = recipeProblem(recipeSteps.value)
  if (problem) {
    tasksError.value = problem
    return null
  }
  return guarded(submitBusy, tasksError, async () => {
    const saved = await saveRecipe()
    if (!saved) throw new EditingApiError(422, 'RECIPE_INVALID', recipeError.value || '方案保存失败')
    const task = await createTask({
      source_shas: shas, recipe_id: saved.id, request_key: newRequestKey('task'),
    })
    pendingSources.value = []
    await loadTasks()
    if (sourceShas && sourceShas.length === 1) await selectAsset(sourceShas[0])
    return task
  }, '提交任务')
}

async function loadTasks(): Promise<void> {
  tasksBusy.value = true
  tasksError.value = ''
  try {
    const page = await listTasks({limit: 20, offset: 0})
    tasks.value = page.items || []
    tasksTotal.value = page.total || 0
    if (activeTask.value) {
      const still = tasks.value.find((t) => t.id === activeTask.value?.id)
      if (still) activeTask.value = await getTask(still.id)
    }
  } catch (e) {
    tasksError.value = e instanceof EditingApiError ? e.hint : '任务列表加载失败，请稍后重试'
  } finally {
    tasksBusy.value = false
  }
}

async function openTask(taskId: string): Promise<void> {
  const detail = await guarded(tasksBusy, tasksError, async () => getTask(taskId), '加载任务详情')
  if (detail) activeTask.value = detail
}

async function cancelTaskAction(taskId: string): Promise<void> {
  await guarded(taskActionBusy, tasksError, async () => {
    await cancelTask(taskId)
    await loadTasks()
  }, '取消任务')
}

async function retryRunAction(runId: string): Promise<void> {
  await guarded(taskActionBusy, tasksError, async () => {
    await retryRun(runId, newRequestKey('retry'))
    await loadTasks()
  }, '重试')
}

async function reviewAction(derivativeId: string, decision: 'APPROVED' | 'REJECTED',
  reason: string): Promise<boolean> {
  const clean = reason.trim()
  if (decision === 'REJECTED' && !clean) {
    reviewError.value = '拒绝必须填写原因'
    return false
  }
  if (reviewBusy.value) return false
  reviewBusy.value = true
  reviewError.value = ''
  try {
    await reviewDerivative(derivativeId, decision, clean || undefined)
    await loadDerivatives()
    return true
  } catch (e) {
    reviewError.value = e instanceof EditingApiError ? e.hint : '审核提交失败，请稍后重试'
    return false
  } finally {
    reviewBusy.value = false
  }
}

async function loadEditingModels(): Promise<void> {
  modelsBusy.value = true
  modelsError.value = ''
  try {
    const data = await listEditingModels()
    editingModels.value = Array.isArray(data?.models) ? data.models : []
    if (Array.isArray(data?.tools) && data.tools.length) tools.value = data.tools
    if (data?.manual_template?.steps?.length) {
      manualTemplate.value = {
        recipe_version: data.manual_template.recipe_version || '1.0',
        steps: cloneRecipeSteps(data.manual_template.steps),
      }
    }
  } catch (e) {
    editingModels.value = []
    modelsError.value = e instanceof EditingApiError ? e.hint : '本地模型能力加载失败，可继续使用手工模板'
  } finally {
    modelsBusy.value = false
    modelsLoaded.value = true
  }
}

function stopPlanPolling(): void {
  if (planPollTimer !== null) {
    clearInterval(planPollTimer)
    planPollTimer = null
  }
  planPolling.value = false
}

async function pollPlanOnce(): Promise<void> {
  if (!activePlan.value) {
    stopPlanPolling()
    return
  }
  try {
    const detail = await getPlan(activePlan.value.id)
    activePlan.value = detail
    const ready = detail.status === 'PROPOSED' && !!detail.recipe
    if (PLAN_TERMINAL_STATES.includes(detail.status) || ready) {
      stopPlanPolling()
    }
  } catch (e) {
    planError.value = e instanceof EditingApiError ? e.hint : '方案生成状态刷新失败，请稍后重试'
    stopPlanPolling()
  }
}

function startPlanPolling(): void {
  if (planPollTimer !== null) return
  planPolling.value = true
  planPollTimer = setInterval(() => { void pollPlanOnce() }, POLL_INTERVAL_MS)
}

async function generatePlan(requestText: string): Promise<{id: string; status: string} | null> {
  if (planBusy.value) return null
  const clean = requestText.trim()
  if (!selectedSha.value) {
    planError.value = '请先在左侧选择要加工的素材'
    return null
  }
  if (!clean || clean.length > 1000) {
    planError.value = '请填写加工需求（1-1000 字）'
    return null
  }
  planBusy.value = true
  planError.value = ''
  try {
    planRequestText.value = clean
    const created = await createPlan({source_sha: selectedSha.value, request_text: clean})
    activePlan.value = {
      id: created.id, status: created.status, recipe: null, risk_flags: [],
    }
    startPlanPolling()
    return created
  } catch (e) {
    planError.value = e instanceof EditingApiError ? e.hint : '方案生成提交失败，请稍后重试'
    return null
  } finally {
    planBusy.value = false
  }
}

function applyPlanRecipe(recipe: EditingRecipeBody): void {
  recipeSteps.value = cloneRecipeSteps(recipe.steps || [])
  activeRecipeId.value = ''
  recipeName.value = recipeName.value.trim() || '智能方案'
}

async function confirmPlanAction(draft: EditingRecipeBody): Promise<{task_id: string; status: string} | null> {
  if (planBusy.value) return null
  if (!activePlan.value) {
    planError.value = '当前没有可确认的方案，请先生成或使用手工模板'
    return null
  }
  const problem = recipeProblem(draft.steps || [])
  if (problem) {
    planError.value = problem
    return null
  }
  const recipe: EditingRecipeBody = {recipe_version: '1.0', steps: cloneRecipeSteps(draft.steps || [])}
  const signature = JSON.stringify(recipe)
  if (!lastPlanConfirmKey || lastPlanConfirmRecipe !== signature) {
    lastPlanConfirmKey = newRequestKey('confirm')
    lastPlanConfirmRecipe = signature
  }
  planBusy.value = true
  planError.value = ''
  try {
    const result = await confirmPlan(activePlan.value.id, {
      recipe, request_key: lastPlanConfirmKey,
    })
    applyPlanRecipe(recipe)
    activePlan.value = {
      ...activePlan.value,
      status: result.plan_status || 'CONFIRMED',
      task_id: result.task_id,
      recipe,
    }
    stopPlanPolling()
    await loadTasks()
    lastPlanConfirmKey = ''
    lastPlanConfirmRecipe = ''
    return result
  } catch (e) {
    planError.value = e instanceof EditingApiError ? e.hint : '确认方案失败，请稍后重试'
    return null
  } finally {
    planBusy.value = false
  }
}

function useManualTemplate(): EditingRecipeBody {
  const steps = manualTemplate.value?.steps?.length
    ? cloneRecipeSteps(manualTemplate.value.steps)
    : cloneRecipeSteps(MANUAL_FALLBACK_STEPS)
  const recipe: EditingRecipeBody = {recipe_version: '1.0', steps}
  recipeSteps.value = cloneRecipeSteps(steps)
  recipeName.value = '手工模板方案'
  activeRecipeId.value = ''
  planError.value = ''
  stopPlanPolling()
  return recipe
}

function queueSources(shas: string[]): void {
  pendingSources.value = Array.from(new Set(shas.filter(Boolean)))
  if (pendingSources.value.length === 1) selectedSha.value = pendingSources.value[0]
}

async function pollOnce(): Promise<void> {
  await loadTasks()
  if (selectedSha.value) await loadDerivatives()
  if (!anyActiveTask.value) stopPolling()
}

function startPolling(): void {
  if (pollTimer !== null) return
  pollTimer = setInterval(() => { void pollOnce() }, POLL_INTERVAL_MS)
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function pollingActive(): boolean {
  return pollTimer !== null
}

async function refreshAll(): Promise<void> {
  await loadCapabilities()
  if (!enabled.value) return
  await Promise.all([loadEditingModels(), loadAssets(), loadRecipes(), loadTasks(), loadDerivatives()])
  if (anyActiveTask.value) startPolling()
}

/** 仅测试用：重置单例状态（生产代码不调用） */
function resetEditingState(): void {
  stopPolling()
  stopPlanPolling()
  enabled.value = false
  capabilitiesLoaded.value = false
  tools.value = []
  recipes.value = []
  activeRecipeId.value = ''
  recipeName.value = ''
  recipeSteps.value = emptySteps()
  recipeError.value = ''
  assets.value = []
  assetTotal.value = 0
  assetPage.value = 1
  assetState.value = ''
  pendingSources.value = []
  selectedSha.value = ''
  derivatives.value = []
  derivativesTotal.value = 0
  selectedDerivativeId.value = ''
  tasks.value = []
  tasksTotal.value = 0
  activeTask.value = null
  tasksError.value = ''
  recipeError.value = ''
  assetsError.value = ''
  derivativesError.value = ''
  reviewError.value = ''
  editingModels.value = []
  modelsLoaded.value = false
  modelsBusy.value = false
  modelsError.value = ''
  manualTemplate.value = {
    recipe_version: '1.0', steps: cloneRecipeSteps(MANUAL_FALLBACK_STEPS)}
  activePlan.value = null
  planBusy.value = false
  planError.value = ''
  planRequestText.value = ''
  lastPlanConfirmKey = ''
  lastPlanConfirmRecipe = ''
}

export function useEditing() {
  return {
    enabled, capabilitiesLoaded, tools,
    recipes, activeRecipeId, recipeName, recipeSteps, recipeBusy, recipeError,
    assets, assetTotal, assetPage, assetState, assetsBusy, assetsError,
    pendingSources, selectedSha, derivatives, derivativesTotal, selectedDerivativeId,
    derivativesBusy, derivativesError,
    tasks, tasksTotal, activeTask, tasksBusy, tasksError, submitBusy, taskActionBusy,
    reviewBusy, reviewError,
    editingModels, modelsLoaded, modelsBusy, modelsError, manualTemplate,
    activePlan, planBusy, planPolling, planError, planRequestText,
    modelAvailable, modelStatusText,
    anyActiveTask,
    loadCapabilities, toolAvailable, toolReason,
    loadAssets, selectAsset, loadDerivatives,
    loadRecipes, selectRecipe, saveRecipe, recipeProblem,
    submitTask, loadTasks, openTask, cancelTaskAction, retryRunAction, reviewAction,
    queueSources, taskCounts,
    loadEditingModels, generatePlan, confirmPlanAction, pollPlanOnce,
    startPlanPolling, stopPlanPolling, applyPlanRecipe, useManualTemplate,
    startPolling, stopPolling, pollingActive, pollOnce, refreshAll, resetEditingState,
  }
}
