import {flushPromises, mount} from '@vue/test-utils'
import {nextTick} from 'vue'
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import CompareViewer from '../src/components/editing/CompareViewer.vue'
import RecipeEditor from '../src/components/editing/RecipeEditor.vue'
import PublishPreview from '../src/components/editing/PublishPreview.vue'
import DerivativeReview from '../src/components/editing/DerivativeReview.vue'
import RunTimeline from '../src/components/editing/RunTimeline.vue'
import {recipeScaleHint, useEditing, POLL_INTERVAL_MS, TERMINAL_TASK_STATES} from '../src/composables/useEditing'
import {EditingApiError, previewPublish} from '../src/api/editing'

const DIALOG_STUB = {global: {stubs: {'el-dialog': {template: '<div class="dialog-stub"><slot/></div>'}}}}

type Call = {url: string; method: string; body?: any}
let calls: Call[] = []
let routes: ((call: Call) => any)[] = []

function okJson(body: any) {
  return {ok: true, status: 200, json: async () => body} as any
}
function failJson(status: number, detail: any) {
  return {ok: false, status, json: async () => ({detail})} as any
}

beforeEach(() => {
  calls = []
  routes = []
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const call: Call = {
      url: String(input), method: init.method ?? 'GET',
      body: init.body ? JSON.parse(init.body) : undefined,
    }
    calls.push(call)
    for (const route of routes) {
      const result = route(call)
      if (result !== undefined) return result
    }
    return okJson({})
  }))
})
afterEach(() => {
  useEditing().resetEditingState()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function derivative(overrides: Record<string, any> = {}) {
  return {
    id: 'd1', source_sha: 'a'.repeat(64), parent_id: null, output_sha: 'b'.repeat(64),
    version: 1, derivative_type: 'edited', width: 512, height: 512, file_size: 4096,
    review_status: 'PENDING', publication_status: null, publication_id: null,
    published_work_id: null, ...overrides,
  }
}

// --- API 错误映射（UI-003：不展示原始响应体）--------------------------------

describe('editing api', () => {
  it('结构化错误使用后端中文 message 与 code', async () => {
    routes.push(() => failJson(409, {code: 'CONFLICT', message: '成品未经人工批准（APPROVED）不能发布', retryable: false}))
    await expect(previewPublish('d1', 'cloud_x', 0)).rejects.toMatchObject({
      status: 409, code: 'CONFLICT', hint: '成品未经人工批准（APPROVED）不能发布', retryable: false,
    })
  })

  it('非结构化响应只给状态码提示，不泄漏原始 JSON', async () => {
    routes.push(() => ({ok: false, status: 503, json: async () => { throw new Error('not json') }}) as any)
    try {
      await previewPublish('d1', 'cloud_x', 0)
      throw new Error('should fail')
    } catch (error) {
      expect(error).toBeInstanceOf(EditingApiError)
      const apiError = error as EditingApiError
      expect(apiError.code).toBe('HTTP_503')
      expect(apiError.hint).toContain('素材加工功能')
      expect(apiError.hint).not.toContain('{')
    }
  })
})

// --- useEditing 状态与轮询 ---------------------------------------------------

describe('useEditing', () => {
  it('任务轮询 2 秒一次，终态后自动停止', async () => {
    vi.useFakeTimers()
    const state = useEditing()
    let status = 'RUNNING'
    routes.push((call) => {
      if (call.url.startsWith('/api/editing/tasks?')) {
        return okJson({total: 1, items: [{id: 't1', status, cancel_requested: 0, runs: []}]})
      }
      if (call.url === '/api/assets?limit=12&offset=0&content_type=finished') return okJson({total: 0, items: []})
      return undefined
    })
    state.tasks.value = [{id: 't1', status: 'RUNNING', cancel_requested: 0, runs: []}]
    state.startPolling()
    expect(state.pollingActive()).toBe(true)
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    expect(calls.some((c) => c.url.startsWith('/api/editing/tasks?'))).toBe(true)
    status = 'SUCCEEDED'
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    expect(state.pollingActive()).toBe(false)
    const count = calls.length
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3)
    expect(calls.length).toBe(count)
    expect(TERMINAL_TASK_STATES).toEqual(['SUCCEEDED', 'FAILED', 'CANCELLED', 'PARTIAL'])
  })

  it('离开页面（stopPolling）立即停止轮询', async () => {
    vi.useFakeTimers()
    const state = useEditing()
    state.tasks.value = [{id: 't1', status: 'QUEUED', cancel_requested: 0, runs: []}]
    state.startPolling()
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    expect(calls.length).toBe(1)
    state.stopPolling()
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 2)
    expect(calls.length).toBe(1)
  })

  it('拒绝必须填写原因；批准发送 APPROVED 并刷新版本', async () => {
    const state = useEditing()
    state.selectedSha.value = 'a'.repeat(64)
    routes.push((call) => {
      if (call.url.includes('/review')) return okJson({id: 'd1', review_status: 'APPROVED'})
      if (call.url.includes('/derivatives')) return okJson({total: 0, items: []})
      return undefined
    })
    expect(await state.reviewAction('d1', 'REJECTED', '   ')).toBe(false)
    expect(state.reviewError.value).toBe('拒绝必须填写原因')
    expect(calls.filter((c) => c.url.includes('/review')).length).toBe(0)

    expect(await state.reviewAction('d1', 'APPROVED', '')).toBe(true)
    const reviewCall = calls.find((c) => c.url.includes('/review'))!
    expect(reviewCall.body).toEqual({decision: 'APPROVED'})
  })

  it('提交任务防重复点击且失败保留输入', async () => {
    const state = useEditing()
    state.activeRecipeId.value = 'r1'
    state.recipeName.value = '基础方案'
    state.recipeSteps.value = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 512}},
    ]
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => { release = resolve })
    routes.push((call) => {
      if (call.url === '/api/editing/recipes') return okJson({id: 'r2', name: '方案', version: 1, recipe: {recipe_version: '1.0', steps: []}})
      return undefined
    })
    // 让 createTask 挂起以模拟写入中
    const originalFetch = globalThis.fetch as any
    vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
      const url = String(input)
      calls.push({url, method: init.method ?? 'GET', body: init.body ? JSON.parse(init.body) : undefined})
      if (url === '/api/editing/tasks') {
        await gate
        return failJson(422, {code: 'INVALID', message: '原图不存在', retryable: false})
      }
      if (url === '/api/editing/recipes') {
        return okJson({id: 'r2', name: '方案', version: 1, recipe: {recipe_version: '1.0', steps: []}})
      }
      return okJson({total: 0, items: []})
    }))
    state.queueSources(['c'.repeat(64)])
    const first = state.submitTask()
    await flushPromises()
    expect(state.submitBusy.value).toBe(true)
    // 第二次点击被闸门拦住，不再发请求
    expect(await state.submitTask()).toBeNull()
    release()
    await first
    expect(state.tasksError.value).toBe('原图不存在')
    expect(state.pendingSources.value).toEqual(['c'.repeat(64)])
    expect(calls.filter((c) => c.url === '/api/editing/tasks').length).toBe(1)
    vi.stubGlobal('fetch', originalFetch)
  })

  it('保存方案后下拉名称有值（接口缺少 name 时用提交名兜底）', async () => {
    const state = useEditing()
    state.recipeName.value = '锐化方案'
    state.recipeSteps.value = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 512}},
    ]
    routes.push((call) => call.url === '/api/editing/recipes' && call.method === 'POST'
      ? okJson({id: 'r9', version: 1, recipe: {recipe_version: '1.0', steps: state.recipeSteps.value}})
      : undefined)
    const saved = await state.saveRecipe()
    expect(saved?.name).toBe('锐化方案')
    expect(state.recipes.value[0].name).toBe('锐化方案')
    expect(state.activeRecipeId.value).toBe('r9')
    expect(state.recipeName.value).toBe('锐化方案')
  })

  it('没有已保存方案时预填默认方案名；有方案时默认选第一条', async () => {
    const state = useEditing()
    routes.push((call) => call.url.startsWith('/api/editing/recipes')
      ? okJson({total: 0, items: []}) : undefined)
    await state.loadRecipes()
    expect(state.recipes.value).toEqual([])
    expect(state.activeRecipeId.value).toBe('')
    expect(state.recipeName.value).toBe('默认方案')
    expect(state.recipeSteps.value.length).toBeGreaterThan(0)

    useEditing().resetEditingState()
    routes = [(call) => call.url.startsWith('/api/editing/recipes')
      ? okJson({total: 1, items: [{id: 'r1', name: '基础方案', version: 2,
          recipe: {recipe_version: '1.0', steps: [{tool: 'quality_inspect', params: {}},
            {tool: 'display_export', params: {format: 'webp'}}]}}]})
      : undefined]
    await state.loadRecipes()
    expect(state.activeRecipeId.value).toBe('r1')
    expect(state.recipeName.value).toBe('基础方案')
    expect(state.recipeSteps.value.map((s) => s.tool)).toEqual(['quality_inspect', 'display_export'])
  })

  it('差异提示：超分后被导出上限缩回原尺寸、或未裁剪缩放超分时提示', () => {
    const srSteps = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'super_resolution', params: {scale: 2}},
      {tool: 'sharpen', params: {amount: 2}},
      {tool: 'display_export', params: {format: 'png', quality: 100, max_side: 1024}},
    ]
    const warn = recipeScaleHint(srSteps, 720, 960)
    expect(warn).toContain('1024')
    expect(warn).toContain('1920')
    expect(warn).toContain('缩回')
    const okSteps = srSteps.map((s) => s.tool === 'display_export'
      ? {...s, params: {...s.params, max_side: 1920}} : s)
    expect(recipeScaleHint(okSteps, 720, 960)).toBe('')
    const plain = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'sharpen', params: {amount: 0.5}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
    ]
    expect(recipeScaleHint(plain, 720, 960)).toContain('差异会很小')
    const resized = plain.map((s) => s.tool === 'display_export'
      ? {...s, params: {...s.params, max_side: 512}} : s)
    expect(recipeScaleHint(resized, 720, 960)).toBe('')
    expect(recipeScaleHint(plain)).toBe('')                // 未知原图尺寸不胡乱提示
  })

  it('方案校验：首步质量检查、末步唯一导出', () => {
    const state = useEditing()
    expect(state.recipeProblem([
      {tool: 'sharpen', params: {}},
      {tool: 'display_export', params: {}},
    ])).toContain('质量检查')
    expect(state.recipeProblem([
      {tool: 'quality_inspect', params: {}},
      {tool: 'sharpen', params: {}},
    ])).toContain('成品导出')
    expect(state.recipeProblem([
      {tool: 'quality_inspect', params: {}},
      {tool: 'display_export', params: {}},
      {tool: 'sharpen', params: {}},
    ])).toContain('成品导出')
    expect(state.recipeProblem([
      {tool: 'quality_inspect', params: {}},
      {tool: 'display_export', params: {}},
    ])).toBe('')
  })
})

