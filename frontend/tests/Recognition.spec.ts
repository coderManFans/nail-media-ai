import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import Recognition from '../src/views/Recognition.vue'

const SHA_A = 'a1'.repeat(32)
const SHA_B = 'b2'.repeat(32)
const skillOk = {ready: true, writes_enabled: true, name: 'nail-image-recognition',
  version: '0.1.0', hash: 'h', files: 18, assets: []}

// 子页面各自有网络请求，这里只验证容器与选择器，子页面用 stub。
const MOUNT = {global: {stubs: {RecognitionPanel: true, ReviewQueue: true, NailPartReview: true,
  GeneralReview: true}}}

function mockFetch() {
  vi.stubGlobal('fetch', vi.fn(async (input: any) => {
    const url = String(input)
    if (url.includes('/api/assets')) {
      return {ok: true, json: async () => ({total: 191, items: [
        {image_sha: SHA_A, collected_at: 1766000000, width: 1080, height: 1920, status: 'success',
         tags: {content_type: 'finished', nail_shape: '方圆甲', nail_length: '中长甲', nail_part: 'hand'}},
        {image_sha: SHA_B, collected_at: null, width: 720, height: 960, status: 'manual',
         tags: {content_type: 'process', nail_shape: '未知', nail_length: '未知', nail_part: 'foot'}},
      ]}), text: async () => '{}'} as any
    }
    if (url.includes('/recognition/skill')) return {ok: true, json: async () => skillOk, text: async () => '{}'} as any
    return {ok: true, json: async () => ({items: []}), text: async () => '{}'} as any
  }))
}

afterEach(() => vi.unstubAllGlobals())

describe('Recognition asset picker', () => {
  it('shows thumbnails and business fields instead of raw sha and raw status', async () => {
    mockFetch()
    const wrapper = mount(Recognition, MOUNT)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('采集时间')
    expect(text).toContain('甲型')
    expect(text).toContain('方圆甲')
    expect(text).toContain('中长甲')
    expect(text).toContain('美甲成品')
    expect(text).toContain('手部')
    expect(text).toContain('1080×1920')
    expect(text).toContain('成功')
    expect(text).toContain('人工已修正')
    expect(text).not.toContain('success')
    expect(text).not.toContain(SHA_A)
    const images = wrapper.findAll('img')
    expect(images.length).toBeGreaterThanOrEqual(2)
    expect(images[0].attributes('src')).toContain('/api/images/' + SHA_A)
  })

  it('passes the selected sha to the recognition panel', async () => {
    mockFetch()
    const wrapper = mount(Recognition, MOUNT)
    await flushPromises()
    await wrapper.findAll('tbody tr')[0].trigger('click')
    const panel = wrapper.findComponent({name: 'RecognitionPanel'})
    expect(panel.props('imageSha')).toBe(SHA_A)
  })

  it('filters by shape keyword and shows an empty state', async () => {
    mockFetch()
    const wrapper = mount(Recognition, MOUNT)
    await flushPromises()
    await wrapper.find('input[placeholder="按编号前缀、内容类型或甲型筛选"]').setValue('方圆甲')
    await flushPromises()
    expect(wrapper.text()).toContain('方圆甲')
    await wrapper.find('input[placeholder="按编号前缀、内容类型或甲型筛选"]').setValue('棺材甲')
    await flushPromises()
    expect(wrapper.text()).toContain('没有匹配的素材')
  })
})

describe('Recognition review center tabs', () => {
  it('offers one entry point for every review type', async () => {
    mockFetch()
    const wrapper = mount(Recognition, MOUNT)
    await flushPromises()
    const tabs = wrapper.findAll('.el-tabs__item').map((tab) => tab.text())
    expect(tabs).toEqual(['甲型甲长复核', '手足部位复核', '常规复核', '单张试用'])
  })
})
