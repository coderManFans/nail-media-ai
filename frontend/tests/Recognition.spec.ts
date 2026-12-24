import {flushPromises, mount} from '@vue/test-utils'
import {describe, expect, it, vi} from 'vitest'
import Recognition from '../src/views/Recognition.vue'

// 子页面各自有网络请求，这里只验证容器与页签，子页面用 stub。
const MOUNT = {global: {stubs: {ReviewQueue: true, NailPartReview: true, ContentTypeReview: true}}}

describe('Recognition review center', () => {
  it('routes every review type through one entry point', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, json: async () => ({items: []})}) as any))
    const wrapper = mount(Recognition, MOUNT)
    await flushPromises()
    const tabs = wrapper.findAll('.el-tabs__item').map((tab) => tab.text())
    expect(tabs).toEqual(['甲型甲长复核', '手足部位复核', '内容类型复核'])
    expect(wrapper.findComponent({name: 'ReviewQueue'}).exists()).toBe(true)
    expect(wrapper.findComponent({name: 'ContentTypeReview'}).exists()).toBe(true)
    expect(wrapper.text()).not.toContain('整批运行')
    vi.unstubAllGlobals()
  })

})
