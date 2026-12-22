<script setup lang="ts">
import {computed, ref} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {zh} from '../labels'

const {provenance, provenanceTotal, busy, schema, formTags, saveReview, selected, imageUrl, cloudBusy, cloudUpload, cloudDeleteAssets, interactionFor} = useWorkspace()
const viewerUrl = ref('')

// 用户互动热度（匿名汇总，来自小程序端上报 + 工作台定时同步）。与 AI 标签完全分开。
const interaction = computed(() => selected.value ? interactionFor(selected.value.image_sha) : null)
const reactionRows = computed(() => {
  const r = interaction.value?.reactions || {}
  return [
    {label: '喜欢', count: r.like || 0},
    {label: '不喜欢', count: r.dislike || 0},
    {label: '好看', count: r.pretty || 0},
    {label: '不好看', count: r.ugly || 0},
  ]
})
const userTagRows = computed(() => {
  const tags = interaction.value?.userTags || {}
  return Object.entries(tags).map(([tag, count]) => ({tag, count: Number(count) || 0}))
                    .sort((a, b) => b.count - a.count)
})

// 只读/技术字段只在下方信息区展示；值仍保留在 formTags 中，保存时不丢失、不覆盖。
// text（图片文字）是只读产物：由打标模型抄写，不允许人工编辑，也不参与标签保存
const READONLY_KEYS = ['confidence', 'inference_confidence', 'inference_evidence',
  'visual_evidence', 'style_evidence', 'description', 'is_nail_art', 'text']
const editableSchema = computed(() =>
  Object.fromEntries(Object.entries(schema.value).filter(([key]) => !READONLY_KEYS.includes(key))))

// 列表卡片不再展示这些字段，统一在这里呈现（UI-001：结构化展示，不显示原始值）
const statusText = computed(() => zh(selected.value?.status) || '—')
const collectedText = computed(() => {
  const value = selected.value?.collected_at
  if (!value) return '—'
  const date = new Date(value > 1e12 ? value : value * 1000)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {hour12: false})
})

const nailArtText = computed(() => {
  const value = formTags.value?.is_nail_art
  return value === true ? '是' : value === false ? '否' : '—'
})

// 图片里没有文字是常见情况，不能显示成空、null 或原始 JSON
const imageText = computed(() => {
  const text = String(formTags.value?.text ?? '').trim()
  if (text) return text
  // OCR 没跑到 ≠ 这张图没有文字，两种状态必须分开说
  return formTags.value?.text_source === 'unavailable' ? '本机未启用文字识别' : '无可见文字'
})
const sourceUrl = computed(() => String(selected.value?.source_url ?? '').trim())
const sourceLabel = computed(() => {
  if (!sourceUrl.value) return '—'
  try {
    const url = new URL(sourceUrl.value)
    return url.hostname === 'www.xiaohongshu.com' || url.hostname === 'xiaohongshu.com'
      ? '小红书原帖' : '抖音原帖'
  } catch { return '原始链接' }
})

const styleEvidenceRows = computed(() => {
  const value = formTags.value?.style_evidence
  if (!value) return []
  if (typeof value === 'string') return [{style: '整体', text: value}]
  return Object.entries(value).map(([style, text]) => ({style: zh(style), text: String(text || '—')}))
})

</script>

