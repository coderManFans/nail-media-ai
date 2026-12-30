import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import CloudInventory from '../src/views/CloudInventory.vue'

const confirmMock = vi.fn(async () => true)
vi.mock('element-plus', async (importOriginal) => {
  const actual: any = await importOriginal()
  return {...actual, ElMessageBox: {confirm: (...args: any[]) => confirmMock(...args)}}
})

const SHA = (c: string) => c.repeat(64)

const INVENTORY = {
  configured: true,
  prefix: 'nails/',
  hint: '',
  summary: {
    local_total: 9,
    local_counts: {finished: 6, process: 2, unknown: 1},
    cloud_original_count: 9,
    both_present: 8,
    local_only: 1,
    cloud_only: 1,
    cloud_ignored_keys: 3,
    cleanup_candidates: 2,
    in_works: 3,
    cloud_marked_deleted: 1,
  },
  items: [
    {
      sha: SHA('1'), local_exists: true, content_type: 'finished',
      content_type_source: 'ai', has_face: false, local_deleted: false,
      cloud_present: true, cloud_keys: [`nails/${SHA('1')}.jpg`], cloud_key: `nails/${SHA('1')}.jpg`,
      in_works: true, cloud_marked_deleted: false, cleanup_reasons: [],
      cleanup_candidate: false, status: 'both_and_in_works', remote_only: false,
    },
    {
      sha: SHA('2'), local_exists: true, content_type: 'process',
      content_type_source: 'ai', has_face: false, local_deleted: false,
      cloud_present: true, cloud_keys: [`nails/${SHA('2')}.png`], cloud_key: `nails/${SHA('2')}.png`,
      in_works: false, cloud_marked_deleted: false, cleanup_reasons: ['non_finished'],
      cleanup_candidate: true, status: 'both_not_in_works', remote_only: false,
    },
    {
      sha: SHA('3'), local_exists: true, content_type: 'finished',
      content_type_source: 'ai', has_face: true, local_deleted: false,
      cloud_present: true, cloud_keys: [`nails/${SHA('3')}.webp`], cloud_key: `nails/${SHA('3')}.webp`,
      in_works: true, cloud_marked_deleted: false, cleanup_reasons: ['face_detected'],
      cleanup_candidate: true, status: 'both_and_in_works', remote_only: false,
    },
    {
      sha: SHA('4'), local_exists: false, content_type: null,
      content_type_source: 'missing', has_face: false, local_deleted: false,
      cloud_present: true, cloud_keys: [`nails/${SHA('4')}.jpg`], cloud_key: `nails/${SHA('4')}.jpg`,
      in_works: false, cloud_marked_deleted: false, cleanup_reasons: ['remote_only'],
      cleanup_candidate: false, status: 'cloud_only', remote_only: true,
    },
  ],
}

const CLEANUP = {
  dry_run: true,
  selected: 2,
  selected_keys: 2,
  would_delete: 2,
  deleted: 0,
  skipped: 0,
  rejected: [],
  failed: [],
  manifest_sync: {dry_run: true, would_remove_works: 1, remaining_works: 2},
}

type Call = {url: string; method: string; body?: any}
let calls: Call[] = []
let inventoryBody: any = INVENTORY
let cleanupBody: any = CLEANUP
let inventoryStatus = 200
let cleanupStatus = 200

function mockFetch() {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    const body = init.body ? JSON.parse(init.body) : undefined
    calls.push({url, method: init.method ?? 'GET', body})
    if (url.includes('/api/cloud/inventory/cleanup')) {
      return {
        ok: cleanupStatus === 200, status: cleanupStatus,
        json: async () => cleanupStatus === 200 ? cleanupBody : {detail: '这不是 JSON 也不应展示'},
        text: async () => 'raw-error-body-should-not-show',
      } as any
    }
    return {
      ok: inventoryStatus === 200, status: inventoryStatus,
      json: async () => inventoryStatus === 200 ? inventoryBody : {detail: '云端对账暂不可用'},
      text: async () => 'raw-error-body-should-not-show',
    } as any
  }))
}

async function mountPage() {
  mockFetch()
  const wrapper = mount(CloudInventory)
  await flushPromises()
  return wrapper
}

afterEach(() => {
  inventoryBody = INVENTORY
  cleanupBody = CLEANUP
  inventoryStatus = 200
  cleanupStatus = 200
  confirmMock.mockClear()
  vi.unstubAllGlobals()
})

