import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import Collection from '../src/views/Collection.vue'

const tasks = [
  {id: 'dy-1', name: '抖音美甲', platform: 'douyin', limit: 10, enabled: true, scheduled: false},
  {id: 'xhs-1', name: '小红书美甲', platform: 'xiaohongshu', input: '../x', limit: 10, enabled: true, scheduled: false},
  {id: 'xhs-live', name: '小红书实时', platform: 'xiaohongshu', specified_ids: ['68a1b2c3'],
   limit: 10, enabled: true, scheduled: false},
  {id: 'xhs-search', name: '小红书美甲发现', platform: 'xiaohongshu', keyword: '美甲',
   mode: 'search', limit: 10, enabled: true, scheduled: false},
  {id: 'tt-1', name: 'TikTok 美甲', platform: 'tiktok', keyword: 'nail art',
   input: '../runtime/links.json', limit: 5, enabled: true, scheduled: false},
  {id: 'tt-search', name: 'TikTok 搜索', platform: 'tiktok', keyword: 'nail art',
   mode: 'search', limit: 5, enabled: true, scheduled: false},
  {id: 'dy-xmas', name: '抖音圣诞美甲', platform: 'douyin', keyword: '冬季日系圣诞美甲',
   mode: 'search', limit: 10, enabled: true, scheduled: false,
   show_browser: true, sleep_seconds: 8, cooldown_minutes: 30,
   postprocess: ['frames', 'cluster', 'primary_tags']},
]
// 当前配置：小红书走本地导入、TikTok 走链接清单（都无需登录），抖音走实时抓取（需要登录）
const sessions = {items: [
  {platform: 'baidu', label: '百度图片', requires_login: false, logged_in: true,
   login_required_for_live: false, hint: '公开图片检索，无需登录。'},
  {platform: 'xiaohongshu', label: '小红书', requires_login: false, logged_in: true, mode: 'import',
   session_present: false, login_supported: true,
   login_required_for_live: true, hint: '需要登录：在 MediaCrawler 里扫码登录后再采集。'},
  {platform: 'douyin', label: '抖音', requires_login: true, logged_in: false, mode: 'live',
   login_required_for_live: true, login_supported: true, session_present: false,
   hint: '需要登录：在 MediaCrawler 里扫码登录后再采集。'},

  {platform: 'tiktok', label: 'TikTok', requires_login: false, logged_in: true, mode: 'link_list',
   login_required_for_live: true, hint: '关键词搜索需要登录；当前支持的“链接清单”模式不需要。'},
]}

const calls: {url: string; method: string}[] = []

function mockFetch(overrides: Record<string, unknown> = {}) {
  calls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    calls.push({url, method: init.method ?? 'GET'})
    const override = Object.entries(overrides).find(([key]) => url.includes(key))
    const body = override ? override[1]
      : url.includes('/api/collection/sessions') ? sessions
      : url.includes('/api/collection/tasks') ? tasks
      : url.includes('/api/collection/history') ? []
      : url.includes('/api/collection/scheduler') ? {enabled: false, worker_active: false}
      : {}
    return {ok: true, json: async () => body, text: async () => '{}'} as any
  }))
}

afterEach(() => {
  vi.unstubAllGlobals()
  // 弹窗挂在 body 上，不清理会让下一个用例读到上一个用例的对话框
  document.querySelectorAll('.el-dialog,.el-overlay').forEach((node) => node.remove())
})

async function mountPage(overrides: Record<string, unknown> = {}) {
  mockFetch(overrides)
  const wrapper = mount(Collection)
  await flushPromises()
  return wrapper
}