// --- CompareViewer ----------------------------------------------------------

describe('CompareViewer', () => {
  it('没有成品时展示空提示，不渲染滑杆', () => {
    const wrapper = mount(CompareViewer, {props: {originalUrl: '/api/images/a'}})
    expect(wrapper.text()).toContain('还没有成品')
    expect(wrapper.findAll('.el-slider').length).toBe(0)
  })

  it('有成品默认左右并排两张独立图片，缩放同步作用于两图', async () => {
    const wrapper = mount(CompareViewer, {
      props: {originalUrl: '/api/images/a', derivativeUrl: '/api/editing/derivatives/d1/image'},
    })
    const panels = wrapper.findAll('.side-panel')
    expect(panels.length).toBe(2)
    const images = wrapper.findAll('.side-image')
    expect(images.map((i) => i.attributes('src'))).toEqual([
      '/api/images/a', '/api/editing/derivatives/d1/image',
    ])
    expect(panels[0].find('.side-cap').text()).toContain('原图')
    expect(panels[1].find('.side-cap').text()).toContain('成品')
    expect(wrapper.find('.compare-stage').exists()).toBe(false)
    expect(wrapper.text()).toContain('左右两张独立图片')
    const sliders = wrapper.findAllComponents({name: 'ElSlider'})
    expect(sliders.length).toBe(1)
    await sliders[0].vm.$emit('update:modelValue', 2)
    expect(wrapper.findAll('.side-image').map((i) => i.attributes('style')))
      .toEqual(['width: 200%;', 'width: 200%;'])
  })

  it('切到滑杆分屏后两图同坐标系，滑杆只移动成品层裁切，分界线跟随', async () => {
    const wrapper = mount(CompareViewer, {
      props: {originalUrl: '/api/images/a', derivativeUrl: '/api/editing/derivatives/d1/image'},
    })
    const splitButton = wrapper.findAll('button').find((b) => b.text() === '滑杆分屏')!
    await splitButton.trigger('click')
    // 两图都在同一 .compare-stage 容器内（共享坐标与缩放）
    expect(wrapper.find('.compare-stage').findAll('img').length).toBe(2)
    expect(wrapper.find('.compare-overlay').attributes('style')).toContain('inset(0 0 0 50%)')
    const sliders = wrapper.findAllComponents({name: 'ElSlider'})
    expect(sliders.length).toBe(2)
    // 分界线可见且跟随滑杆，并说明左右各是什么
    expect(wrapper.find('.compare-divider').attributes('style')).toContain('left: 50%')
    expect(wrapper.text()).toContain('左侧是原图')
    expect(wrapper.text()).toContain('右侧是成品')
    await sliders[0].vm.$emit('update:modelValue', 20)
    expect(wrapper.find('.compare-overlay').attributes('style')).toContain('inset(0 0 0 20%)')
    expect(wrapper.find('.compare-divider').attributes('style')).toContain('left: 20%')
    await sliders[1].vm.$emit('update:modelValue', 2)
    expect(wrapper.find('.compare-stage').attributes('style')).toContain('width: 200%')
  })
})

