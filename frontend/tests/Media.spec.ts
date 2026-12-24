import {enableAutoUnmount, flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import Media from '../src/views/Media.vue'
import {useWorkspace} from '../src/composables/useWorkspace'

const SHA = 'd4'.repeat(32)

function seed(overrides: Record<string, unknown> = {}) {
  const workspace = useWorkspace()
  workspace.page.value = '素材管理'
  workspace.items.value = [{
    image_sha: SHA, status: 'success', collected_at: 1766000000,
    tags: {description: '一只手，裸粉色猫眼，指尖有碎钻', colors: ['裸粉色'], styles: ['猫眼']},
    ...overrides,
  }] as any
  workspace.total.value = 1
}

// 每个用例结束后卸载组件：useWorkspace 是模块级单例，
// 残留的挂载实例会在下一个用例改数据时重新渲染，触发 element-plus 内部报错。
enableAutoUnmount(afterEach)

afterEach(() => {
  const workspace = useWorkspace()
  workspace.items.value = []
  workspace.mediaScope.value = 'assets'
  workspace.approvedItems.value = []
  workspace.approvedTotal.value = 0
  workspace.approvedError.value = ''
  workspace.pendingTags.value = 0
  workspace.tagBusy.value = false
  workspace.viewMode.value = 'list'
  try { localStorage.removeItem('nail-media:media-view') } catch { /* jsdom 可用 */ }
  vi.unstubAllGlobals()
})

describe('Media gallery cards', () => {
  it('keeps only the image and colour/style tags on the card', async () => {
    seed()
    const wrapper = mount(Media)
    await flushPromises()          // 表格行是异步渲染的，同步取 text 会拿到空表体
    const text = wrapper.text()
    expect(text).toContain('裸粉色')
    expect(text).toContain('猫眼')
    // 采集时间/描述/状态只在素材详情里展示（负责人要求）
    expect(text).not.toContain('最近采集')
    expect(text).not.toContain('裸粉色猫眼，指尖有碎钻')
    expect(text).not.toContain('成功')
  })

  it('explains why a card has no tags instead of a generic placeholder', async () => {
    const textOf = async (overrides: Record<string, unknown> = {}) => {
      seed(overrides)
      const wrapper = mount(Media)
      await flushPromises()
      const text = wrapper.text()
      wrapper.unmount()
      return text
    }
    expect(await textOf({tags: {}})).toContain('无颜色/款式信息')
    expect(await textOf({tags: {}, status: 'pending'})).toContain('待打标签')
    expect(await textOf({tags: {}, status: 'review'})).toContain('待人工复核')
    expect(await textOf({tags: {}, status: 'failed'})).toContain('打标失败')

    const text = await textOf()
    expect(text).not.toContain(SHA.slice(0, 12))
  })
})

describe('run status wording', () => {
  it('never shows the design-visibility label for a run result', async () => {
    const {runStatus} = await import('../src/labels')
    expect(runStatus('partial')).toBe('部分成功（有素材失败）')
    expect(runStatus('partial')).not.toBe('部分可见')
    expect(runStatus('success')).toBe('执行成功')
    expect(runStatus('empty_or_filtered')).toBe('没有新增素材')
    expect(runStatus('ended')).toBe('已结束（结果见采集历史）')
  })

  it('summarises how many images failed while others were saved', async () => {
    const {diagnosticSummary} = await import('../src/labels')
    expect(diagnosticSummary({errors: [{failure_code: 'image_invalid'}, {failure_code: 'image_invalid'}],
                              inserted: 17})).toBe('2 张未能入库，其余 17 张已入库')
    expect(diagnosticSummary({errors: [], inserted: 3})).toBe('')
  })
})

describe('image text search', () => {
  it('offers a separate box for the words printed on images', async () => {
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: any) => {
      calls.push(String(input))
      return {ok: true, json: async () => ({total: 0, items: []}), text: async () => '{}'} as any
    }))
    const {useWorkspace} = await import('../src/composables/useWorkspace')
    const workspace = useWorkspace()
    workspace.q.value = ''
    workspace.imageText.value = '圣诞 姜饼人'
    await workspace.search()
    expect(calls.at(-1)).toContain('text=%E5%9C%A3%E8%AF%9E')
    expect(calls.at(-1)).toContain('text=')            // 图上文字走 text，不走 q
    vi.unstubAllGlobals()
  })

  it('puts both free-text boxes after the structured filters', () => {
    seed()
    useWorkspace().page.value = '素材搜索'
    const html = mount(Media).html()
    const at = (needle: string) => html.indexOf(needle)
    // 结构化条件（颜色/款式/甲型/包含未审核）在前，两个自由文本在后，搜索按钮最后
    for (const first of ['颜色', '款式', '甲型']) {
      expect(at(first)).toBeGreaterThanOrEqual(0)
      expect(at(first)).toBeLessThan(at('画面描述'))
    }
    expect(at('画面描述')).toBeLessThan(at('图片文字'))
    // 包含未审核是布尔开关，放最后、紧贴搜索按钮
    expect(at('图片文字')).toBeLessThan(at('包含未审核'))
    expect(at('包含未审核')).toBeLessThan(at('搜索'))
  })

  it('calls the match score 相关性 rather than a bare 得分', () => {
    seed({score: 0.912})
    useWorkspace().page.value = '素材搜索'
    const text = mount(Media).text()
    expect(text).toContain('相关性 0.912')
    expect(text).not.toContain('得分')
  })

  it('keeps the two boxes independent', async () => {
    const {useWorkspace} = await import('../src/composables/useWorkspace')
    const workspace = useWorkspace()
    workspace.q.value = '裸粉色猫眼'
    workspace.imageText.value = '圣诞'
    expect(workspace.q.value).toBe('裸粉色猫眼')
    expect(workspace.imageText.value).toBe('圣诞')
    workspace.q.value = ''
    workspace.imageText.value = ''
  })
})

