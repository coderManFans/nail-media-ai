import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import CloudUpload from '../src/views/CloudUpload.vue'

vi.mock('element-plus', async (importOriginal) => {
  const actual: any = await importOriginal()
  return {...actual, ElMessageBox: {confirm: vi.fn(async () => true)}}
})

const calls: {url: string; method: string; body?: any}[] = []
let statusBody: any = {configured: false, eligible_count: 345, required_env: ['COS_SECRET_ID', 'COS_SECRET_KEY', 'COS_BUCKET', 'COS_REGION']}
let uploadBody: any = {dry_run: true, uploaded: 0, skipped: 0, would_upload: 3, failed: []}
let objectsBody: any = {
  configured: true, total: 3, orphan_count: 1,
  objects: [
    {key: 'nails/a.jpg', sha256: 'a', orphan: false},
    {key: 'nails/b.jpg', sha256: 'b', orphan: false},
    {key: 'nails/orphan.jpg', sha256: 'orphan', orphan: true},
  ],
}
let deleteBody: any = {
  dry_run: true, deleted: 0, skipped: 0, would_delete: 1, rejected: [], failed: [],
  manifest_sync: {dry_run: true, would_remove_works: 1, remaining_works: 330},
}

function mockFetch() {
  calls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    calls.push({url, method: init.method ?? 'GET', body: init.body ? JSON.parse(init.body) : undefined})
    const body = url.includes('/api/cloud/status') ? statusBody
      : url.includes('/api/cloud/upload') ? uploadBody
      : url.includes('/api/cloud/objects') ? objectsBody
      : url.includes('/api/cloud/delete') ? deleteBody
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

describe('CloudUpload 云端删除入口', () => {
  it('默认只看孤儿对象，展示删除区与二次确认按钮（DEL-BR-004）', async () => {
    const wrapper = await mountPage()
    const buttons = wrapper.findAll('button')
    const load = buttons.find(b => b.text().includes('加载云端对象'))!
    await load.trigger('click')
    await flushPromises()
    expect(calls.some(c => c.url.includes('/objects'))).toBe(true)
    expect(wrapper.text()).toContain('删除不可撤销')
    expect(wrapper.text()).toContain('确认删除')
    expect(wrapper.text()).toContain('orphan')
    wrapper.unmount()
  })

  it('删除预览走 dry-run，未勾选对象时本地拦截（DEL-BR-004）', async () => {
    const wrapper = await mountPage()
    const buttons = wrapper.findAll('button')
    const preview = buttons.find(b => b.text().includes('预览删除'))!
    await preview.trigger('click')
    await flushPromises()
    expect(calls.filter(c => c.url.endsWith('/cloud/delete')).length).toBe(0)
    expect(wrapper.text()).toContain('请先勾选要删除的云端对象')
    wrapper.unmount()
  })

  it('真实删除未勾选授权时不发请求（DEL-BR-001）', async () => {
    const wrapper = await mountPage()
    // 直接调用组件方法设置选中项（表格 selection 在 jsdom 下不稳定）
    const vm: any = wrapper.vm
    vm.selectedKeys = ['nails/orphan.jpg']
    await flushPromises()
    const buttons = wrapper.findAll('button')
    const del = buttons.find(b => b.text().includes('确认删除'))!
    await del.trigger('click')
    await flushPromises()
    expect(calls.filter(c => c.url.endsWith('/cloud/delete')).length).toBe(0)
    expect(wrapper.text()).toContain('我已确认有权删除')
    wrapper.unmount()
  })

  it('默认勾选同步清单，预览请求体带 sync_manifest=true 并展示联动结果（SYNC-BR-004）', async () => {
    const wrapper = await mountPage()
    const vm: any = wrapper.vm
    expect(vm.syncManifest).toBe(true)
    expect(wrapper.text()).toContain('同步更新作品清单')
    vm.selectedKeys = ['nails/orphan.jpg']
    await flushPromises()
    const buttons = wrapper.findAll('button')
    const preview = buttons.find(b => b.text().includes('预览删除'))!
    await preview.trigger('click')
    await flushPromises()
    const deleteCall = calls.find(c => c.url.endsWith('/cloud/delete'))!
    expect(deleteCall.body.sync_manifest).toBe(true)
    expect(wrapper.text()).toContain('作品清单联动')
    expect(wrapper.text()).toContain('将剔除')
    wrapper.unmount()
  })

  it('页面不含「静态清单/仍需改清单」的过时文案（SYNC-BR-004）', async () => {
    const wrapper = await mountPage()
    expect(wrapper.text()).not.toContain('静态清单')
    expect(wrapper.text()).not.toContain('仍需改清单')
    wrapper.unmount()
  })
})
