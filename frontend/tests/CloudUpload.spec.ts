import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import CloudUpload from '../src/views/CloudUpload.vue'

const calls: {url: string; method: string; body?: any}[] = []
let statusBody: any = {configured: false, eligible_count: 345, required_env: ['COS_SECRET_ID', 'COS_SECRET_KEY', 'COS_BUCKET', 'COS_REGION']}
let uploadBody: any = {dry_run: true, uploaded: 0, skipped: 0, would_upload: 3, failed: []}

function mockFetch() {
  calls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    calls.push({url, method: init.method ?? 'GET', body: init.body ? JSON.parse(init.body) : undefined})
    const body = url.includes('/api/cloud/status') ? statusBody
      : url.includes('/api/cloud/upload') ? uploadBody
      : {}
    return {ok: true, json: async () => body, text: async () => JSON.stringify(body)} as any
  }))
}

async function mountPage() {
  mockFetch()
  const wrapper = mount(CloudUpload)
  await flushPromises()
  return wrapper
}

afterEach(() => vi.unstubAllGlobals())

describe('CloudUpload 云端上传菜单页', () => {
  it('展示合格图数量与凭证状态（CLOUD-BR-004）', async () => {
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('345')
    expect(wrapper.text()).toContain('未配置')
    expect(wrapper.text()).toContain('COS_SECRET_ID')
    wrapper.unmount()
  })

  it('未配置凭证时明确提示且不自动上传', async () => {
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('尚未配置 COS 凭证')
    expect(calls.filter(c => c.url.includes('/upload')).length).toBe(0)
    wrapper.unmount()
  })

  it('预览走 dry-run，结果展示将要上传数量', async () => {
    const wrapper = await mountPage()
    const buttons = wrapper.findAll('button')
    const preview = buttons.find(b => b.text().includes('预览'))!
    await preview.trigger('click')
    await flushPromises()
    const uploadCall = calls.find(c => c.url.includes('/upload'))!
    expect(uploadCall.body.dry_run).toBe(true)
    expect(wrapper.text()).toContain('将要上传')
    wrapper.unmount()
  })

  it('真实上传未勾选授权时本地拦截，不发请求（CLOUD-BR-002）', async () => {
    const wrapper = await mountPage()
    const buttons = wrapper.findAll('button')
    const start = buttons.find(b => b.text().includes('开始上传'))!
    await start.trigger('click')
    await flushPromises()
    expect(calls.filter(c => c.url.includes('/upload')).length).toBe(0)
    expect(wrapper.text()).toContain('请先勾选')
    wrapper.unmount()
  })
})