<template>
  <el-dialog append-to-body class="workspace-dialog asset-dialog" :model-value="!!selected" title="素材详情"
             width="min(720px,90vw)" @close="selected=null">
    <template v-if="selected">
      <!-- 保持原有展示尺寸；点击才打开全屏预览 -->
      <img class="detail" :src="imageUrl(selected.image_sha)" alt="美甲素材，点击放大"
           @click="viewerUrl = imageUrl(selected.image_sha)"/>
      <el-image-viewer v-if="viewerUrl" :url-list="[viewerUrl]" :z-index="3000"
                       hide-on-click-modal @close="viewerUrl=''"/>

      <div class="tag-form-grid">
        <div v-for="(spec,key) in editableSchema" :key="key" class="tag-form-field">
          <label>{{ zh(String(key)) }}</label>
          <el-select v-if="spec.enum||spec.items?.enum" v-model="formTags[key]" :multiple="!!spec.items"
                     placeholder="请选择" style="width:100%">
            <el-option v-for="value in (spec.enum||spec.items.enum)" :key="value" :value="value" :label="zh(value)"/>
          </el-select>
          <el-switch v-else-if="spec.type==='boolean'" v-model="formTags[key]" active-text="是" inactive-text="否"/>
          <el-input-number v-else-if="spec.type==='number'" v-model="formTags[key]" :min="0" :max="1" :step="0.05"/>
          <el-input v-else-if="spec.type==='string'" v-model="formTags[key]"/>
        </div>
      </div>

      <h4 class="section-title">用户互动热度（来自小程序匿名汇总）</h4>
      <template v-if="interaction">
        <el-descriptions class="info-block" :column="3" border size="small">
          <el-descriptions-item label="热度总分">{{ interaction.heat ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="收藏">{{ interaction.favs ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="平均评分">{{ interaction.rateCount ? interaction.rateAvg + ' 分（' + interaction.rateCount + ' 人）' : '暂无评分' }}</el-descriptions-item>
        </el-descriptions>
        <div class="reaction-row">
          <span v-for="row in reactionRows" :key="row.label" class="reaction-chip">{{ row.label }} {{ row.count }}</span>
        </div>
        <h5 class="sub-title">用户反馈标签（独立于 AI 识别标签）</h5>
        <div v-if="userTagRows.length" class="user-tag-row">
          <span v-for="row in userTagRows" :key="row.tag" class="user-tag-chip">{{ row.tag }} ×{{ row.count }}</span>
        </div>
        <div v-else class="empty-hint">暂无用户反馈标签</div>
      </template>
      <div v-else class="empty-hint">暂无互动数据（小程序端产生互动并同步后显示）</div>

      <h4 class="section-title">素材信息与识别依据（只读）</h4>
      <el-descriptions class="info-block" :column="1" border size="small">
        <el-descriptions-item label="识别状态">{{ statusText }}</el-descriptions-item>
        <el-descriptions-item label="最近采集">{{ collectedText }}</el-descriptions-item>
        <el-descriptions-item label="是否为美甲内容">{{ nailArtText }}</el-descriptions-item>
        <el-descriptions-item label="图片文字"><span class="image-text">{{ imageText }}</span></el-descriptions-item>
        <el-descriptions-item label="来源链接">
          <a v-if="sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer">{{ sourceLabel }}</a>
          <span v-else>—</span>
        </el-descriptions-item>
        <el-descriptions-item label="素材描述">{{ formTags.description || '—' }}</el-descriptions-item>
        <el-descriptions-item label="视觉判断依据">{{ formTags.visual_evidence || '—' }}</el-descriptions-item>
        <el-descriptions-item label="款式判断依据">
          <template v-if="styleEvidenceRows.length">
            <div v-for="row in styleEvidenceRows" :key="row.style">{{ row.style }}：{{ row.text }}</div>
          </template>
          <span v-else>—</span>
        </el-descriptions-item>
      </el-descriptions>

      <h4 class="section-title">采集来源（最近 24 条，共 {{ provenanceTotal }} 条）</h4>
      <el-table :data="provenance" empty-text="历史来源未知" size="small">
        <el-table-column label="平台">
          <template #default="scope">{{ zh(scope.row.platform) }}</template>
        </el-table-column>
        <el-table-column prop="keyword" label="关键词"/>
        <el-table-column label="采集时间">
          <template #default="scope">{{ new Date(scope.row.collected_at*1000).toLocaleString('zh-CN') }}</template>
        </el-table-column>
        <el-table-column label="来源域名">
          <template #default="scope">{{ scope.row.source_domain || '未知' }}</template>
        </el-table-column>
      </el-table>
    </template>
    <template #footer>
      <el-button @click="selected=null">取消</el-button>
      <el-button :loading="cloudBusy" :disabled="!selected" @click="cloudUpload(selected?[selected.image_sha]:[])">上传到云端</el-button>
      <el-button type="danger" plain :loading="cloudBusy" :disabled="!selected" @click="cloudDeleteAssets(selected?[selected.image_sha]:[])">删除云端与小程序端</el-button>
      <el-button type="primary" :loading="busy" @click="saveReview">保存人工标签</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.section-title { margin: 20px 0 8px; font-size: 14px; color: #625a6b; }
.sub-title { margin: 12px 0 6px; font-size: 13px; color: #625a6b; font-weight: 500; }
.info-block { margin-bottom: 8px; }
.image-text { white-space: pre-wrap; word-break: break-word; }
.reaction-row, .user-tag-row { display: flex; flex-wrap: wrap; gap: 6px; }
.reaction-chip, .user-tag-chip { padding: 2px 9px; border-radius: 12px; background: #f3eef8; color: #6b5784; font-size: 12px; }
.user-tag-chip { background: #eef4fb; color: #4a6a8a; }
.empty-hint { color: #9a94a3; font-size: 12px; padding: 4px 0 8px; }
</style>
