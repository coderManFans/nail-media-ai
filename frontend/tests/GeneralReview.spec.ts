import {mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import GeneralReview from '../src/components/recognition/GeneralReview.vue'
import {useWorkspace} from '../src/composables/useWorkspace'

afterEach(() => {
  useWorkspace().reviews.value = []
  vi.unstubAllGlobals()
})

describe('GeneralReview', () => {
  it('shows Chinese labels instead of raw state and field codes', () => {
    const state = useWorkspace()
    state.reviews.value = [{image_sha: 'c3'.repeat(32), state: 'disagree', backup_model: 'qwen2.5vl:7b',
      detail: {error: '', differences: ['nail_shape']}}]
    const text = mount(GeneralReview).text()
    expect(text).toContain('常规复核')
    expect(text).not.toContain('disagree')
    expect(text).not.toContain('nail_shape')
  })
})
