import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import ContentTypeReview from '../src/components/recognition/ContentTypeReview.vue'

const item = {
  image_sha: 'a'.repeat(64), width: 100, height: 100, status: 'success',
  content_type: 'finished', content_type_original: '', content_type_source: 'process_verification',
  has_face: false, has_face_source: 'vision', text: '这里整手需要全部刷上封层', text_source: 'vision',
  description: '正在涂抹甲油', visual_evidence: '手指上有刷子', review_reasons: ['content_type_process_evidence'],
  need_review: true, recommendation_eligible: false, qualified: false, needs_content_type_review: true,
}
const calls: {url: string; method: string; body?: any}[] = []

function mockFetch() {
  calls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    calls.push({url, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : undefined})
    const body = url.includes('/content-type-review/queue')
      ? {total: 1, items: [item], stats: {total: 3, counts: {finished: 1, process: 1, product: 0, unrelated: 0, unknown: 1}, has_face: 1, qualified: 0, manual: 0, pending_review: 1, auto_corrected: 2}}
      : url.includes('/recognition/skill') ? {writes_enabled: true}
      : url.includes('/content-type-review/') ? {image_sha: item.image_sha, content_type: 'process', has_face: false, qualified: false, status: 'manual'}
      : {}
    return {ok: true, json: async () => body} as any
  }))
}

afterEach(() => vi.unstubAllGlobals())

describe('ContentTypeReview 内容类型复核', () => {
  it('展示识别依据（含图片文字/是否有人脸）与合格规则', async () => {
    mockFetch()
    const wrapper = mount(ContentTypeReview)
    await flushPromises()
    expect(wrapper.text()).toContain('合格图片 = 内容类型「美甲成品」且未检出人脸')
    expect(wrapper.text()).toContain('已自动纠偏 2 条')
    expect(wrapper.text()).toContain('图片文字：这里整手需要全部刷上封层')
    expect(wrapper.text()).toContain('素材描述：正在涂抹甲油')
    expect(wrapper.text()).toContain('无人脸')
    expect(wrapper.text()).toContain('不合格')
    wrapper.unmount()
  })

  it('提交人工复核发送内容类型与是否有人脸', async () => {
    mockFetch()
    const wrapper = mount(ContentTypeReview)
    await flushPromises()
    const button = wrapper.findAll('button').find(b => b.text() === '复核')!
    await button.trigger('click')
    await flushPromises()
    const submit = Array.from(document.querySelectorAll('button'))
      .find(b => (b.textContent || '').includes('提交复核')) as HTMLButtonElement
    expect(submit).toBeTruthy()
    submit.click()
    await flushPromises()
    const call = calls.find(c => c.url.includes('/review') && c.method === 'POST')!
    expect(call.body.content_type).toBe('finished')
    expect(call.body.has_face).toBe(false)
    wrapper.unmount()
  })
})