describe('Collection live task form', () => {
  it('shows how each task collects', async () => {
    const wrapper = await mountPage()
    const rows = wrapper.findAll('.el-table__row')
    const live = rows.find((row) => row.text().includes('小红书实时'))!
    const imported = rows.find((row) => row.text().includes('小红书美甲'))!
    const discovered = rows.find((row) => row.text().includes('小红书美甲发现'))!
    expect(live.text()).toContain('实时采集')
    expect(imported.text()).toContain('本地导入')
    expect(discovered.text()).toContain('关键词发现')
    wrapper.unmount()
  })

  it('offers keyword discovery for nail content', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('小红书美甲发现'))!
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    // 关键词发现是默认方式，关键词输入框应该带着已保存的关键词
    const input = [...document.querySelectorAll('input')]
      .find((node) => (node as HTMLInputElement).value === '美甲') as HTMLInputElement
    expect(input).toBeTruthy()
    const hints = document.body.textContent ?? ''
    expect(hints).toContain('按关键词搜索并下载匹配内容（抖音含视频与图文，视频会自动抽帧）')
    expect(hints).toContain('抖音 10 条/页')
    wrapper.unmount()
  })

  it('offers both TikTok paths and describes them truthfully', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('TikTok 美甲'))!
    expect(row.text()).toContain('链接清单')          // 采集方式如实显示
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    let hints = document.body.textContent ?? ''
    expect(hints).toContain('关键词搜索')
    expect(hints).toContain('视频链接清单')
    expect(hints).toContain('不访问平台')            // 链接清单默认选中：不访问平台
    const search = [...document.querySelectorAll('input[type="radio"]')]
      .find((node) => (node as HTMLInputElement).value === 'search') as HTMLInputElement
    search.click()
    await flushPromises()
    hints = document.body.textContent ?? ''
    expect(hints).toContain('需要先登录')            // 关键词搜索走真实浏览器，需要登录态
    wrapper.unmount()
  })

  it('saves a TikTok keyword search without a link list', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('TikTok 搜索'))!
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    const save = [...document.querySelectorAll('button')].find((node) => node.textContent?.trim() === '保存')!
    save.dispatchEvent(new MouseEvent('click', {bubbles: true}))
    await flushPromises()
    const put = (fetch as any).mock.calls.filter((call: any) => (call[1]?.method ?? '') === 'PUT').at(-1)
    const body = JSON.parse(String(put[1].body))
    expect(body.keyword).toBe('nail art')
    expect(body.input).toBe('')
    wrapper.unmount()
  })

  it('sends pacing settings when saving a manual social task', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('抖音圣诞美甲'))!
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    const save = [...document.querySelectorAll('button')].find((node) => node.textContent?.trim() === '保存')!
    save.dispatchEvent(new MouseEvent('click', {bubbles: true}))
    await flushPromises()
    const put = (fetch as any).mock.calls.filter((call: any) => (call[1]?.method ?? '') === 'PUT').at(-1)
    const body = JSON.parse(String(put[1].body))
    expect(body.sleep_seconds).toBe(8)
    expect(body.cooldown_minutes).toBe(30)
    expect(body.show_browser).toBe(true)
    wrapper.unmount()
  })

  it('recommends a visible browser and exposes pacing controls', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('小红书美甲发现'))!
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    const text = document.body.textContent ?? ''
    expect(text).toContain('运行时显示浏览器')
    expect(text).toContain('比无头模式更不容易被风控识别')
    expect(text).toContain('翻页间隔（秒）')
    expect(text).toContain('同平台冷却（分钟）')
    wrapper.unmount()
  })

  it('lets an operator enter links for a live task and saves them as ids', async () => {
    const wrapper = await mountPage()
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('小红书实时'))!
    await row.findAll('button').find((node) => node.text() === '编辑')!.trigger('click')
    await flushPromises()
    // 弹窗通过 append-to-body 渲染，需在 document 上找表单
    const textarea = document.querySelector('textarea')!
    expect((textarea as HTMLTextAreaElement).value).toBe('68a1b2c3')
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!
    setValue.call(textarea, '68a1b2c3\n68a1b2c4')
    textarea.dispatchEvent(new Event('input'))
    await flushPromises()
    const save = [...document.querySelectorAll('button')].find((node) => node.textContent?.trim() === '保存')!
    save.dispatchEvent(new MouseEvent('click', {bubbles: true}))
    await flushPromises()
    const put = calls.find((call) => call.method === 'PUT')
    expect(put?.url).toContain('/api/collection/tasks/')
    wrapper.unmount()
  })
})

