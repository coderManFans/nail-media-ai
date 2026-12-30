<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import {ElMessageBox} from 'element-plus'

type InventoryItem = {
  sha: string
  local_exists: boolean
  content_type: string | null
  content_type_source: string
  has_face: boolean
  local_deleted: boolean
  cloud_present: boolean
  cloud_keys: string[]
  cloud_key: string | null
  in_works: boolean
  cloud_marked_deleted: boolean
  cleanup_reasons: string[]
  cleanup_candidate: boolean
  status: string
  remote_only: boolean
}

type InventorySummary = {
  local_total?: number
  local_counts?: Record<string, number>
  cloud_original_count?: number
  cloud_ignored_keys?: number
  both_present?: number
  local_only?: number
  cloud_only?: number
  cleanup_candidates?: number
  in_works?: number
  cloud_marked_deleted?: number
}

type InventoryResponse = {
  configured: boolean
  prefix?: string
  summary?: InventorySummary
  items?: InventoryItem[]
  hint?: string
}

type ManifestSync = {
  dry_run: boolean
  would_remove_works?: number
  removed_works?: number
  remaining_works?: number
  written?: boolean
  key?: string
}

type CleanupResponse = {
  dry_run: boolean
  selected: number
  selected_keys: number
  would_delete: number
  deleted: number
  skipped: number
  rejected: {sha?: string; key?: string; reason?: string}[]
  failed: {sha?: string; key?: string}[]
  manifest_sync?: ManifestSync
}

const props = withDefaults(defineProps<{refreshKey?: number}>(), {refreshKey: 0})

const configured = ref(false)
const hint = ref('')
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const cleanupError = ref('')
const summary = ref<InventorySummary>({})
const items = ref<InventoryItem[]>([])
const filter = ref('all')
const search = ref('')
const selectedShas = ref<string[]>([])
const authorized = ref(false)
const cleanupResult = ref<CleanupResponse | null>(null)

const CONTENT_TYPE_LABELS: Record<string, string> = {
  finished: '美甲成品',
  process: '过程图',
  product: '商品图',
  unrelated: '无关图片',
  unknown: '未知',
}
const CONTENT_SOURCE_LABELS: Record<string, string> = {
  manual: '人工标签',
  ai: 'AI 标签',
  missing: '无标签',
}
const STATUS_LABELS: Record<string, string> = {
  both_and_in_works: '云端有 · 已上清单',
  both_not_in_works: '云端有 · 未上清单',
  local_only: '只在本地',
  cloud_only: '只在云端',
}
const REASON_LABELS: Record<string, string> = {
  non_finished: '非美甲成品',
  face_detected: '含人脸',
  local_deleted: '本地已标记删除',
  cloud_marked_deleted: '云端已标记删除',
  remote_only: '仅云端存在',
}

function contentTypeLabel(value: string | null | undefined): string {
  if (!value) return '无本地记录'
  return CONTENT_TYPE_LABELS[value] || '其他类型'
}
function contentSourceLabel(value: string): string {
  return CONTENT_SOURCE_LABELS[value] || '未知来源'
}
function statusLabel(value: string): string {
  return STATUS_LABELS[value] || '状态未知'
}
function reasonLabel(value: string): string {
  return REASON_LABELS[value] || '其他原因'
}
function reasonLabels(row: InventoryItem): string {
  if (!row.cleanup_reasons || !row.cleanup_reasons.length) return '—'
  return row.cleanup_reasons.map(reasonLabel).join('、')
}
function shortSha(sha: string): string {
  if (!sha) return '—'
  return sha.length > 12 ? sha.slice(0, 12) + '…' : sha
}
function rejectedReasonLabel(value?: string): string {
  if (!value) return '不符合清理条件'
  if (value.includes('不是可清理')) return '不是可清理的云端不合格图片'
  if (value.includes('白名单')) return '不在云端原图清理范围内'
  return '不符合清理条件'
}