describe('CloudInventory 云端对账独立菜单', () => {
  it('加载全量对比汇总并使用中文标签展示状态与原因', async () => {
    const wrapper = await mountPage()
    expect(calls.some(c => c.url.endsWith('/api/cloud/inventory'))).toBe(true)
    const text = wrapper.text()
    expect(text).toContain('全部本地素材')
    expect(text).toContain('本地素材')
    expect(text).toContain('云端原图')
    expect(text).toContain('不合格候选')
    const vm: any = wrapper.vm
    expect(vm.filteredItems.length).toBe(4)
    expect(vm.contentTypeLabel('finished')).toBe('美甲成品')
    expect(vm.contentTypeLabel('process')).toBe('过程图')
    expect(vm.contentTypeLabel('unknown')).toBe('未知')
    expect(vm.statusLabel('both_and_in_works')).toBe('云端有 · 已上清单')
    expect(vm.statusLabel('both_not_in_works')).toBe('云端有 · 未上清单')
    expect(vm.statusLabel('local_only')).toBe('只在本地')
    expect(vm.statusLabel('cloud_only')).toBe('只在云端')
    expect(vm.reasonLabel('non_finished')).toBe('非美甲成品')
    expect(vm.reasonLabel('face_detected')).toBe('含人脸')
    expect(vm.reasonLabel('local_deleted')).toBe('本地已标记删除')
    expect(vm.reasonLabel('cloud_marked_deleted')).toBe('云端已标记删除')
    expect(vm.reasonLabel('remote_only')).toBe('仅云端存在')
    expect(wrapper.html()).not.toContain('raw-error-body-should-not-show')
    wrapper.unmount()
  })

  it('未配置凭证时展示提示与本地数量，不伪造云端对比数据', async () => {
    inventoryBody = {configured: false, prefix: 'nails/', hint: '尚未配置 COS 凭证，无法读取云端对象', items: [], summary: {local_total: 9, local_counts: {finished: 6, process: 2, unknown: 1}}}
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('尚未配置 COS 凭证')
    expect(wrapper.text()).toContain('9')
    const vm: any = wrapper.vm
    expect(vm.items.length).toBe(0)
    expect(wrapper.text()).toContain('暂无对账数据')
    wrapper.unmount()
  })

  it('全选不合格候选并预览清理，请求体为 dry-run', async () => {
    const wrapper = await mountPage()
    const buttons = wrapper.findAll('button')
    const selectAll = buttons.find(b => b.text().includes('全选不合格候选'))!
    await selectAll.trigger('click')
    await flushPromises()
    const vm: any = wrapper.vm
    expect(vm.selectedShas).toEqual([SHA('2'), SHA('3')])
    const preview = wrapper.findAll('button').find(b => b.text().includes('预览清理'))!
    await preview.trigger('click')
    await flushPromises()
    const cleanupCall = calls.find(c => c.url.endsWith('/api/cloud/inventory/cleanup'))!
    expect(cleanupCall.body).toMatchObject({dry_run: true, shas: [SHA('2'), SHA('3')]})
    expect(wrapper.text()).toContain('将删除')
    expect(wrapper.text()).toContain('作品清单联动')
    expect(wrapper.text()).toContain('将剔除')
    wrapper.unmount()
  })

  it('真实清理未勾选授权时本地拦截，不发送请求', async () => {
    const wrapper = await mountPage()
    const vm: any = wrapper.vm
    vm.selectedShas = [SHA('2')]
    await flushPromises()
    const confirm = wrapper.findAll('button').find(b => b.text().includes('确认清理'))!
    await confirm.trigger('click')
    await flushPromises()
    expect(calls.filter(c => c.url.endsWith('/inventory/cleanup')).length).toBe(0)
    expect(wrapper.text()).toContain('我已确认有权删除')
    wrapper.unmount()
  })

  it('勾选授权并二次确认后提交真实清理，完成后重新加载对账', async () => {
    const wrapper = await mountPage()
    const before = calls.length
    const vm: any = wrapper.vm
    vm.selectedShas = [SHA('2')]
    vm.authorized = true
    cleanupBody = {
      dry_run: false, selected: 1, selected_keys: 1, would_delete: 1,
      deleted: 1, skipped: 0, rejected: [], failed: [],
      manifest_sync: {dry_run: false, removed_works: 0, remaining_works: 3, written: false},
    }
    await flushPromises()
    const confirm = wrapper.findAll('button').find(b => b.text().includes('确认清理'))!
    await confirm.trigger('click')
    await flushPromises()
    expect(confirmMock).toHaveBeenCalled()
    const cleanupCall = calls.find(c => c.url.endsWith('/api/cloud/inventory/cleanup'))!
    expect(cleanupCall.body).toMatchObject({
      dry_run: false, confirm_authorized: true, shas: [SHA('2')],
    })
    expect(wrapper.text()).toContain('已删除')
    expect(calls.slice(before).some(c => c.method === 'GET' && c.url.endsWith('/inventory'))).toBe(true)
    wrapper.unmount()
  })

  it('筛选只在云端与仅在本地时正确缩小候选列表', async () => {
    const wrapper = await mountPage()
    const vm: any = wrapper.vm
    vm.filter = 'cloud_only'
    await flushPromises()
    expect(vm.filteredItems.map((i: any) => i.sha)).toEqual([SHA('4')])
    vm.filter = 'local_only'
    await flushPromises()
    expect(vm.filteredItems.length).toBe(0)
    wrapper.unmount()
  })

  it('加载或清理失败时展示中文提示，不展示原始响应文本', async () => {
    inventoryStatus = 500
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('云端对账加载失败')
    expect(wrapper.text()).toContain('云端对账暂不可用')
    expect(wrapper.html()).not.toContain('raw-error-body-should-not-show')
    wrapper.unmount()
  })
})
