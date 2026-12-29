import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import CollageSplit from '../src/components/editing/CollageSplit.vue'

const SOURCE = 'a'.repeat(64)
type Call = {url: string; method: string; body?: any}
let calls: Call[] = []

const previewBody = {
  plan_id: '0123456789abcdef0123456789abcdef',
  source_sha: SOURCE,
  mode: 'auto',
  rows: 2,
  cols: 2,
  tile_count: 4,
  trim: true,
  warnings: [],
  tiles: [0, 1, 2, 3].map((index) => ({
    index, width: 160, height: 120,
    image_url: `/api/editing/splits/0123456789abcdef0123456789abcdef/tiles/${index}/image`,
  })),
}
const commitBody = {
  plan_id: previewBody.plan_id,
  source_sha: SOURCE,
  created_count: 4,
  existing_count: 0,
  assets: [0, 1, 2, 3].map((index) => ({
    tile_index: index,
    image_sha: String(index + 1).repeat(64),
    width: 160, height: 120,
    created: true, already_exists: false,
    image_url: `/api/images/${String(index + 1).repeat(64)}`,
  })),
}

function mockFetch(options: {failPreview?: boolean} = {}) {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: any, init: any = {}) => {
    const url = String(input)
    calls.push({url, method: init.method ?? 'GET', body: init.body ? JSON.parse(init.body) : undefined})
    if (url === '/api/editing/splits/preview') {
      if (options.failPreview) {
        return {
          ok: false, status: 422,
          json: async () => ({detail: {code: 'INVALID', message: '未自动检测到拼图分隔间隙，请改用手动指定行列', retryable: false}}),
        } as any
      }
      return {ok: true, status: 200, json: async () => previewBody} as any
    }
    if (url.includes('/commit')) {
      return {ok: true, status: 200, json: async () => commitBody} as any
    }
    return {ok: true, status: 200, json: async () => ({})} as any
  }))
}

function button(text: string): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll('button'))
    .find((item) => (item.textContent || '').includes(text)) as HTMLButtonElement | undefined
  if (!found) throw new Error('button not found: ' + text)
  return found
}

function mountDialog() {
  return mount(CollageSplit, {
    props: {modelValue: true, sourceSha: SOURCE},
    attachTo: document.body,
  })
}

afterEach(() => {
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('CollageSplit 拼图切图', () => {
  it('生成预览展示自动识别行列与每张切图，原图说明清晰', async () => {
    mockFetch()
    const wrapper = mountDialog()
    await flushPromises()
    expect(document.body.textContent).toContain('预览不会修改原图')
    button('生成切图预览').click()
    await flushPromises()
    const call = calls.find((item) => item.url === '/api/editing/splits/preview')!
    expect(call.body).toEqual({source_sha: SOURCE, mode: 'auto', trim: true})
    expect(document.body.textContent).toContain('识别结果：2 行 × 2 列，共 4 张切图')
    expect(document.querySelectorAll('.split-tile').length).toBe(4)
    expect(document.body.textContent).toContain('第 1 张 · 160×120')
    wrapper.unmount()
  })

  it('必须勾选已核对才能提交，提交只带选中切图并展示入库结果', async () => {
    mockFetch()
    const wrapper = mountDialog()
    await flushPromises()
    button('生成切图预览').click()
    await flushPromises()

    const commitButton = button('确认核对并入库')
    expect(commitButton.disabled).toBe(true)
    const confirm = document.querySelector('.split-confirm input') as HTMLInputElement
    expect(confirm).toBeTruthy()
    confirm.click()
    await flushPromises()
    expect(button('确认核对并入库').disabled).toBe(false)

    button('确认核对并入库').click()
    await flushPromises()
    const call = calls.find((item) => item.url.includes('/commit'))!
    expect(call.body).toEqual({
      source_sha: SOURCE,
      tile_indexes: [0, 1, 2, 3],
      confirm_reviewed: true,
    })
    expect(document.body.textContent).toContain('已入库 4 张新素材')
    expect(document.body.textContent).toContain('已入库为新素材')
    expect(wrapper.emitted('committed')?.[0]?.[0]).toHaveLength(4)
    wrapper.unmount()
  })

  it('自动识别失败时展示中文业务原因而不是原始响应', async () => {
    mockFetch({failPreview: true})
    const wrapper = mountDialog()
    await flushPromises()
    button('生成切图预览').click()
    await flushPromises()
    expect(document.body.textContent).toContain('未自动检测到拼图分隔间隙，请改用手动指定行列')
    expect(document.body.textContent).not.toContain('"code"')
    expect(document.querySelectorAll('.split-tile').length).toBe(0)
    wrapper.unmount()
  })
})
