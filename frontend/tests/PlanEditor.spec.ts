import {describe, expect, it} from 'vitest'
import {mount, flushPromises} from '@vue/test-utils'
import PlanEditor from '../src/components/editing/PlanEditor.vue'

const tools = [
  {id: 'quality_inspect', name: '质量检查', version: '1.0', resource_class: 'cpu', available: true, reason: ''},
  {id: 'sharpen', name: '锐化', version: '1.0', resource_class: 'cpu', available: true, reason: ''},
  {id: 'display_export', name: '成品导出', version: '1.0', resource_class: 'cpu', available: true, reason: ''},
]
const manualTemplate = {
  recipe_version: '1.0',
  steps: [
    {tool: 'quality_inspect', params: {}},
    {tool: 'sharpen', params: {amount: 0.3}},
    {tool: 'display_export', params: {format: 'webp', quality: 85, max_side: 1024}},
  ],
}

describe('PlanEditor', () => {
  it('模型不可用时给出中文提示与手工模板回退', async () => {
    const wrapper = mount(PlanEditor, {
      props: {
        models: [{id: 'qwen2.5vl:7b', available: false, reason: 'OLLAMA_UNREACHABLE'}],
        tools,
        manualTemplate,
      },
    })
    expect(wrapper.text()).toContain('本地规划模型不可用')
    expect(wrapper.text()).toContain('使用手工模板')
    expect(wrapper.text()).not.toContain('http://')
    expect(wrapper.text()).not.toContain('11434')
    const buttons = wrapper.findAll('button')
    expect(buttons.find((b) => b.text().includes('生成方案'))!.attributes('disabled')).toBeDefined()
    await buttons.find((b) => b.text().includes('使用手工模板'))!.trigger('click')
    expect(wrapper.emitted('manual-template')).toBeTruthy()
    expect(wrapper.emitted('manual-template')![0][0]).toEqual(manualTemplate)
    expect(wrapper.text()).toContain('确认方案并开始加工')
  })

  it('模型可用时提交自然语言需求并限制 1000 字', async () => {
    const wrapper = mount(PlanEditor, {
      props: {
        models: [{id: 'qwen2.5vl:7b', available: true}],
        tools,
        manualTemplate,
      },
    })
    expect(wrapper.text()).toContain('本地模型可用')
    const textarea = wrapper.find('textarea')
    expect(textarea.attributes('maxlength')).toBe('1000')
    await textarea.setValue('把指甲裁成 1:1 并导出 WebP')
    await wrapper.findAll('button').find((b) => b.text().includes('生成方案'))!.trigger('click')
    expect(wrapper.emitted('generate')).toBeTruthy()
    expect(wrapper.emitted('generate')![0][0]).toBe('把指甲裁成 1:1 并导出 WebP')
  })

  it('展示中文方案状态与风险标记，并可确认编辑后的方案', async () => {
    const wrapper = mount(PlanEditor, {
      props: {
        models: [{id: 'qwen2.5vl:7b', available: true}],
        tools,
        manualTemplate,
        plan: {
          id: 'plan1',
          status: 'PROPOSED',
          recipe: manualTemplate,
          risk_flags: ['low_resolution', 'upscale_may_change_style'],
        },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('已受理')
    expect(wrapper.text()).toContain('原图分辨率偏低')
    expect(wrapper.text()).toContain('超分可能改变款式')
    expect(wrapper.text()).not.toContain('JSON.stringify')
    await wrapper.findAll('button').find((b) => b.text().includes('确认方案并开始加工'))!.trigger('click')
    expect(wrapper.emitted('confirm')).toBeTruthy()
    const recipe = wrapper.emitted('confirm')![0][0] as any
    expect(recipe.steps.map((s: any) => s.tool)).toEqual(['quality_inspect', 'sharpen', 'display_export'])
  })
})
