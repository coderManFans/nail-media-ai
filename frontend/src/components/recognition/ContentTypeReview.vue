<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {ElMessage} from 'element-plus'
import {zh} from '../../labels'
import {
  describeReviewError,
  fetchContentTypeQueue,
  submitContentTypeReview,
  type ContentTypeReviewItem,
  type ContentTypeReviewStats,
  type ContentTypeValue,
} from '../../api/contentTypeReview'

const CONTENT_TYPES: ContentTypeValue[] = ['finished', 'process', 'product', 'unrelated', 'unknown']
const FILTERS: {value: string; label: string}[] = [
  {value: 'review', label: '待复核'},
  {value: 'all', label: '全部'},
  {value: 'finished', label: '美甲成品'},
  {value: 'process', label: '制作过程'},
  {value: 'product', label: '美甲产品'},
  {value: 'unrelated', label: '无关内容'},
  {value: 'unknown', label: '未知'},
  {value: 'has_face', label: '含人脸'},
  {value: 'manual', label: '已人工复核'},
]
const SOURCE_LABELS: Record<string, string> = {
  manual_review: '人工复核',
  manual: '人工标记',
  evidence_correction: '文字/证据纠偏',
  process_verification: '制作过程复核',
  auto_content_type: '自动纠偏',
  '': 'AI 识别',
}

const items = ref<ContentTypeReviewItem[]>([])
const total = ref(0)
const stats = ref<ContentTypeReviewStats>({
  total: 0, counts: {finished: 0, process: 0, product: 0, unrelated: 0, unknown: 0},
  has_face: 0, qualified: 0, manual: 0, pending_review: 0, auto_corrected: 0,
})
const selected = ref('review')
const page = ref(1)
const pageSize = 24
const busy = ref(false)
const error = ref('')
const writesEnabled = ref(true)
const imageUrl = (sha: string) => '/api/images/' + encodeURIComponent(sha)

async function load() {
  busy.value = true
  error.value = ''
  try {
    const [queue, skill] = await Promise.all([
      fetchContentTypeQueue(selected.value, pageSize, (page.value - 1) * pageSize),
      fetch('/api/recognition/skill').then((r) => r.ok ? r.json() : {writes_enabled: true}).catch(() => ({writes_enabled: true})),
    ])
    items.value = queue.items || []
    total.value = queue.total || 0
    stats.value = queue.stats || stats.value
    writesEnabled.value = skill?.writes_enabled !== false
  } catch (exception) {
    error.value = describeReviewError(exception)
  } finally {
    busy.value = false
  }
}

function changeFilter() {
  page.value = 1
  void load()
}

function changePage(value: number) {
  page.value = value
  void load()
}

function contentText(value: string) {
  return zh(value || 'unknown')
}

function sourceText(item: ContentTypeReviewItem) {
  if (item.status === 'manual') return SOURCE_LABELS[item.content_type_source] || SOURCE_LABELS.manual
  return SOURCE_LABELS[item.content_type_source || ''] || 'AI 识别'
}

function textLabel(item: ContentTypeReviewItem) {
  const text = String(item.text || '').trim()
  if (text) return text
  return item.text_source === 'unavailable' ? '本机未启用文字识别' : '无可见文字'
}

const dialogOpen = ref(false)
const current = ref<ContentTypeReviewItem | null>(null)
const decisionType = ref<ContentTypeValue>('unknown')
const decisionHasFace = ref(false)
const note = ref('')
const saving = ref(false)

function open(item: ContentTypeReviewItem) {
  current.value = item
  decisionType.value = item.content_type
  decisionHasFace.value = item.has_face
  note.value = ''
  dialogOpen.value = true
}

const predictedQualified = computed(() =>
  decisionType.value === 'finished' && !decisionHasFace.value)