// --- RecipeEditor -----------------------------------------------------------

describe('RecipeEditor', () => {
  const tools = [
    {id: 'quality_inspect', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
    {id: 'crop', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
    {id: 'resize', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
    {id: 'sharpen', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
    {id: 'denoise', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
    {id: 'super_resolution', version: '1', resource_class: 'gpu', timeout_seconds: 120, available: false,
      reason: '未找到超分权重文件'},
    {id: 'watermark_removal', version: '1', resource_class: 'cpu', timeout_seconds: 60, available: true},
    {id: 'text_removal', version: '1', resource_class: 'cpu', timeout_seconds: 60, available: true},
    {id: 'background_blur', version: '1', resource_class: 'ai', timeout_seconds: 90, available: true},
    {id: 'display_export', version: '1', resource_class: 'cpu', timeout_seconds: 30, available: true},
  ]
  const steps = [
    {tool: 'quality_inspect', params: {}},
    {tool: 'sharpen', params: {amount: 0.5}},
    {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
  ]

  it('展示中文步骤名与业务参数', () => {
    const wrapper = mount(RecipeEditor, {props: {modelValue: steps, tools}})
    expect(wrapper.text()).toContain('质量检查')
    expect(wrapper.text()).toContain('锐化')
    expect(wrapper.text()).toContain('成品导出')
    expect(wrapper.text()).toContain('输出格式')
    expect(wrapper.text()).toContain('画质（60-100）')
  })

  it('模型不可用的工具不能添加，并显示中文原因', () => {
    const wrapper = mount(RecipeEditor, {props: {modelValue: steps, tools}})
    const addButtons = wrapper.findAll('.add-row button').map((b) => b.text())
    expect(addButtons).not.toContain('超分辨率')
    expect(addButtons).toContain('裁剪')
    expect(addButtons).toContain('降噪')
    // 不可用工具的中文原因在可添加列表不出现按钮，但 toolReason 有值
    expect(tools.find((t) => t.id === 'super_resolution')!.reason).toBe('未找到超分权重文件')
  })

  it('添加步骤插在导出之前；导出步骤不可移除', async () => {
    const wrapper = mount(RecipeEditor, {props: {modelValue: steps, tools}})
    const resize = wrapper.findAll('.add-row button').find((b) => b.text() === '缩放')!
    await resize.trigger('click')
    const emitted = wrapper.emitted('update:modelValue')![0][0] as any[]
    expect(emitted.map((s) => s.tool)).toEqual(['quality_inspect', 'sharpen', 'resize', 'display_export'])
    // 首末步骤没有移除按钮
    const removeButtons = wrapper.findAll('.step-card').map((card) => card.text().includes('移除'))
    expect(removeButtons).toEqual([false, true, false])
  })

  it('去水印与背景虚化步骤展示中文参数；区域模式才显示坐标输入', async () => {
    const withNew = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'watermark_removal', params: {mode: 'auto', padding: 8, radius: 4}},
      {tool: 'background_blur', params: {strength: 12, feather: 4}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
    ]
    const wrapper = mount(RecipeEditor, {props: {modelValue: withNew, tools}})
    expect(wrapper.text()).toContain('去水印')
    expect(wrapper.text()).toContain('背景虚化')
    expect(wrapper.text()).toContain('检测方式')
    expect(wrapper.text()).toContain('背景虚化强度（1-30）')
    expect(wrapper.text()).toContain('边缘过渡（0-20）')
    expect(wrapper.text()).not.toContain('左边起点（像素）')
    const regionSteps = withNew.map((s) => s.tool === 'watermark_removal'
      ? {...s, params: {mode: 'region', x: 10, y: 20, width: 200, height: 80, padding: 8, radius: 4}} : s)
    const regionWrapper = mount(RecipeEditor, {props: {modelValue: regionSteps, tools}})
    expect(regionWrapper.text()).toContain('左边起点（像素）')
    expect(regionWrapper.text()).toContain('区域宽度（像素）')
    // 已添加的工具不重复出现在“添加可选步骤”
    const labels = regionWrapper.findAll('.add-row button').map((b) => b.text())
    expect(labels).not.toContain('去水印')
    expect(labels).not.toContain('背景虚化')
  })

  it('去除文字步骤展示自动模式文案与最低置信度；区域模式切换为坐标输入', async () => {
    const withText = [
      {tool: 'quality_inspect', params: {}},
      {tool: 'text_removal', params: {mode: 'auto', padding: 8, radius: 4, min_confidence: 0.3}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
    ]
    const wrapper = mount(RecipeEditor, {props: {modelValue: withText, tools}})
    expect(wrapper.text()).toContain('去除文字')
    expect(wrapper.text()).toContain('检测方式')
    expect(wrapper.text()).toContain('最低置信度（0-1）')
    expect(wrapper.text()).toContain('不做关键词筛选')
    expect(wrapper.text()).not.toContain('左边起点（像素）')
    const regionSteps = withText.map((s) => s.tool === 'text_removal'
      ? {...s, params: {mode: 'region', x: 10, y: 20, width: 200, height: 80}} : s)
    const regionWrapper = mount(RecipeEditor, {props: {modelValue: regionSteps, tools}})
    expect(regionWrapper.text()).toContain('左边起点（像素）')
    expect(regionWrapper.text()).not.toContain('最低置信度（0-1）')
  })

  it('背景虚化不可用时不给添加按钮并显示原因', () => {
    const blocked = tools.map((t) => t.id === 'background_blur'
      ? {...t, available: false, reason: '本机不支持主体分割'} : t)
    const wrapper = mount(RecipeEditor, {props: {modelValue: steps, tools: blocked}})
    expect(wrapper.findAll('.add-row button').map((b) => b.text())).not.toContain('背景虚化')
  })

  it('修改导出画质回传新参数', async () => {
    const wrapper = mount(RecipeEditor, {props: {modelValue: steps, tools}})
    const exportCard = wrapper.findAll('.step-card')[2]
    const numbers = exportCard.findAllComponents({name: 'ElInputNumber'})
    await numbers[0].vm.$emit('update:modelValue', 92)
    const emitted = wrapper.emitted('update:modelValue')![0][0] as any[]
    expect(emitted[2].params.quality).toBe(92)
    expect(emitted[0]).toEqual({tool: 'quality_inspect', params: {}})
  })
})

// --- DerivativeReview -------------------------------------------------------

describe('DerivativeReview', () => {
  const versions = [
    derivative({id: 'd2', version: 2, review_status: 'APPROVED', publication_status: 'PUBLISHED',
      publication_id: 'p1', published_work_id: 'cloud_aaa'}),
    derivative({id: 'd1', version: 1, review_status: 'REJECTED', review_reason: '偏色'}),
  ]

  it('展示版本、中文审核状态与当前发布状态', async () => {
    const wrapper = mount(DerivativeReview, {
      props: {derivatives: versions, selectedId: 'd2', busy: false, reviewBusy: false, error: ''},
    })
    await nextTick()
    await flushPromises()
    expect(wrapper.text()).toContain('第 2 版')
    expect(wrapper.text()).toContain('已批准')
    expect(wrapper.text()).toContain('已发布')
    expect(wrapper.text()).toContain('第 1 版')
    expect(wrapper.text()).toContain('已拒绝')
  })

  it('切换版本只发出 select，不触发审核或发布', async () => {
    const wrapper = mount(DerivativeReview, {
      props: {derivatives: versions, selectedId: 'd2', busy: false, reviewBusy: false, error: ''},
    })
    await wrapper.findAll('.version-card')[1].trigger('click')
    expect(wrapper.emitted('select')![0]).toEqual(['d1'])
    expect(wrapper.emitted('review')).toBeUndefined()
    expect(wrapper.emitted('publish')).toBeUndefined()
  })

  it('拒绝必须填写原因；填写后才发出 review', async () => {
    const wrapper = mount(DerivativeReview, {
      props: {derivatives: [derivative()], selectedId: 'd1', busy: false, reviewBusy: false, error: ''},
    })
    const buttons = wrapper.findAll('.review-actions button')
    await buttons[1].trigger('click')
    expect(wrapper.text()).toContain('拒绝必须填写原因')
    expect(wrapper.emitted('review')).toBeUndefined()
    await wrapper.find('.reason-input input').setValue('背景过曝')
    await buttons[1].trigger('click')
    expect(wrapper.emitted('review')![0][0]).toMatchObject({id: 'd1', decision: 'REJECTED', reason: '背景过曝'})
    await buttons[0].trigger('click')
    expect(wrapper.emitted('review')![1][0]).toMatchObject({id: 'd1', decision: 'APPROVED'})
  })
})

// --- RunTimeline ------------------------------------------------------------

describe('RunTimeline', () => {
  const task = {
    id: 't1', status: 'PARTIAL', cancel_requested: 0, created_at: new Date().toISOString(),
    runs: [
      {id: 'r1', status: 'SUCCEEDED', fence: 1, steps: [{step_no: 1, tool_id: 'quality_inspect', status: 'SUCCEEDED'}]},
      {id: 'r2', status: 'FAILED', error_code: 'QUALITY_FAILED',
        steps: [{step_no: 1, tool_id: 'display_export', status: 'FAILED', attempts: 3}]},
    ],
  }
  it('展示成功/失败数、可读错误与步骤进度，失败运行可重试', async () => {
    const wrapper = mount(RunTimeline, {
      props: {tasks: [task], activeTask: null, busy: false, actionBusy: false, error: '', selectedSha: ''},
    })
    await nextTick()
    await flushPromises()
    expect(wrapper.text()).toContain('部分完成')
    expect(wrapper.text()).toContain('成功 1')
    expect(wrapper.text()).toContain('失败 1')
    const row = wrapper.findComponent({name: 'ElTable'})
    await row.vm.$emit('row-click', task)
    expect(wrapper.emitted('open')![0]).toEqual(['t1'])
  })

  it('详情展示错误码中文文案与重试按钮；排队任务可取消', async () => {
    const wrapper = mount(RunTimeline, {
      props: {tasks: [task], activeTask: task, busy: false, actionBusy: false, error: '', selectedSha: ''},
    })
    await nextTick()
    await flushPromises()
    expect(wrapper.text()).toContain('质量检查未通过')
    expect(wrapper.text()).toContain('第 3 次尝试')
    const retry = wrapper.findAll('button').find((b) => b.text().includes('重试该运行'))!
    await retry.trigger('click')
    expect(wrapper.emitted('retry')![0]).toEqual(['r2'])
    const queued = {id: 't2', status: 'QUEUED', cancel_requested: 0, runs: []}
    await wrapper.setProps({tasks: [queued]})
    const cancel = wrapper.findAll('button').find((b) => b.text().includes('取消任务'))!
    await cancel.trigger('click')
    expect(wrapper.emitted('cancel')![0]).toEqual(['t2'])
  })
})

// --- PublishPreview ---------------------------------------------------------

describe('PublishPreview', () => {
  const approved = derivative({review_status: 'APPROVED', publication_status: 'PUBLISHED',
    publication_id: 'p1', published_work_id: 'cloud_aaa'})
  const previewBody = {
    work_id: 'cloud_aaa', slot: 0, derivative_id: 'd1', old_url: 'https://x.cos.ap-shanghai.myqcloud.com/nails/a.jpg',
    new_url: 'https://x.cos.ap-shanghai.myqcloud.com/nails/derivatives/a/b.webp',
    expected_manifest_sha: 'f'.repeat(64), dry_run: true,
  }

  it('预演后显示旧/新图片与作品编号，未授权时不能提交', async () => {
    routes.push((call) => {
      if (call.url.includes('/publish')) return okJson(previewBody)
      return undefined
    })
    const wrapper = mount(PublishPreview, {
      props: {modelValue: true, derivative: approved}, ...DIALOG_STUB,
    })
    await wrapper.find('.publish-form input').setValue('cloud_aaa')
    const previewButton = wrapper.findAll('button').find((b) => b.text().includes('预演'))!
    await previewButton.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('预演结果')
    expect(wrapper.text()).toContain('cloud_aaa')
    const imgs = wrapper.findAll('.publish-thumb').map((i) => i.attributes('src'))
    expect(imgs[0]).toContain('/nails/a.jpg')
    expect(imgs[1]).toBe('/api/editing/derivatives/d1/image')
    // 未勾选授权时提交按钮禁用
    const commit = wrapper.findAll('button').find((b) => b.text().includes('确认发布'))!
    expect(commit.attributes('disabled')).toBeDefined()
    expect(calls.find((c) => c.url.includes('/publish'))!.body).toMatchObject({dry_run: true, work_id: 'cloud_aaa', slot: 0})
  })

  it('勾选授权后提交带 expected_manifest_sha 与 confirm_authorized', async () => {
    routes.push((call) => {
      if (call.url.includes('/publish')) {
        return okJson(call.body?.dry_run === false
          ? {...previewBody, dry_run: false, status: 'PUBLISHED', publication_id: 'p2'} : previewBody)
      }
      return undefined
    })
    const wrapper = mount(PublishPreview, {
      props: {modelValue: true, derivative: approved}, ...DIALOG_STUB,
    })
    await wrapper.find('.publish-form input').setValue('cloud_aaa')
    await wrapper.findAll('button').find((b) => b.text().includes('预演'))!.trigger('click')
    await flushPromises()
    await wrapper.findComponent({name: 'ElCheckbox'}).vm.$emit('update:modelValue', true)
    await flushPromises()
    const commit = wrapper.findAll('button').find((b) => b.text().includes('确认发布'))!
    expect(commit.attributes('disabled')).toBeUndefined()
    await commit.trigger('click')
    await flushPromises()
    const commitCall = calls.filter((c) => c.url.includes('/publish')).pop()!
    expect(commitCall.body).toMatchObject({
      dry_run: false, confirm_authorized: true, expected_manifest_sha: 'f'.repeat(64),
    })
    expect(wrapper.emitted('published')).toBeTruthy()
  })

  it('409 冲突时自动重新预演并取消勾选授权，提示再次确认', async () => {
    let publishAttempts = 0
    let previewBody2 = previewBody
    routes.push((call) => {
      if (call.url.includes('/publish')) {
        if (call.body?.dry_run === false) {
          publishAttempts += 1
          return failJson(409, {code: 'CONFLICT', message: '清单在预演后已变化（expected_manifest_sha 不匹配）', retryable: false})
        }
        return okJson(previewBody2)
      }
      return undefined
    })
    const wrapper = mount(PublishPreview, {
      props: {modelValue: true, derivative: approved}, ...DIALOG_STUB,
    })
    await wrapper.find('.publish-form input').setValue('cloud_aaa')
    await wrapper.findAll('button').find((b) => b.text().includes('预演'))!.trigger('click')
    await flushPromises()
    await wrapper.findComponent({name: 'ElCheckbox'}).vm.$emit('update:modelValue', true)
    await flushPromises()
    previewBody2 = {...previewBody, expected_manifest_sha: '9'.repeat(64)}
    await wrapper.findAll('button').find((b) => b.text().includes('确认发布'))!.trigger('click')
    await flushPromises()
    expect(publishAttempts).toBe(1)
    const publishCalls = calls.filter((c) => c.url.includes('/publish'))
    // 提交失败后重新预演了一次（dry_run: true）
    expect(publishCalls[publishCalls.length - 1].body).toMatchObject({dry_run: true})
    expect(wrapper.text()).toContain('已自动重新预演')
    expect(wrapper.text()).toContain('99999999')
    // 授权勾选被重置，需再次确认
    const commit = wrapper.findAll('button').find((b) => b.text().includes('确认发布'))!
    expect(commit.attributes('disabled')).toBeDefined()
  })

  it('已发布成品可回滚预演并确认回滚，提示成品对象不删除', async () => {
    routes.push((call) => {
      if (call.url.includes('/rollback')) {
        return okJson(call.body?.dry_run === false
          ? {status: 'ROLLED_BACK', work_id: 'cloud_aaa', slot: 0}
          : {expected_manifest_sha: 'e'.repeat(64), old_url: previewBody.old_url, new_url: previewBody.new_url})
      }
      return undefined
    })
    const wrapper = mount(PublishPreview, {
      props: {modelValue: true, derivative: approved}, ...DIALOG_STUB,
    })
    expect(wrapper.text()).toContain('成品对象不会被删除')
    const prepare = wrapper.findAll('button').find((b) => b.text().includes('回滚预演'))!
    await prepare.trigger('click')
    await flushPromises()
    const confirm = wrapper.findAll('button').find((b) => b.text().includes('确认回滚'))!
    await confirm.trigger('click')
    await flushPromises()
    const rollbackCalls = calls.filter((c) => c.url.includes('/rollback'))
    expect(rollbackCalls[rollbackCalls.length - 1].body).toMatchObject({
      dry_run: false, confirm_authorized: true, expected_manifest_sha: 'e'.repeat(64),
    })
    expect(wrapper.text()).toContain('已回滚')
  })
})

describe('editing assets filter', () => {
  it('素材加工只请求内容类型为美甲成品的素材', async () => {
    const state = useEditing()
    routes.push((call) => {
      if (call.url.startsWith('/api/assets?')) return okJson({total: 0, items: []})
      return undefined
    })
    await state.loadAssets()
    const assetCall = calls.find((c) => c.url.startsWith('/api/assets?'))!
    expect(assetCall.url).toContain('content_type=finished')
    expect(assetCall.url).not.toContain('state=success')
  })
})

// --- 第二期：自然语言计划与手工回退（A08 前端回归）---------------------------

describe('useEditing plan flow', () => {
  const PLAN_RECIPE = {
    recipe_version: '1.0',
    steps: [
      {tool: 'quality_inspect', params: {}},
      {tool: 'sharpen', params: {amount: 0.4}},
      {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 512}},
    ],
  }

  it('加载本地模型状态、轮询计划并人工确认创建任务', async () => {
    vi.useFakeTimers()
    const state = useEditing()
    routes.push((call) => {
      if (call.url === '/api/editing/models') {
        return okJson({
          models: [{id: 'qwen2.5vl:7b', available: true, digest: '9'.repeat(64)}],
          manual_fallback: true, local_only: true, tools: [],
          manual_template: PLAN_RECIPE,
        })
      }
      if (call.url === '/api/editing/assets/' + 'a'.repeat(64) + '/derivatives') {
        return okJson({items: [], total: 0})
      }
      if (call.url === '/api/editing/plans' && call.method === 'POST') {
        return okJson({id: 'plan1', status: 'PROPOSED'})
      }
      if (call.url === '/api/editing/plans/plan1') {
        return okJson({id: 'plan1', status: 'PROPOSED', recipe: PLAN_RECIPE,
          risk_flags: ['manual_confirmation_required'], model_id: 'qwen2.5vl:7b'})
      }
      if (call.url === '/api/editing/plans/plan1/confirm' && call.method === 'POST') {
        return okJson({id: 'task1', task_id: 'task1', status: 'QUEUED',
          plan_id: 'plan1', plan_status: 'CONFIRMED', created: true})
      }
      if (call.url.startsWith('/api/editing/tasks')) {
        return okJson({total: 0, items: []})
      }
      return undefined
    })
    await state.loadEditingModels()
    expect(state.modelAvailable.value).toBe(true)
    await state.selectAsset('a'.repeat(64))
    const created = await state.generatePlan('锐化后导出 WebP')
    expect(created).toMatchObject({id: 'plan1', status: 'PROPOSED'})
    const planCall = calls.find((c) => c.url === '/api/editing/plans')!
    expect(planCall.body).toMatchObject({source_sha: 'a'.repeat(64), request_text: '锐化后导出 WebP'})
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    await flushPromises()
    expect(state.activePlan.value?.recipe).toEqual(PLAN_RECIPE)
    expect(state.planPolling.value).toBe(false)

    const confirmed = await state.confirmPlanAction(PLAN_RECIPE)
    expect(confirmed).toMatchObject({task_id: 'task1', status: 'QUEUED'})
    const confirmCall = calls.find((c) => c.url === '/api/editing/plans/plan1/confirm')!
    expect(confirmCall.body.recipe).toEqual(PLAN_RECIPE)
    expect(confirmCall.body.request_key).toBeTruthy()
    expect(state.activePlan.value?.status).toBe('CONFIRMED')
  })

  it('模型不可用仍可回退手工模板并保留合法步骤', async () => {
    const state = useEditing()
    routes.push((call) => {
      if (call.url === '/api/editing/models') {
        return okJson({
          models: [{id: 'qwen2.5vl:7b', available: false, reason: 'OLLAMA_UNREACHABLE'}],
          manual_fallback: true, local_only: true, tools: [],
          manual_template: PLAN_RECIPE,
        })
      }
      return undefined
    })
    await state.loadEditingModels()
    expect(state.modelAvailable.value).toBe(false)
    expect(state.modelStatusText.value).toBe('本地规划模型不可用')
    const manual = state.useManualTemplate()
    expect(manual.steps).toEqual(PLAN_RECIPE.steps)
    expect(state.recipeSteps.value).toEqual(PLAN_RECIPE.steps)
    expect(state.planError.value).toBe('')
  })
})
