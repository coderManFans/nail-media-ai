<script setup lang="ts">
import {computed} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {ElMessage} from 'element-plus'
import {zh} from '../labels'

const {provenance, provenanceTotal, busy, schema, formTags, saveReview, selected, imageUrl} = useWorkspace()

// 只读/技术字段只在下方信息区展示；值仍保留在 formTags 中，保存时不丢失、不覆盖。
const READONLY_KEYS = ['confidence', 'inference_confidence', 'inference_evidence',
  'visual_evidence', 'style_evidence', 'description', 'is_nail_art']
const editableSchema = computed(() =>
  Object.fromEntries(Object.entries(schema.value).filter(([key]) => !READONLY_KEYS.includes(key))))

const nailArtText = computed(() => {
  const value = formTags.value?.is_nail_art
  return value === true ? '是' : value === false ? '否' : '—'
})

const styleEvidenceRows = computed(() => {
  const value = formTags.value?.style_evidence
  if (!value) return []
  if (typeof value === 'string') return [{style: '整体', text: value}]
  return Object.entries(value).map(([style, text]) => ({style: zh(style), text: String(text || '—')}))
})

async function retag() {
  if (!selected.value) return
  try {
    const response = await fetch('/api/jobs', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({kind: 'nail_part_review', scope: 'selected', image_sha: selected.value.image_sha, limit: 1, force: true}),
    })
    if (!response.ok) throw new Error('请求失败 ' + response.status)
    ElMessage.success('已启动专项重新识别，请到复核页面查看')
  } catch (exception) {
    console.error(exception)
    ElMessage.error('启动重新识别失败，请确认后端已启动且写操作已开启')
  }
}
</script>

<template>
  <el-dialog append-to-body class="workspace-dialog asset-dialog" :model-value="!!selected" title="素材详情"
             width="min(720px,90vw)" @close="selected=null">
    <template v-if="selected">
      <img class="detail" :src="imageUrl(selected.image_sha)"/>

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

      <h4 class="section-title">素材信息与识别依据（只读）</h4>
      <el-descriptions class="info-block" :column="1" border size="small">
        <el-descriptions-item label="是否为美甲内容">{{ nailArtText }}</el-descriptions-item>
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
      <el-button @click="retag">重新识别手足部位</el-button>
      <el-button @click="selected=null">取消</el-button>
      <el-button type="primary" :loading="busy" @click="saveReview">保存人工标签</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.section-title { margin: 20px 0 8px; font-size: 14px; color: #625a6b; }
.info-block { margin-bottom: 8px; }
</style>