async function submit() {
  if (!current.value || saving.value) return
  if (!writesEnabled.value) {
    ElMessage.warning('写操作未开启，请开启本地写入后重试')
    return
  }
  saving.value = true
  try {
    const result = await submitContentTypeReview(current.value.image_sha, {
      content_type: decisionType.value,
      has_face: decisionHasFace.value,
      note: note.value || undefined,
    })
    ElMessage.success(result.qualified ? '已保存：该素材为合格图片' : '已保存：该素材不计入合格图片')
    dialogOpen.value = false
    await load()
  } catch (exception) {
    ElMessage.error('提交失败：' + describeReviewError(exception))
  } finally {
    saving.value = false
  }
}

onMounted(load)
defineExpose({load, open, submit, items, total, stats, selected, decisionType, decisionHasFace})
</script>

<template>
  <div class="panel content-type-review">
    <el-alert type="info" :closable="false" show-icon class="rule-alert"
              title="合格图片 = 内容类型「美甲成品」且未检出人脸">
      只有合格图片才允许上传云端并在小程序展示；制作过程、美甲产品、无关内容、未知以及含人脸的素材不计入合格图片。
      识别依据包含素材描述、视觉判断依据、图片文字与是否有人脸；能由识别依据确定的内容类型会自动纠正，
      本页只展示确实无法判断内容类型的素材，无需逐个手动修改。
    </el-alert>

    <div class="toolbar">
      <el-select v-model="selected" style="width:150px" @change="changeFilter">
        <el-option v-for="option in FILTERS" :key="option.value" :label="option.label" :value="option.value" />
      </el-select>
      <el-tag type="warning" size="small">当前筛选 {{ total }} 条</el-tag>
      <el-tag type="success" size="small">合格 {{ stats.qualified }} 张</el-tag>
      <el-tag type="info" size="small">待复核 {{ stats.pending_review }} 条</el-tag>
      <el-tag v-if="stats.auto_corrected" type="success" size="small">已自动纠偏 {{ stats.auto_corrected }} 条</el-tag>
      <el-tag v-if="stats.has_face" type="danger" size="small">含人脸 {{ stats.has_face }} 张</el-tag>
      <el-tag size="small">已人工复核 {{ stats.manual }} 条</el-tag>
      <el-button size="small" :loading="busy" @click="load">刷新</el-button>
    </div>

    <el-alert v-if="!writesEnabled" type="warning" show-icon :closable="false" title="识别写操作未开启">
      复核提交会被拒绝。请以 <code>NAIL_MEDIA_ENABLE_WRITES=1</code> 重启后端后再试。
    </el-alert>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="busy" :data="items" size="small" row-key="image_sha"
              :empty-text="selected === 'review' ? '内容类型均已自动判定，暂无需人工复核' : '当前筛选下没有素材'">
      <el-table-column label="图片" width="92">
        <template #default="scope">
          <el-image :src="imageUrl(scope.row.image_sha)" fit="cover"
                    :preview-src-list="[imageUrl(scope.row.image_sha)]" preview-teleported
                    style="width:64px;height:64px;border-radius:6px" />
        </template>
      </el-table-column>
      <el-table-column label="当前内容类型" width="150">
        <template #default="scope">
          <el-tag size="small" :type="scope.row.content_type === 'finished' ? 'success' : 'warning'">
            {{ contentText(scope.row.content_type) }}
          </el-tag>
          <div class="muted source-line">{{ sourceText(scope.row) }}</div>
        </template>
      </el-table-column>
      <el-table-column label="是否有人脸" width="100">
        <template #default="scope">
          <el-tag size="small" :type="scope.row.has_face ? 'danger' : 'info'" effect="plain">
            {{ scope.row.has_face ? '有人脸' : '无人脸' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="是否合格" width="100">
        <template #default="scope">
          <el-tag size="small" :type="scope.row.qualified ? 'success' : 'info'">
            {{ scope.row.qualified ? '合格' : '不合格' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="识别依据" min-width="320">
        <template #default="scope">
          <div class="evidence-line"><span class="evidence-key">素材描述：</span>{{ scope.row.description || '—' }}</div>
          <div class="evidence-line"><span class="evidence-key">视觉依据：</span>{{ scope.row.visual_evidence || '—' }}</div>
          <div class="evidence-line"><span class="evidence-key">图片文字：</span>{{ textLabel(scope.row) }}</div>
          <div v-if="scope.row.review_reasons.length" class="evidence-line">
            <span class="evidence-key">复核原因：</span>
            <el-tag v-for="reason in scope.row.review_reasons" :key="reason" size="small" type="warning" class="tag-gap">
              {{ zh(reason) }}
            </el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="90" fixed="right">
        <template #default="scope">
          <el-button link type="primary" @click="open(scope.row)">复核</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination v-if="total > pageSize" v-model:current-page="page" :page-size="pageSize" :total="total"
                   layout="prev, pager, next" class="review-pager" @current-change="changePage" />

    <el-dialog v-model="dialogOpen" append-to-body :title="'内容类型复核'"
               width="min(600px,92vw)" class="workspace-dialog">
      <template v-if="current">
        <el-image :src="imageUrl(current.image_sha)" fit="contain"
                  :preview-src-list="[imageUrl(current.image_sha)]" preview-teleported
                  class="review-image" />
        <el-descriptions :column="1" border size="small" class="info-block">
          <el-descriptions-item label="当前内容类型">
            {{ contentText(current.content_type) }}（{{ sourceText(current) }}）
          </el-descriptions-item>
          <el-descriptions-item label="是否有人脸">
            {{ current.has_face ? '有人脸' : '无人脸' }}
          </el-descriptions-item>
          <el-descriptions-item label="图片文字">
            <span class="image-text">{{ textLabel(current) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="素材描述">{{ current.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="视觉判断依据">{{ current.visual_evidence || '—' }}</el-descriptions-item>
          <el-descriptions-item v-if="current.review_reasons.length" label="复核原因">
            <el-tag v-for="reason in current.review_reasons" :key="reason" size="small" type="warning" class="tag-gap">
              {{ zh(reason) }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <el-form label-position="top">
          <el-form-item label="人工判定内容类型" required>
            <el-select v-model="decisionType" style="width:100%">
              <el-option v-for="value in CONTENT_TYPES" :key="value" :label="contentText(value)" :value="value" />
            </el-select>
          </el-form-item>
          <el-form-item label="是否有人脸">
            <el-switch v-model="decisionHasFace" active-text="有人脸" inactive-text="无人脸" />
            <span class="muted face-hint">有人脸的素材不计入合格图片，也不会上传云端/在小程序展示</span>
          </el-form-item>
          <el-form-item label="复核备注">
            <el-input v-model="note" type="textarea" :rows="2" maxlength="300" show-word-limit
                      placeholder="例如：画面中有甲油瓶正在涂抹，应为制作过程" />
          </el-form-item>
        </el-form>
        <el-alert :type="predictedQualified ? 'success' : 'info'" :closable="false" show-icon
                  :title="predictedQualified ? '保存后：合格图片（可上传云端/小程序展示）' : '保存后：不计入合格图片（不会上传云端/小程序展示）'" />
      </template>
      <template #footer>
        <el-button :disabled="saving" @click="dialogOpen=false">取消</el-button>
        <el-button type="primary" :loading="saving" :disabled="!writesEnabled" @click="submit">提交复核</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.rule-alert { margin-bottom: 12px; }
.source-line { font-size: 12px; margin-top: 4px; }
.evidence-line { line-height: 1.6; word-break: break-word; }
.evidence-key { color: #625a6b; }
.image-text { white-space: pre-wrap; word-break: break-word; }
.tag-gap { margin: 0 6px 4px 0; }
.review-pager { margin-top: 12px; justify-content: flex-end; }
.review-image { width: 100%; max-height: 220px; margin-bottom: 12px; }
.info-block { margin-bottom: 12px; }
.face-hint { margin-left: 10px; font-size: 12px; }
</style>