describe('Collection history detail', () => {
  it('shows the platform search url that was accessed', async () => {
    const history = [{id: 'dy-xmas', platform: 'douyin', status: 'success', posts: 3,
      access_url: 'https://www.douyin.com/search/%E5%9C%A3%E8%AF%9E%E7%BE%8E%E7%94%B2',
      diagnostics: [], processing: []}]
    const wrapper = await mountPage({'/api/collection/history': history})
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('dy-xmas'))!
    await row.findAll('button').find((node) => node.text() === '查看详情')!.trigger('click')
    await flushPromises()
    const link = document.querySelector('a[href^="https://www.douyin.com/search/"]')!
    expect(link.textContent).toContain('douyin.com/search')
    expect(link.getAttribute('target')).toBe('_blank')
    wrapper.unmount()
  })
})

describe('Collection cooldown gate', () => {
  it('greys out 立即执行 while cooling down and says why', async () => {
    // 小红书冷却中：按钮显示"冷却中"，点击也不会发请求
    const cooling = {items: sessions.items.map((item) =>
      item.platform === 'xiaohongshu'
        ? {...item, cooldown_seconds: 900, cooldown_strikes: 2} : item)}
    const wrapper = await mountPage({'/api/collection/sessions': cooling})
    const row = wrapper.findAll('.el-table__row').find((node) => node.text().includes('小红书美甲发现'))!
    const button = row.findAll('button').find((node) => node.text() === '冷却中')
    expect(button).toBeTruthy()
    expect(button!.attributes('disabled')).toBeDefined()
    const before = (fetch as any).mock.calls.filter((call: any) => (call[1]?.method ?? '') === 'POST').length
    button!.trigger('click')
    await flushPromises()
    const after = (fetch as any).mock.calls.filter((call: any) => (call[1]?.method ?? '') === 'POST').length
    expect(after).toBe(before)
    wrapper.unmount()
  })
})

describe('Collection login gate', () => {
  it('offers a real QR login for platforms that need one', async () => {
    const wrapper = await mountPage()
    const item = wrapper.findAll('.session-item').find((node) => node.text().includes('抖音'))!
    const button = item.findAll('button').find((node) => node.text() === '去登录')!
    await button.trigger('click')
    await flushPromises()
    expect(calls.some((call) => call.url.endsWith('/api/collection/sessions/douyin/login')
      && call.method === 'POST')).toBe(true)
    wrapper.unmount()
  })

  it('offers login for a login-free task mode because no session exists yet', async () => {
    const wrapper = await mountPage()
    const xhs = wrapper.findAll('.session-item').find((node) => node.text().includes('小红书'))!
    expect(xhs.text()).toContain('本地导入 · 未登录')
    expect(xhs.findAll('button').some((node) => node.text() === '去登录')).toBe(true)
    wrapper.unmount()
  })

  it('shows 已登录 once a real session exists, whatever the task mode is', async () => {
    const wrapper = await mountPage({
      '/api/collection/sessions': {items: sessions.items.map((item) => item.platform === 'xiaohongshu'
        ? {...item, session_present: true, logged_in: true} : item)},
    })
    const item = wrapper.findAll('.session-item').find((node) => node.text().includes('小红书'))!
    expect(item.text()).toContain('小红书 已登录')
    expect(item.findAll('button').some((node) => node.text() === '去登录')).toBe(false)
    wrapper.unmount()
  })

  it('shows the pending login and lets the operator cancel it', async () => {
    const wrapper = await mountPage({
      '/api/collection/sessions': {items: sessions.items.map((item) => item.platform === 'douyin'
        ? {...item, login_running: true} : item)},
    })
    const text = wrapper.text()
    expect(text).toContain('抖音 登录中，等待扫码')
    const item = wrapper.findAll('.session-item').find((node) => node.text().includes('抖音'))!
    await item.findAll('button').find((node) => node.text() === '取消登录')!.trigger('click')
    await flushPromises()
    expect(calls.some((call) => call.url.endsWith('/api/collection/sessions/douyin/login')
      && call.method === 'DELETE')).toBe(true)
    wrapper.unmount()
  })

  it('replaces the authorization checkbox with platform login state', async () => {
    const wrapper = await mountPage()
    const text = wrapper.text()
    expect(text).not.toContain('确认已获采集及保存授权')
    expect(text).toContain('平台登录')
    expect(text).toContain('抖音 需要登录')
    expect(text).toContain('小红书 本地导入 · 未登录')
    expect(text).toContain('TikTok 链接清单 · 未登录')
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
