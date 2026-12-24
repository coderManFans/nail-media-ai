<script setup lang="ts">
/** 成品版本与审核（EDIT1-BR-008）。切换版本只是查看，不会触发发布；拒绝必须填写原因。 */
import {computed, ref, watch} from 'vue'
import {editingImageUrl, type EditingDerivative} from '../../api/editing'
import {
  PUBLICATION_LABELS,
  REVIEW_LABELS,
  useEditing,
} from '../../composables/useEditing'

const props = defineProps<{
  derivatives: EditingDerivative[]
  selectedId: string
  busy: boolean
  reviewBusy: boolean
  error: string
}>()
const emit = defineEmits<{
  (e: 'select', id: string): void
  (e: 'review', payload: {id: string; decision: 'APPROVED' | 'REJECTED'; reason: string}): void
}>()

const {reviewAction} = useEditing()
const reason = ref('')
const reasonError = ref('')

const selected = computed(() => props.derivatives.find((d) => d.id === props.selectedId) || null)
watch(() => props.selectedId, () => { reason.value = ''; reasonError.value = '' })

const TYPE_LABELS: Record<string, string> = {
  edited: '精修成品',
  upscaled: '超分成品',
  cropped: '裁剪成品',
  preview: '预览图',
}
function typeLabel(value: string): string {
  return TYPE_LABELS[value] || '成品'
}
function reviewLabel(status: string): string {
  return REVIEW_LABELS[status] || '未知状态'
}
function reviewTone(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'APPROVED') return 'success'
  if (status === 'REJECTED') return 'danger'
  if (status === 'PENDING') return 'warning'
  return 'info'
}
function publicationLabel(derivative: EditingDerivative): string {
  if (!derivative.publication_status) return '未发布'
  return PUBLICATION_LABELS[derivative.publication_status] || '发布状态未知'
}
function sizeText(derivative: EditingDerivative): string {
  return derivative.width + ' × ' + derivative.height + ' 像素 · ' +
    Math.max(1, Math.round(derivative.file_size / 1024)) + ' KB'
}

function approve(): void {
  if (!selected.value) return
  reasonError.value = ''
  emit('review', {id: selected.value.id, decision: 'APPROVED', reason: reason.value})
}
async function reject(): Promise<void> {
  if (!selected.value) return
  if (!reason.value.trim()) {
    reasonError.value = '拒绝必须填写原因'
    return
  }
  reasonError.value = ''
  emit('review', {id: selected.value.id, decision: 'REJECTED', reason: reason.value})
}
</script>

<template>
  <div class="derivative-review">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/>
    <el-empty v-if="!derivatives.length && !busy" description="该素材还没有加工成品"/>
    <template v-else>
      <div class="version-strip" v-loading="busy">
        <button v-for="item in derivatives" :key="item.id" type="button" class="version-card"
                :class="{active: item.id === selectedId}" @click="emit('select', item.id)">
          <img :src="editingImageUrl(item.id)" :alt="'第 ' + item.version + ' 版成品缩略图'" loading="lazy"/>
          <span class="version-meta">
            <strong>第 {{ item.version }} 版</strong>
            <el-tag size="small" :type="reviewTone(item.review_status)">{{ reviewLabel(item.review_status) }}</el-tag>
            <small>{{ publicationLabel(item) }}</small>
          </span>
        </button>
      </div>

      <div v-if="selected" class="review-detail">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="版本">第 {{ selected.version }} 版 · {{ typeLabel(selected.derivative_type) }}</el-descriptions-item>
          <el-descriptions-item label="尺寸">{{ sizeText(selected) }}</el-descriptions-item>
          <el-descriptions-item label="审核状态">
            <el-tag size="small" :type="reviewTone(selected.review_status)">{{ reviewLabel(selected.review_status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="发布状态">{{ publicationLabel(selected) }}</el-descriptions-item>
          <el-descriptions-item v-if="selected.review_reason" label="拒绝原因" :span="2">{{ selected.review_reason }}</el-descriptions-item>
        </el-descriptions>

        <div class="review-actions">
          <el-input v-model="reason" placeholder="拒绝原因（拒绝时必填）" maxlength="500" clearable
                    class="reason-input" @keyup.enter="reject"/>
          <el-button type="success" :loading="reviewBusy" :disabled="reviewBusy" @click="approve">批准</el-button>
          <el-button type="danger" plain :loading="reviewBusy" :disabled="reviewBusy" @click="reject">拒绝</el-button>
        </div>
        <p v-if="reasonError" class="review-error">{{ reasonError }}</p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.derivative-review{display:flex;flex-direction:column;gap:12px;min-width:0}
.version-strip{display:flex;gap:10px;overflow-x:auto;padding-bottom:4px;min-height:40px}
.version-card{display:flex;gap:8px;align-items:center;border:1px solid #e5e7eb;border-radius:10px;background:#fff;padding:6px 10px 6px 6px;cursor:pointer;text-align:left}
.version-card.active{border-color:#805779;box-shadow:0 0 0 1px #80577922}
.version-card img{width:48px;height:48px;object-fit:cover;border-radius:6px;display:block;flex:0 0 auto}
.version-meta{display:flex;flex-direction:column;gap:2px;min-width:0}
.version-meta small{font-size:11px;color:#817989}
.review-detail{display:flex;flex-direction:column;gap:10px}
.review-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.reason-input{flex:1;min-width:180px}
.review-error{margin:0;color:#b04a4a;font-size:12px}
</style>