describe('material list approved derivatives view', () => {
  const derivative = {
    id: 'd1', source_sha: SHA, parent_id: null, output_sha: 'e'.repeat(64), version: 2,
    derivative_type: 'edited', width: 768, height: 1024, file_size: 123456,
    review_status: 'APPROVED', reviewed_at: '2026-12-23T12:30:24+00:00',
    recipe_name: '素材列表测试方案', publication_status: null,
  }

  it('filters to approved derivatives and opens the compare dialog', async () => {
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: any) => {
      const url = String(input)
      calls.push(url)
      if (url.includes('/editing/capabilities')) {
        return {ok: true, json: async () => ({enabled: true, tools: []}), text: async () => '{}'} as any
      }
      if (url.includes('/editing/derivatives?')) {
        return {ok: true, json: async () => ({total: 1, limit: 24, offset: 0, items: [derivative]}),
                text: async () => '{}'} as any
      }
      return {ok: true, json: async () => ({total: 0, items: []}), text: async () => '{}'} as any
    }))
    seed()
    const workspace = useWorkspace()
    workspace.mediaScope.value = 'derivatives'
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    await workspace.load()
    await flushPromises()
    const derivativeCall = calls.find((c) => c.includes('/editing/derivatives?'))
    expect(derivativeCall).toBeTruthy()
    expect(derivativeCall).toContain('review_status=APPROVED')
    const text = wrapper.text()
    expect(text).toContain('加工成品')
    expect(text).toContain('第 2 版 · 精修')
    expect(text).toContain('素材列表测试方案')
    expect(text).toContain('768 × 1024')
    expect(text).toContain('已通过')
    expect(text).toContain('未发布')
    // 加工成品视图隐藏原始素材的云端批量操作
    expect(text).not.toContain('批量上传选中')

    const compareButton = wrapper.findAll('button').find((b) => b.text().trim() === '对比')
    expect(compareButton).toBeTruthy()
    await compareButton!.trigger('click')
    await flushPromises()
    const viewer = wrapper.findComponent({name: 'CompareViewer'})
    expect(viewer.exists()).toBe(true)
    expect(viewer.props('originalUrl')).toBe('/api/images/' + SHA)
    expect(viewer.props('derivativeUrl')).toBe('/api/editing/derivatives/d1/image')
  })

  it('shows an actionable Chinese error when approved listing is unavailable', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: any) => {
      const url = String(input)
      if (url.includes('/editing/capabilities')) {
        return {ok: true, json: async () => ({enabled: true, tools: []}), text: async () => '{}'} as any
      }
      return {ok: false, status: 503, json: async () => ({}), text: async () => '{"detail":{"code":"FEATURE_DISABLED"}}'} as any
    }))
    seed()
    const workspace = useWorkspace()
    workspace.mediaScope.value = 'derivatives'
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    await workspace.load()
    await flushPromises()
    expect(wrapper.text()).toContain('加工成品加载失败')
    expect(wrapper.text()).toContain('素材加工功能')
    // 不把原始响应体/JSON 暴露到界面
    expect(wrapper.text()).not.toContain('FEATURE_DISABLED')
  })

  it('hides the derivative scope selector when the editing feature is disabled', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true, json: async () => ({enabled: false, tools: []}), text: async () => '{}',
    }) as any))
    seed()
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    expect(wrapper.html()).not.toContain('加工成品（已通过）')
    // 仍停留在原始素材列表视图
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(true)
    expect(useWorkspace().mediaScope.value).toBe('assets')
  })
})

