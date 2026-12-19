<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {ElMessage} from 'element-plus'
import {describeError, fetchRuns, fetchSkill, runRecognition, type RecognitionRun, type SkillStatus} from '../../api/recognition'

const props = defineProps<{ imageSha: string }>()

const skill = ref<SkillStatus | null>(null)
const result = ref<RecognitionRun | null>(null)
const history = ref<RecognitionRun[]>([])
const busy = ref(false)
const error = ref('')
const showTechnical = ref('')

const ready = computed(() => !!skill.value?.ready)
const writesEnabled = computed(() => skill.value?.writes_enabled !== false)
const canRun = computed(() => !!props.imageSha && ready.value && writesEnabled.value)
const assetCount = computed(() => skill.value?.assets?.length ?? 0)
const approvedCount = computed(() => skill.value?.assets?.filter((item) => item.approved).length ?? 0)
const skillHint = computed(() => {
  if (!skill.value) return '正在读取识别资源'
  if (!skill.value.ready) return '识别资源不可用：' + (skill.value.detail || skill.value.code || '未知原因')
  return '识别资源就绪 v' + skill.value.version + ' · ' + skill.value.files + ' 个文件'
})

const ratioText = computed(() => {
  if (!result.value) return '—'
  return result.value.ratio == null ? '不可测量' : result.value.ratio.toFixed(2)
})
const shapeText = computed(() => result.value?.shape || '—')
const lengthText = computed(() => result.value?.length || '—')
const visibleText = computed(() => (result.value?.visible_nails == null ? '—' : result.value.visible_nails + ' 个'))

async function loadSkill() {
  try {
    skill.value = await fetchSkill()
  } catch (exception) {
    skill.value = {ready: false, code: 'REQUEST_FAILED', detail: describeError(exception)}
  }
}

async function loadHistory() {
  if (!props.imageSha) {
    history.value = []
    result.value = null
    return
  }
  try {
    const data = await fetchRuns(props.imageSha)
    history.value = data.items
    result.value = data.items[0] ?? null
  } catch (exception) {
    error.value = describeError(exception)
  }
}

async function run() {
  if (!props.imageSha || busy.value) return
  busy.value = true
  error.value = ''
  try {
    result.value = await runRecognition(props.imageSha)
    ElMessage.success(result.value.status === 'success' ? '识别完成，可入库为候选' : '识别完成，需要人工审核')
    await loadHistory()
  } catch (exception) {
    error.value = '识别失败：' + describeError(exception)
  } finally {
    busy.value = false
  }
}

function formatTime(value: number | null) {
  return value ? new Date(value * 1000).toLocaleString('zh-CN') : '—'
}

watch(() => props.imageSha, () => { error.value = ''; void loadHistory() }, {immediate: true})
void loadSkill()

defineExpose({run, loadHistory, loadSkill})
</script>

<template>
  <div class="panel recognition-panel">
    <div class="toolbar">
      <h3>甲型甲长专项识别</h3>
      <el-tag :type="ready ? 'success' : 'warning'" size="small">{{ ready ? '资源就绪' : '资源不可用' }}</el-tag>
      <span class="muted">{{ skillHint }}</span>
      <el-button type="primary" size="small" :disabled="!canRun" :loading="busy" @click="run">运行识别</el-button>
    </div>
    <p class="muted">识别结果仅作候选，需人工确认；本页不展示模型自评置信度，也不代表准确率。</p>

    <el-alert v-if="ready && !writesEnabled" type="warning" show-icon :closable="false"
              title="识别写操作未开启">
      <template #default>后端未开启本地写入，运行识别会被拒绝。请以 NAIL_MEDIA_ENABLE_WRITES=1 重启后端服务后刷新本页。</template>
    </el-alert>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false">
      <template #default>请确认后端已重启到最新版本、本地模型服务可用、素材存在且识别资源包完整。</template>
    </el-alert>

    <el-alert v-if="!imageSha" title="请选择素材后运行识别" type="info" show-icon :closable="false" />

    <template v-if="imageSha">
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="识别状态">
          <el-tag v-if="result" :type="result.status === 'success' ? 'success' : result.status === 'review' ? 'warning' : 'danger'">
            {{ result.status_label }}
          </el-tag>
          <span v-else>尚未运行</span>
        </el-descriptions-item>
        <el-descriptions-item label="可见指甲">{{ visibleText }}</el-descriptions-item>
        <el-descriptions-item label="甲型">{{ shapeText }}</el-descriptions-item>
        <el-descriptions-item label="甲长">{{ lengthText }}</el-descriptions-item>
        <el-descriptions-item label="游离缘比例">{{ ratioText }}</el-descriptions-item>
        <el-descriptions-item label="审核原因">
          <template v-if="result && result.review_reasons.length">
            <el-tag v-for="reason in result.review_reasons" :key="reason.code" type="warning" size="small" class="tag-gap">
              {{ reason.label }}
            </el-tag>
          </template>
          <span v-else>无</span>
        </el-descriptions-item>
        <el-descriptions-item label="甲型依据" :span="2">{{ result?.shape_evidence || '—' }}</el-descriptions-item>
        <el-descriptions-item label="甲长依据" :span="2">{{ result?.length_evidence || '—' }}</el-descriptions-item>
        <el-descriptions-item label="校验问题" :span="2">
          <template v-if="result && result.issues.length">
            <el-tag v-for="issue in result.issues" :key="issue.code" type="danger" size="small" class="tag-gap">
              {{ issue.label }}
            </el-tag>
          </template>
          <span v-else>无</span>
        </el-descriptions-item>
        <el-descriptions-item v-if="result?.error" label="失败原因" :span="2">{{ result.error }}</el-descriptions-item>
      </el-descriptions>

      <el-collapse v-if="result" v-model="showTechnical" class="technical">
        <el-collapse-item title="技术详情（只读）" name="technical">
          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item label="运行编号">{{ result.run_id }}</el-descriptions-item>
            <el-descriptions-item label="模型">{{ result.model }}</el-descriptions-item>
            <el-descriptions-item label="识别策略版本">{{ result.strategy_version }}</el-descriptions-item>
            <el-descriptions-item label="运行时间">{{ formatTime(result.created) }}</el-descriptions-item>
            <el-descriptions-item label="参考图">{{ assetCount }} 张（已核准 {{ approvedCount }} 张）</el-descriptions-item>
          </el-descriptions>
        </el-collapse-item>
      </el-collapse>

      <h4>最近识别记录</h4>
      <el-table v-if="history.length" :data="history" size="small">
        <el-table-column label="时间" width="180">
          <template #default="scope">{{ formatTime(scope.row.created) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="scope">
            <el-tag :type="scope.row.status === 'success' ? 'success' : scope.row.status === 'review' ? 'warning' : 'danger'" size="small">
              {{ scope.row.status_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="shape" label="甲型" width="110" />
        <el-table-column prop="length" label="甲长" width="110" />
        <el-table-column label="审核原因" min-width="200">
          <template #default="scope">{{ scope.row.review_reasons.map((item: any) => item.label).join('；') || '无' }}</template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="暂无识别记录" />
    </template>
  </div>
</template>

<style scoped>
.tag-gap { margin: 0 6px 6px 0; }
.technical { margin-top: 16px; }
</style>
