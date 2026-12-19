import {config, flushPromises, mount} from '@vue/test-utils'
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import RecognitionPanel from '../src/components/recognition/RecognitionPanel.vue'

config.global.renderStubDefaultSlot = true

const SHA = 'c'.repeat(64)
const skillOk = {ready: true, writes_enabled: true, name: 'nail-image-recognition', version: '0.1.0', hash: 'a'.repeat(64),
  files: 18, assets: [{label: '方甲', approved: false}, {label: '圆甲', approved: false}]}
const runReview = {
  run_id: 'run-1', image_sha: SHA, status: 'review', status_label: '需人工审核',
  strategy_version: 'v3:abc', model: 'qwen2.5vl:7b', created: 1700000000,
  shape: '方圆甲', length: '中长甲', ratio: 0.35, visible_nails: 1,
  shape_evidence: '前缘平直、两角圆润', length_evidence: '游离缘约为甲床一半',
  review_reasons: [{code: 'SINGLE_NAIL', label: '仅见单指，需人工确认'}],
  issues: [{code: 'SINGLE_NAIL_NOT_MARKED', label: '仅见单指但未标记审核'}],
  error: null,
}

function mockFetch(handlers: Record<string, () => any>) {
  const spy = vi.fn(async (input: any) => {
    const url = String(input)
    const key = Object.keys(handlers).find((path) => url.includes(path))
    if (!key) throw new Error('unexpected request ' + url)
    const body = handlers[key]()
    return {ok: true, json: async () => body, text: async () => JSON.stringify(body)} as any
  })
  vi.stubGlobal('fetch', spy)
  return spy
}

beforeEach(() => config.global.renderStubDefaultSlot = true)
afterEach(() => vi.unstubAllGlobals())

describe('RecognitionPanel', () => {
  it('shows skill status and empty history before any run', async () => {
    mockFetch({'/recognition/skill': () => skillOk, '/recognition/runs': () => ({items: []})})
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    expect(wrapper.text()).toContain('识别资源就绪 v0.1.0')
    expect(wrapper.text()).toContain('尚未运行')
    expect(wrapper.text()).toContain('暂无识别记录')
  })

  it('renders structured fields with readable labels and no raw JSON', async () => {
    mockFetch({'/recognition/skill': () => skillOk,
      '/recognition/runs': () => ({items: [runReview]})})
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('方圆甲')
    expect(text).toContain('中长甲')
    expect(text).toContain('仅见单指，需人工确认')
    expect(text).toContain('仅见单指但未标记审核')
    expect(text).toContain('0.35')
    expect(text).not.toContain('{"run_id"')
    expect(text).not.toContain('SINGLE_NAIL_NOT_MARKED')
  })

  it('does not leak raw response bodies into the UI', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: false, status: 404, text: async () => '{"detail":"Not Found"}', json: async () => ({}),
    }) as any))
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('识别资源不可用')
    expect(text).toContain('HTTP 404')
    expect(text).not.toContain('{"detail"')
  })

  it('explains how to enable writes instead of failing with 403 later', async () => {
    mockFetch({'/recognition/skill': () => ({...skillOk, writes_enabled: false}),
      '/recognition/runs': () => ({items: []})})
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    expect(wrapper.text()).toContain('识别写操作未开启')
    expect(wrapper.text()).toContain('NAIL_MEDIA_ENABLE_WRITES=1')
    const button = wrapper.find('button')
    expect(button.attributes('disabled')).toBeDefined()
  })

  it('warns when the skill package is unavailable', async () => {
    mockFetch({'/recognition/skill': () => ({ready: false, code: 'MISSING_MANIFEST', detail: '缺清单'}),
      '/recognition/runs': () => ({items: []})})
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    expect(wrapper.text()).toContain('识别资源不可用')
    expect(wrapper.text()).toContain('缺清单')
  })

  it('asks for an asset when no sha is given', async () => {
    mockFetch({'/recognition/skill': () => skillOk})
    const wrapper = mount(RecognitionPanel, {props: {imageSha: ''}})
    await flushPromises()
    expect(wrapper.text()).toContain('请选择素材后运行识别')
  })

  it('shows an actionable error when the run request fails', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: any, init?: any) => {
      if (String(input).includes('/recognition/skill')) {
        return {ok: true, json: async () => skillOk, text: async () => '{}'} as any
      }
      if (init?.method === 'POST') {
        return {ok: false, status: 503, text: async () => '识别链路不可用'} as any
      }
      return {ok: true, json: async () => ({items: []}), text: async () => '{}'} as any
    }))
    const wrapper = mount(RecognitionPanel, {props: {imageSha: SHA}})
    await flushPromises()
    await (wrapper.vm as any).run()
    await flushPromises()
    expect(wrapper.text()).toContain('识别失败')
    expect(wrapper.text()).toContain('本地模型服务')
    expect(wrapper.text()).not.toContain('识别链路不可用')
  })
})