describe('material list cloud ops dialog', () => {
  function stubAll(cloudCalls: string[]) {
    vi.stubGlobal('fetch', vi.fn(async (input: any) => {
      const url = String(input)
      cloudCalls.push(url)
      if (url.includes('/editing/capabilities')) {
        return {ok: true, json: async () => ({enabled: false, tools: []}), text: async () => '{}'} as any
      }
      if (url.includes('/cloud/status')) {
        return {ok: true, json: async () => ({configured: true, eligible_count: 12, required_env: []}), text: async () => '{}'} as any
      }
      if (url.includes('/cloud/deleted-marks')) {
        return {ok: true, json: async () => ({configured: true, marks_count: 0, deleted_shas: [], pending_count: 0, pending: []}), text: async () => '{}'} as any
      }
      return {ok: true, json: async () => ({total: 0, items: []}), text: async () => '{}'} as any
    }))
  }

  it('opens cloud operations dialog from toolbar button instead of inline panel', async () => {
    const calls: string[] = []
    stubAll(calls)
    seed()
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    // 列表视图下不再把云端上传/删除大面板铺在列表下方
    expect(wrapper.find('.cloud-upload').exists()).toBe(false)
    // 弹框默认关闭时不加载云端状态
    expect(calls.some((c) => c.includes('/cloud/'))).toBe(false)

    const trigger = wrapper.findAll('button').find((b) => b.text().trim() === '云端操作')
    expect(trigger).toBeTruthy()
    expect(trigger!.element.closest('.toolbar-actions')).toBeTruthy()
    await trigger!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cloud-upload').exists()).toBe(true)
    expect(wrapper.text()).toContain('云端上传（合格美甲图 → 微信云存储）')
    expect(calls.some((c) => c.includes('/cloud/status'))).toBe(true)
  })

  it('keeps cloud operations out of the card view body and reachable via the dialog', async () => {
    stubAll([])
    seed()
    useWorkspace().viewMode.value = 'cards'
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    expect(wrapper.find('.gallery').exists()).toBe(true)
    expect(wrapper.find('.cloud-upload').exists()).toBe(false)
    const trigger = wrapper.findAll('button').find((b) => b.text().trim() === '云端操作')
    expect(trigger).toBeTruthy()
    await trigger!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cloud-upload').exists()).toBe(true)
  })
})

