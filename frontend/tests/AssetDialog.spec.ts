import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import AssetDialog from '../src/components/AssetDialog.vue'
import {useWorkspace} from '../src/composables/useWorkspace'

const TAGS = {
  visual_evidence: '图片显示了五根手指，指甲透明渐变至粉色，表面有镜面效果',
  inference_evidence: '原始推断依据文本（应隐藏但不得丢失）',
  description: '一双手的指甲，渐变色设计',
  content_type: 'finished',
  nail_part: 'hand',
  design_visibility: 'clear',
  is_nail_art: true,
  colors: ['粉色'],
  styles: ['渐变'],
  style_evidence: {渐变: '颜色连续过渡，表面有明显镜面反射'},
}

// el-select 在测试环境会与响应式表单互相触发，替换为轻量 stub；文案与只读性仍可断言。
const MOUNT_OPTIONS = {global: {stubs: {teleport: true, ElSelect: true, ElOption: true}}}

function seed(overrides: Record<string, unknown> = {}) {
  const workspace = useWorkspace()
  workspace.selected.value = {image_sha: 'a'.repeat(64), status: 'manual', tags: {...TAGS}} as any
  workspace.provenance.value = []
  workspace.provenanceTotal.value = 0
  workspace.formTags.value = {...TAGS, ...overrides}
  workspace.schema.value = {
    visual_evidence: {type: 'string', title: '视觉判断依据'},
    inference_evidence: {type: 'string', title: '推断依据'},
    description: {type: 'string', title: '素材描述'},
    is_nail_art: {type: 'boolean', title: '是否为美甲内容'},
    content_type: {enum: ['finished', 'process']},
    nail_part: {enum: ['hand', 'foot']},
    design_visibility: {enum: ['clear', 'partial']},
    color: {type: 'string'},
    style_evidence: {type: 'object'},
  }
  return workspace
}

afterEach(() => {
  vi.unstubAllGlobals()
  useWorkspace().selected.value = null
})
beforeEach(() => { seed() })

describe('AssetDialog evidence section', () => {
  it('hides 推断依据 entirely', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).not.toContain('推断依据')
  })

  it('keeps 推断依据 in the submitted payload even though it is hidden', async () => {
    const workspace = seed()
    const fetchMock = vi.fn(async () => ({ok: true, json: async () => ({...TAGS}), text: async () => '{}'}) as any)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    await workspace.saveReview()
    await flushPromises()
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string)
    expect(body.inference_evidence).toBe(TAGS.inference_evidence)
  })

  it('keeps the original image size and only zooms on click', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const image = wrapper.find('img.detail')
    expect(image.exists()).toBe(true)
    expect(image.attributes('src')).toBe('/api/images/' + 'a'.repeat(64))
    expect(wrapper.findComponent({name: 'ElImageViewer'}).exists()).toBe(false)
    await image.trigger('click')
    await flushPromises()
    const viewer = wrapper.findComponent({name: 'ElImageViewer'})
    expect(viewer.exists()).toBe(true)
    expect(viewer.props('urlList')).toEqual(['/api/images/' + 'a'.repeat(64)])
    expect(viewer.props('zIndex')).toBe(3000)
  })

  it('shows the status and collection time that the list card no longer shows', async () => {
    seed({collected_at: 1766000000})
    useWorkspace().selected.value = {image_sha: 'a'.repeat(64), status: 'manual',
      collected_at: 1766000000, tags: {...TAGS}} as any
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('识别状态')
    expect(text).toContain('最近采集')
    expect(text).toContain('人工已修正')   // manual 的中文标签，不出现原始值
    expect(text).not.toContain('manual')
  })

  it('removes the explanatory paragraph', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).not.toContain('人工标签修正')
  })

  it('moves 是否为美甲内容 into the read-only block as 是/否 text', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('是否为美甲内容')
    expect(text.indexOf('是否为美甲内容')).toBeGreaterThan(text.indexOf('内容类型'))
    expect(wrapper.findAll('.el-switch').length).toBe(0)
    const panel = text.slice(text.indexOf('素材信息与识别依据（只读）'))
    expect(panel).toContain('是')
  })

  it('moves 素材描述 and 采集来源 below the editable form, read-only', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('素材信息与识别依据（只读）')
    expect(text).toContain('采集来源（最近 24 条，共 0 条）')
    expect(text.indexOf('素材信息与识别依据（只读）')).toBeGreaterThan(text.indexOf('内容类型'))
    expect(text.indexOf('采集来源')).toBeGreaterThan(text.indexOf('素材信息与识别依据（只读）'))
    const inputs = wrapper.findAll('input,textarea').map((node) => (node.element as HTMLInputElement).value)
    expect(inputs.some((value) => value.includes('一双手的指甲'))).toBe(false)
  })

  it('renders 视觉判断依据 and 款式判断依据 read-only, without inputs', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('素材信息与识别依据（只读）')
    expect(text).toContain(TAGS.visual_evidence)
    expect(text).toContain('渐变：颜色连续过渡，表面有明显镜面反射')
    const inputs = wrapper.findAll('input,textarea').map((node) => (node.element as HTMLInputElement).value)
    expect(inputs.some((value) => value.includes(TAGS.visual_evidence))).toBe(false)
  })

  it('places the evidence block after the editable fields', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text.indexOf('素材信息与识别依据（只读）')).toBeGreaterThan(text.indexOf('内容类型'))
    expect(text.indexOf('素材信息与识别依据（只读）')).toBeGreaterThan(text.indexOf('款式可见程度'))
    expect(text.indexOf('采集来源')).toBeGreaterThan(text.indexOf('素材信息与识别依据（只读）'))
  })

  it('still shows editable business fields', async () => {
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('内容类型')
    expect(text).toContain('美甲部位')
    expect(text).toContain('款式可见程度')
  })
})

describe('AssetDialog image text and source link', () => {
  it('shows recognised text from the image', async () => {
    seed({text: '新年美甲 #圣诞'})
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).toContain('图片文字')
    expect(wrapper.text()).toContain('新年美甲 #圣诞')
    wrapper.unmount()
  })

  it('says 无可见文字 instead of leaving it blank', async () => {
    seed({text: ''})
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).toContain('无可见文字')
    wrapper.unmount()
  })

  it('distinguishes "no text" from "ocr not available"', async () => {
    seed({text: '', text_source: 'unavailable'})
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).toContain('本机未启用文字识别')
    wrapper.unmount()
  })

  it('links to the original post when a source url exists', async () => {
    const workspace = seed({text: ''})
    workspace.selected.value = {
      image_sha: 'b'.repeat(64), status: 'success', tags: {...TAGS, text: ''},
      source_url: 'https://www.douyin.com/video/7712345678901234567',
    } as any
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    const link = wrapper.find('a[href^="https://www.douyin.com/video/"]')
    expect(link.exists()).toBe(true)
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toContain('noopener')
    expect(link.text()).toBe('抖音原帖')
    wrapper.unmount()
  })

  it('shows a dash when there is no source url', async () => {
    const workspace = seed({text: ''})
    workspace.selected.value = {image_sha: 'c'.repeat(64), status: 'success', tags: {...TAGS}} as any
    const wrapper = mount(AssetDialog, MOUNT_OPTIONS)
    await flushPromises()
    expect(wrapper.text()).toContain('来源链接')
    expect(wrapper.find('a').exists()).toBe(false)
    wrapper.unmount()
  })
})