const localTotal = computed(() => Number(summary.value.local_total ?? 0))
const localCounts = computed(() => summary.value.local_counts ?? {})
const cloudOriginalCount = computed(() => Number(summary.value.cloud_original_count ?? 0))
const bothPresent = computed(() => Number(summary.value.both_present ?? 0))
const localOnlyCount = computed(() => Number(summary.value.local_only ?? 0))
const cloudOnlyCount = computed(() => Number(summary.value.cloud_only ?? 0))
const cleanupCandidateCount = computed(() => Number(summary.value.cleanup_candidates ?? 0))
const cloudMarkedDeletedCount = computed(() => Number(summary.value.cloud_marked_deleted ?? 0))
const contentSummary = computed(() => {
  const counts = localCounts.value
  const order = ['finished', 'process', 'product', 'unrelated', 'unknown']
  return order
    .filter(key => Number(counts[key] || 0) > 0)
    .map(key => `${contentTypeLabel(key)} ${Number(counts[key])}`)
    .join(' · ')
})

const filteredItems = computed(() => {
  const query = search.value.trim().toLowerCase()
  return items.value.filter(item => {
    if (query && !item.sha.toLowerCase().includes(query)) return false
    if (filter.value === 'cleanup') return item.cleanup_candidate
    if (filter.value === 'both') return item.local_exists && item.cloud_present
    if (filter.value === 'local_only') return item.local_exists && !item.cloud_present
    if (filter.value === 'cloud_only') return !item.local_exists && item.cloud_present
    if (filter.value === 'in_works') return item.in_works
    return true
  })
})
const selectableCandidates = computed(() => items.value.filter(item => item.cleanup_candidate))
const selectedCount = computed(() => selectedShas.value.length)

async function errorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = await response.json()
    const detail = data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (detail && typeof detail.message === 'string' && detail.message.trim()) {
      return detail.message
    }
  } catch {
    /* 非 JSON 响应只展示兜底文案，不展示原始响应文本 */
  }
  return fallback
}

async function loadInventory() {
  loading.value = true
  error.value = ''
  try {
    const response = await fetch('/api/cloud/inventory')
    if (!response.ok) {
      const detail = await errorDetail(response, '请检查云端配置后重试')
      error.value = `云端对账加载失败：${detail}`
      configured.value = false
      items.value = []
      return
    }
    const data = await response.json() as InventoryResponse
    configured.value = Boolean(data.configured)
    hint.value = data.hint || ''
    summary.value = data.summary || {}
    items.value = Array.isArray(data.items) ? data.items : []
    const allowed = new Set(selectableCandidates.value.map(item => item.sha))
    selectedShas.value = selectedShas.value.filter(sha => allowed.has(sha))
  } catch {
    error.value = '云端对账加载失败：请检查网络或服务状态后重试'
    configured.value = false
    items.value = []
  } finally {
    loading.value = false
  }
}

function selectAllCandidates() {
  selectedShas.value = selectableCandidates.value.map(item => item.sha)
}

function clearSelection() {
  selectedShas.value = []
}

function onSelectionChange(rows: InventoryItem[]) {
  selectedShas.value = (rows || [])
    .filter(row => row.cleanup_candidate)
    .map(row => row.sha)
}

function isSelectable(row: InventoryItem): boolean {
  return Boolean(row.cleanup_candidate)
}

async function runCleanup(dryRun: boolean) {
  cleanupError.value = ''
  if (!configured.value) {
    cleanupError.value = '尚未配置 COS 凭证，无法执行云端清理'
    return
  }
  if (!selectedShas.value.length) {
    cleanupError.value = '请先选择要清理的云端图片'
    return
  }
  if (!dryRun) {
    if (!authorized.value) {
      cleanupError.value = '请先勾选「我已确认有权删除这些云端图片」'
      return
    }
    try {
      await ElMessageBox.confirm(
        `云端图片清理不可撤销：将删除选中的 ${selectedShas.value.length} 张不合格云端原图，并同步剔除作品清单中的对应作品；本地素材仍会保留。确认继续？`,
        '确认清理云端图片',
        {type: 'warning', confirmButtonText: '确认清理', cancelButtonText: '取消'},
      )
    } catch {
      return
    }
  }
  busy.value = true
  try {
    const response = await fetch('/api/cloud/inventory/cleanup', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        shas: [...selectedShas.value],
        dry_run: dryRun,
        confirm_authorized: dryRun ? false : true,
        limit: 0,
      }),
    })
    if (!response.ok) {
      const detail = await errorDetail(response, '请检查云端配置后重试')
      cleanupError.value = `云端图片清理失败：${detail}`
      return
    }
    cleanupResult.value = await response.json()
    if (!dryRun) {
      selectedShas.value = []
      authorized.value = false
      await loadInventory()
    }
  } catch {
    cleanupError.value = '云端图片清理失败：请检查网络或服务状态后重试'
  } finally {
    busy.value = false
  }
}