describe('material list view mode toggle', () => {
  it('shows only the table in list mode and only cards after switching', async () => {
    seed()
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(true)
    expect(wrapper.find('.gallery').exists()).toBe(false)

    const toggle = wrapper.findAll('button').find((b) => b.text().trim() === '切换为卡片视图')
    expect(toggle).toBeTruthy()
    await toggle!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.gallery').exists()).toBe(true)
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(false)
    expect(wrapper.text()).toContain('裸粉色')
    // 卡片模式不显示依赖勾选的云端批量操作条
    expect(wrapper.text()).not.toContain('批量上传选中')

    const back = wrapper.findAll('button').find((b) => b.text().trim() === '切换为列表视图')
    expect(back).toBeTruthy()
    await back!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(true)
    expect(wrapper.find('.gallery').exists()).toBe(false)
    expect(useWorkspace().viewMode.value).toBe('list')
  })

  it('keeps the view toggle on the right side of the toolbar and pending backfill outside filters', async () => {
    seed()
    const workspace = useWorkspace()
    workspace.pendingTags.value = 3
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    const toolbar = wrapper.find('.media-toolbar')
    expect(toolbar.exists()).toBe(true)
    // 视图切换按钮归入右侧操作区，不再夹在筛选控件中间
    expect(toolbar.find('.toolbar-actions').text()).toContain('切换为卡片视图')
    expect(toolbar.find('.toolbar-filters').text()).not.toContain('切换为')
    // 待补打提示与「现在补打」按钮移到工具栏之外，不再单独挤出一行
    expect(toolbar.text()).not.toContain('现在补打')
    const notice = wrapper.find('.pending-notice')
    expect(notice.exists()).toBe(true)
    expect(notice.text()).toContain('还有 3 张未打标签')
    expect(notice.text()).toContain('现在补打')
  })

  it('switches approved derivatives between table and cards and opens compare from card', async () => {
    const derivative = {
      id: 'd1', source_sha: SHA, parent_id: null, output_sha: 'e'.repeat(64), version: 2,
      derivative_type: 'edited', width: 768, height: 1024, file_size: 123456,
      review_status: 'APPROVED', reviewed_at: '2026-12-23T12:30:24+00:00',
      recipe_name: '素材列表测试方案', publication_status: null,
    }
    vi.stubGlobal('fetch', vi.fn(async (input: any) => {
      const url = String(input)
      if (url.includes('/editing/capabilities')) {
        return {ok: true, json: async () => ({enabled: true, tools: []}), text: async () => '{}'} as any
      }
      if (url.includes('/editing/derivatives?')) {
        return {ok: true, json: async () => ({total: 1, limit: 24, offset: 0, items: [derivative]}),
                text: async () => '{}'} as any
      }
      return {ok: true, json: async () => ({total: 0, items: []}), text: async () => '{}'} as any
    }))
    seed()
    const workspace = useWorkspace()
    workspace.mediaScope.value = 'derivatives'
    const wrapper = mount(Media, {global: {stubs: {teleport: true}}})
    await flushPromises()
    await workspace.load()
    await flushPromises()
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(true)
    expect(wrapper.find('.gallery').exists()).toBe(false)

    await wrapper.findAll('button').find((b) => b.text().trim() === '切换为卡片视图')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cloud-table-wrap').exists()).toBe(false)
    const gallery = wrapper.find('.gallery')
    expect(gallery.exists()).toBe(true)
    expect(gallery.text()).toContain('第 2 版 · 精修')
    expect(gallery.text()).toContain('素材列表测试方案')
    expect(gallery.text()).toContain('已批准')

    await gallery.find('article').trigger('click')
    await flushPromises()
    const viewer = wrapper.findComponent({name: 'CompareViewer'})
    expect(viewer.exists()).toBe(true)
    expect(viewer.props('derivativeUrl')).toBe('/api/editing/derivatives/d1/image')
  })
})
