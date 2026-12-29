import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import ReviewQueue from '../src/components/recognition/ReviewQueue.vue'

const queueItem = {
  run_id: 'run-1', image_sha: 'd'.repeat(64), status: 'review', status_label: '需人工审核',
  strategy_version: 'v3:abc', model: 'qwen2.5vl:7b', created: 1766000000,
  shape: '未知', length: '未知', ratio: null, visible_nails: 2,
  shape_evidence: '遮挡', length_evidence: '', review_reasons: [{code: 'SHAPE_UNCERTAIN', label: '甲型证据不足'}],
  issues: [{code: 'UNKNOWN_LENGTH_WITHOUT_REASON', label: '甲长未知但未说明原因'}], error: null,
}

function mockFetch(items: any[], onPost?: (body: any) => void, writesEnabled = true) {
  const fetchMock = vi.fn(async (input: any, init?: any) => {
    if (String(input).includes('/recognition/skill')) {
      return {ok: true, json: async () => ({ready: true, writes_enabled: writesEnabled}), text: async () => '{}'} as any
    }
    if (init?.method === 'POST') {
      onPost?.(JSON.parse(init.body as string))
      return {ok: true, json: async () => ({run_id: 'run-1', decision: 'corrected'}), text: async () => '{}'} as any
    }
    return {ok: true, json: async () => ({total: items.length, items}), text: async () => '{}'} as any
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('ReviewQueue', () => {
  it('explains how to enable writes instead of failing with 403 later', async () => {
    mockFetch([queueItem], undefined, false)
    const wrapper = mount(ReviewQueue)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('识别写操作未开启')
    expect(text).toContain('NAIL_MEDIA_ENABLE_WRITES=1')
    expect(wrapper.findAll('.el-button').some((b) => b.text() === '复核' && b.attributes('disabled') !== undefined))
      .toBe(true)
  })

  it('lists 未知 results with readable reasons and no raw codes', async () => {
    mockFetch([queueItem])
    const wrapper = mount(ReviewQueue)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('待复核结果')
    expect(text).toContain('需人工审核')
    expect(text).toContain('甲型证据不足')
    expect(text).toContain('甲长未知但未说明原因')
    expect(text).not.toContain('SHAPE_UNCERTAIN')
  })

  it('submits a manual correction with the selected enums', async () => {
    let posted: any = null
    mockFetch([queueItem], (body) => { posted = body })
    const wrapper = mount(ReviewQueue)
    await flushPromises()
    await (wrapper.vm as any).open(queueItem)
    await flushPromises()
    const component = wrapper.vm as any
    component.shape = '方圆甲'
    component.length = '中长甲'
    component.note = '按可见部分判定'
    await component.submit()
    await flushPromises()
    expect(posted).toEqual({decision: 'corrected', nail_shape: '方圆甲', nail_length: '中长甲', note: '按可见部分判定'})
  })

  it('rejects a corrected review that keeps unknown classes', async () => {
    let posted: any = null
    mockFetch([queueItem], (body) => { posted = body })
    const wrapper = mount(ReviewQueue)
    await flushPromises()
    await (wrapper.vm as any).open(queueItem)
    await (wrapper.vm as any).submit()
    await flushPromises()
    expect(posted).toBeNull()
  })

  it('shows an empty state when nothing needs review', async () => {
    mockFetch([])
    const wrapper = mount(ReviewQueue)
    await flushPromises()
    expect(wrapper.text()).toContain('没有待复核结果')
  })
})