function previewCleanup() {
  return runCleanup(true)
}

async function confirmCleanup() {
  await runCleanup(false)
}

watch(() => props.refreshKey, () => {
  void loadInventory()
})

onMounted(() => {
  void loadInventory()
})
</script>

<template>
  <div class="cloud-inventory">
    <div class="inventory-head">
      <div>
        <h2>云端对账</h2>
        <p>全部本地素材与云端原图全量对比，识别只在本地、只在云端以及可清理的不合格图片。</p>
      </div>
      <el-button :loading="loading" @click="loadInventory">刷新对账</el-button>
    </div>

    <el-alert v-if="hint" :title="hint" type="warning" show-icon :closable="false" />
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
    <el-alert v-if="cleanupError" :title="cleanupError" type="error" show-icon :closable="false" />

    <div class="inventory-cards">
      <div class="inventory-card">
        <span>本地素材</span>
        <strong>{{ localTotal }}</strong>
      </div>
      <div class="inventory-card">
        <span>云端原图</span>
        <strong>{{ cloudOriginalCount }}</strong>
      </div>
      <div class="inventory-card">
        <span>两边都有</span>
        <strong>{{ bothPresent }}</strong>
      </div>
      <div class="inventory-card">
        <span>只在本地</span>
        <strong>{{ localOnlyCount }}</strong>
      </div>
      <div class="inventory-card">
        <span>只在云端</span>
        <strong>{{ cloudOnlyCount }}</strong>
      </div>
      <div class="inventory-card highlight">
        <span>不合格候选</span>
        <strong>{{ cleanupCandidateCount }}</strong>
      </div>
      <div v-if="cloudMarkedDeletedCount" class="inventory-card">
        <span>云端已标记删除</span>
        <strong>{{ cloudMarkedDeletedCount }}</strong>
      </div>
    </div>
    <div v-if="contentSummary" class="inventory-breakdown">本地内容类型：{{ contentSummary }}</div>

    <div class="inventory-toolbar">
      <el-select v-model="filter" placeholder="筛选对比状态" style="width: 180px">
        <el-option label="全部素材" value="all" />
        <el-option label="不合格候选" value="cleanup" />
        <el-option label="两边都有" value="both" />
        <el-option label="只在本地" value="local_only" />
        <el-option label="只在云端" value="cloud_only" />
        <el-option label="已上作品清单" value="in_works" />
      </el-select>
      <el-input v-model="search" placeholder="按素材编号搜索" clearable style="width: 240px" />
      <el-button :disabled="!selectableCandidates.length" @click="selectAllCandidates">全选不合格候选</el-button>
      <el-button :disabled="!selectedCount" @click="clearSelection">清空选择</el-button>
      <span class="inventory-selected">已选 {{ selectedCount }} 张</span>
    </div>

    <el-alert
      v-if="selectedCount"
      type="warning"
      show-icon
      :closable="false"
      title="云端图片清理不可撤销：只删除选中的不合格云端原图，本地素材保留；清理前建议先预览。"
    />

    <div class="inventory-actions">
      <el-button :loading="busy" @click="previewCleanup">预览清理</el-button>
      <el-button type="danger" :loading="busy" @click="confirmCleanup">确认清理</el-button>
      <el-checkbox v-model="authorized">我已确认有权删除这些云端图片</el-checkbox>
    </div>

    <el-alert v-if="cleanupResult" type="info" show-icon :closable="false" class="inventory-result">
      <template #title>
        <template v-if="cleanupResult.dry_run">
          预览结果：将删除 {{ cleanupResult.would_delete }} 张云端图片（{{ cleanupResult.selected }} 张素材）
        </template>
        <template v-else>
          清理完成：已删除 {{ cleanupResult.deleted }} 张云端图片
        </template>
      </template>
      <div>
        跳过 {{ cleanupResult.skipped }} 张，失败 {{ cleanupResult.failed.length }} 张，拒绝 {{ cleanupResult.rejected.length }} 张
      </div>
      <div v-if="cleanupResult.manifest_sync" class="inventory-manifest">
        作品清单联动：
        <span v-if="cleanupResult.manifest_sync.dry_run">
          将剔除 {{ cleanupResult.manifest_sync.would_remove_works ?? 0 }} 个作品，剩余 {{ cleanupResult.manifest_sync.remaining_works ?? 0 }} 个
        </span>
        <span v-else>
          已剔除 {{ cleanupResult.manifest_sync.removed_works ?? 0 }} 个作品，剩余 {{ cleanupResult.manifest_sync.remaining_works ?? 0 }} 个
          <template v-if="!cleanupResult.manifest_sync.written">（未重发作品清单）</template>
        </span>
      </div>
      <div v-if="cleanupResult.rejected.length" class="inventory-rejected">
        拒绝明细：
        <ul>
          <li v-for="(item, index) in cleanupResult.rejected" :key="index">
            {{ shortSha(item.sha || item.key || '') }}：{{ rejectedReasonLabel(item.reason) }}
          </li>
        </ul>
      </div>
      <div v-if="cleanupResult.failed.length" class="inventory-failed">
        失败明细：
        <ul>
          <li v-for="(item, index) in cleanupResult.failed" :key="index">
            {{ shortSha(item.key || item.sha || '') }}：删除失败，请检查云端连接后重试
          </li>
        </ul>
      </div>
    </el-alert>

    <div v-if="loading" class="inventory-empty">正在加载云端对账…</div>
    <div v-else-if="!filteredItems.length" class="inventory-empty">暂无对账数据</div>
    <el-table
      v-else
      :data="filteredItems"
      row-key="sha"
      border
      stripe
      max-height="560"
      @selection-change="onSelectionChange"
    >
      <el-table-column type="selection" width="48" :selectable="isSelectable" />
      <el-table-column label="素材编号" min-width="150">
        <template #default="{ row }">
          <span :title="row.sha">{{ shortSha(row.sha) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="本地内容类型" min-width="130">
        <template #default="{ row }">
          <el-tag effect="plain">{{ contentTypeLabel(row.content_type) }}</el-tag>
          <div class="inventory-sub">{{ contentSourceLabel(row.content_type_source) }}</div>
        </template>
      </el-table-column>
      <el-table-column label="对比结果" min-width="170">
        <template #default="{ row }">
          <el-tag :type="row.cleanup_candidate ? 'danger' : row.remote_only ? 'warning' : 'info'" effect="plain">
            {{ statusLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="作品清单" width="110">
        <template #default="{ row }">
          {{ row.in_works ? '已上清单' : '未上清单' }}
        </template>
      </el-table-column>
      <el-table-column label="本地删除标记" width="120">
        <template #default="{ row }">
          {{ row.local_deleted ? '已标记' : '无' }}
        </template>
      </el-table-column>
      <el-table-column label="云端删除标记" width="120">
        <template #default="{ row }">
          {{ row.cloud_marked_deleted ? '已标记' : '无' }}
        </template>
      </el-table-column>
      <el-table-column label="清理建议" min-width="220">
        <template #default="{ row }">
          <span v-if="row.cleanup_candidate" class="inventory-danger">
            可清理：{{ reasonLabels(row) }}
          </span>
          <span v-else-if="row.remote_only" class="inventory-sub">仅云端存在，未自动纳入清理</span>
          <span v-else class="inventory-keep">保留</span>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.cloud-inventory { display: flex; flex-direction: column; gap: 14px; }
.inventory-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.inventory-head h2 { margin: 0 0 6px; font-size: 18px; }
.inventory-head p { margin: 0; color: #606266; font-size: 13px; }
.inventory-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; }
.inventory-card { border: 1px solid #e4e7ed; border-radius: 8px; padding: 12px 14px; background: #fff; display: flex; flex-direction: column; gap: 6px; }
.inventory-card span { color: #909399; font-size: 12px; }
.inventory-card strong { font-size: 22px; color: #303133; }
.inventory-card.highlight strong { color: #f56c6c; }
.inventory-breakdown { color: #606266; font-size: 13px; }
.inventory-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.inventory-selected { color: #606266; font-size: 13px; }
.inventory-actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.inventory-result { margin-top: 4px; }
.inventory-manifest { margin-top: 6px; color: #606266; }
.inventory-rejected, .inventory-failed { margin-top: 6px; }
.inventory-rejected ul, .inventory-failed ul { margin: 4px 0 0; padding-left: 18px; }
.inventory-empty { padding: 32px; text-align: center; color: #909399; border: 1px dashed #dcdfe6; border-radius: 8px; }
.inventory-sub { color: #909399; font-size: 12px; margin-top: 4px; }
.inventory-danger { color: #f56c6c; }
.inventory-keep { color: #67c23a; }
</style>
