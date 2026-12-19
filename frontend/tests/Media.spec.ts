import {mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import Media from '../src/views/Media.vue'
import {useWorkspace} from '../src/composables/useWorkspace'

const SHA = 'd4'.repeat(32)

function seed(overrides: Record<string, unknown> = {}) {
  const workspace = useWorkspace()
  workspace.page.value = '素材管理'
  workspace.items.value = [{
    image_sha: SHA, status: 'success', collected_at: 1766000000,
    tags: {description: '一只手，裸粉色猫眼，指尖有碎钻', colors: ['裸粉色'], styles: ['猫眼']},
    ...overrides,
  }] as any
  workspace.total.value = 1
}

afterEach(() => {
  useWorkspace().items.value = []
  vi.unstubAllGlobals()
})

describe('Media gallery cards', () => {
  it('keeps only the image and colour/style tags on the card', () => {
    seed()
    const text = mount(Media).text()
    expect(text).toContain('裸粉色')
    expect(text).toContain('猫眼')
    // 采集时间/描述/状态只在素材详情里展示（负责人要求）
    expect(text).not.toContain('最近采集')
    expect(text).not.toContain('裸粉色猫眼，指尖有碎钻')
    expect(text).not.toContain('成功')
  })

  it('falls back to a quiet placeholder instead of dumping the raw sha', () => {
    seed({tags: {}})
    const text = mount(Media).text()
    expect(text).toContain('暂无标签')
    expect(text).not.toContain(SHA.slice(0, 12))
  })
})
