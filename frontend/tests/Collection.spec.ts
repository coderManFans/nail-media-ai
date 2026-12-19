import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import Collection from '../src/views/Collection.vue'

const tasks = [
  {id: 'dy-1', name: '抖音美甲', platform: 'douyin', limit: 10, enabled: true, scheduled: false},
  {id: 'xhs-1', name: '小红书美甲', platform: 'xiaohongshu', limit: 10, enabled: true, scheduled: false},
]
// 当前配置：小红书走本地导入、TikTok 走链接清单（都无需登录），抖音走实时抓取（需要登录）
const sessions = {items: [
  {platform: 'baidu', label: '百度图片', requires_login: false, logged_in: true,
   login_required_for_live: false, hint: '公开图片检索，无需登录。'},
  {platform: 'xiaohongshu', label: '小红书', requires_login: false, logged_in: true, mode: 'import',
   login_required_for_live: true, hint: '需要登录：在 MediaCrawler 里扫码登录后再采集。'},
  {platform: 'douyin', label: '抖音', requires_login: true, logged_in: false, mode: 'live',
   login_required_for_live: true, hint: '需要登录：在 MediaCrawler 里扫码登录后再采集。'},
  {platform: 'tiktok', label: 'TikTok', requires_login: false, logged_in: true, mode: 'link_list',
   login_required_for_live: true, hint: '关键词搜索需要登录；当前支持的“链接清单”模式不需要。'},
]}

function mockFetch() {
  vi.stubGlobal('fetch', vi.fn(async (input: any) => {
    const url = String(input)
    const body = url.includes('/api/collection/sessions') ? sessions
      : url.includes('/api/collection/tasks') ? tasks
      : url.includes('/api/collection/history') ? []
      : url.includes('/api/collection/scheduler') ? {enabled: false, worker_active: false}
      : {}
    return {ok: true, json: async () => body, text: async () => '{}'} as any
  }))
}

afterEach(() => vi.unstubAllGlobals())

async function mountPage() {
  mockFetch()
  const wrapper = mount(Collection)
  await flushPromises()
  return wrapper
}

describe('Collection login gate', () => {
  it('replaces the authorization checkbox with platform login state', async () => {
    const wrapper = await mountPage()
    const text = wrapper.text()
    expect(text).not.toContain('确认已获采集及保存授权')
    expect(text).toContain('平台登录')
    expect(text).toContain('抖音 需要登录')
    expect(text).toContain('小红书 本地导入 · 无需登录')
    expect(text).toContain('TikTok 链接清单 · 无需登录')
    expect(text).toContain('百度图片 无需登录')
    expect(text).toContain('请先在 MediaCrawler 扫码登录')
    wrapper.unmount()
  })

  it('disables collection for a platform that is not logged in', async () => {
    const wrapper = await mountPage()
    const rows = wrapper.findAll('.el-table__row')
    const douyin = rows.find((row) => row.text().includes('抖音美甲'))!
    const xhs = rows.find((row) => row.text().includes('小红书美甲'))!
    expect(douyin.find('button').attributes('disabled')).toBeDefined()
    expect(xhs.find('button').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('blocks starting the scheduler while a task cannot log in', async () => {
    const wrapper = await mountPage()
    const start = wrapper.findAll('button').find((button) => button.text() === '启动调度')!
    expect(start.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
