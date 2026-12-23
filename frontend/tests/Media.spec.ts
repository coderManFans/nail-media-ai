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
  useWorkspace().items.value = []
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
