<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import RecognitionPanel from '../components/recognition/RecognitionPanel.vue'
import ReviewQueue from '../components/recognition/ReviewQueue.vue'
import NailPartReview from '../components/recognition/NailPartReview.vue'
import GeneralReview from '../components/recognition/GeneralReview.vue'
import {zh} from '../labels'

type Asset = {
  image_sha: string
  collected_at?: number | null
  width?: number | null
  height?: number | null
  status?: string
  tags?: Record<string, any>
}

const tab = ref('nail-part')
const imageSha = ref('')
const draftSha = ref('')
const keyword = ref('')
const assets = ref<Asset[]>([])
const total = ref(0)
const error = ref('')

const filtered = computed(() => {
  const needle = keyword.value.trim().toLowerCase()
  if (!needle) return assets.value
  return assets.value.filter((item) =>
    item.image_sha.startsWith(needle) ||
    String(item.tags?.nail_shape || '').includes(needle) ||
    String(item.tags?.content_type || '').includes(needle))
})

function formatTime(value?: number | null) {
  if (!value) return '—'
  const date = new Date(value > 1e12 ? value : value * 1000)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {hour12: false})
}

const shortSha = (sha: string) => sha.slice(0, 12)
const shapeOf = (item: Asset) => item.tags?.nail_shape || '—'
const lengthOf = (item: Asset) => item.tags?.nail_length || '—'
const partOf = (item: Asset) => zh(item.tags?.nail_part)
const typeOf = (item: Asset) => zh(item.tags?.content_type)
const sizeOf = (item: Asset) => (item.width && item.height ? item.width + '×' + item.height : '—')
const statusLabel = (item: Asset) => (item.status === 'manual' ? '人工已修正' : zh(item.status))

async function loadAssets() {
  try {
    const response = await fetch('/api/assets?limit=24')
    if (!response.ok) throw new Error('HTTP ' + response.status)
    const data = await response.json()
    assets.value = data.items || []
    total.value = data.total ?? assets.value.length
  } catch (exception) {
    error.value = '素材列表加载失败，请确认后端已启动后刷新页面'
    console.error(exception)
  }
}

function applySha() {
  const value = draftSha.value.trim().toLowerCase()
  imageSha.value = /^[a-f0-9]{64}$/.test(value) ? value : ''
  error.value = imageSha.value ? '' : '请输入 64 位素材编号'
}

function pick(item: Asset) {
  draftSha.value = item.image_sha
  imageSha.value = item.image_sha
  error.value = ''
}

watch(tab, (value) => {
  if (value === 'single' && !assets.value.length) void loadAssets()
})

onMounted(loadAssets)
</script>

<template>
  <div class="view-content">
    <el-tabs v-model="tab">
      <el-tab-pane label="甲型甲长复核" name="queue">
        <ReviewQueue />
      </el-tab-pane>

      <el-tab-pane label="手足部位复核" name="nail-part">
        <NailPartReview />
      </el-tab-pane>

      <el-tab-pane label="常规复核" name="general">
        <GeneralReview />
      </el-tab-pane>

      <el-tab-pane label="单张试用" name="single">
        <div class="panel">
          <div class="toolbar">
            <h3>选择素材</h3>
            <el-input v-model="keyword" placeholder="按编号前缀、内容类型或甲型筛选" clearable style="max-width: 260px" />
            <el-input v-model="draftSha" placeholder="粘贴完整素材编号" clearable style="max-width: 360px" />
            <el-button type="primary" @click="applySha">载入</el-button>
          </div>
          <el-alert v-if="error" :title="error" type="warning" show-icon :closable="false" />
          <p class="muted">仅对清晰成品图运行；非成品或不清晰素材应返回“未知”，并在原因中说明。共 {{ total }} 条，展示最近 {{ assets.length }} 条。</p>
          <el-table :data="filtered" size="small" max-height="320" row-key="image_sha" @row-click="pick">
            <el-table-column label="图片" width="92">
              <template #default="scope">
                <el-image :src="'/api/images/' + scope.row.image_sha" fit="cover"
                          :preview-src-list="['/api/images/' + scope.row.image_sha]" preview-teleported
                          style="width: 64px; height: 64px; border-radius: 6px" />
              </template>
            </el-table-column>
            <el-table-column label="采集时间" width="170">
              <template #default="scope">{{ formatTime(scope.row.collected_at) }}</template>
            </el-table-column>
            <el-table-column label="内容类型" width="110">
              <template #default="scope">{{ typeOf(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="甲型" width="100">
              <template #default="scope">{{ shapeOf(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="甲长" width="100">
              <template #default="scope">{{ lengthOf(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="部位" width="100">
              <template #default="scope">{{ partOf(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="尺寸" width="120">
              <template #default="scope">{{ sizeOf(scope.row) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="120">
              <template #default="scope">
                <el-tag :type="scope.row.status === 'manual' ? 'success' : 'info'" size="small">
                  {{ statusLabel(scope.row) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="编号" min-width="140">
              <template #default="scope">
                <el-tooltip :content="scope.row.image_sha" placement="top">
                  <span class="mono">{{ shortSha(scope.row.image_sha) }}…</span>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="scope">
                <el-button link type="primary" @click.stop="pick(scope.row)">选择</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!filtered.length" :description="assets.length ? '没有匹配的素材' : '暂无素材'" />
        </div>
        <RecognitionPanel :image-sha="imageSha" />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #625a6b; }
</style>
