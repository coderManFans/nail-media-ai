import {ref} from 'vue'

export type AiStatus = {
  mode: 'online' | 'offline_demo'
  notice: string
  ollama: {url: string; reachable: boolean; tagging_model: string; tagging_ready: boolean; models: string[]}
  capabilities: {ai_tagging: boolean; semantic_search: boolean; ocr_text: boolean; face_detection: boolean; editing: boolean}
  providers?: {ocr: string; face: string}
  demo: {enabled: boolean; seeded: boolean; assets: number; tags: number; vectors: number}
}

// AI 能力状态（D03）：在线/离线演示模式只读展示，不触发推理
const status = ref<AiStatus | null>(null)
const error = ref('')

async function loadAiStatus() {
  try {
    const response = await fetch('/api/ai/status')
    if (!response.ok) throw new Error('HTTP ' + response.status)
    status.value = await response.json() as AiStatus
    error.value = ''
  } catch (e) {
    status.value = null
    error.value = 'AI 能力状态加载失败：' + String(e)
  }
}

export function useAiStatus() { return {status, error, loadAiStatus} }
