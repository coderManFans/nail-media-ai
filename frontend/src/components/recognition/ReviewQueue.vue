<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {ElMessage} from 'element-plus'
import {describeError, fetchQueue, fetchSkill, submitReview, type RecognitionRun, type ReviewDecision} from '../../api/recognition'

const SHAPES = ['短圆甲', '圆甲', '杏仁甲', '方甲', '方圆甲', '尖甲', '棺材甲', '未知']
const LENGTHS = ['短甲', '中长甲', '长甲', '未知']

const items = ref<RecognitionRun[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 10
const busy = ref(false)
const error = ref('')
const dialogOpen = ref(false)
const current = ref<RecognitionRun | null>(null)
const decision = ref<ReviewDecision>('accepted')
const shape = ref('未知')
const length = ref('未知')
const note = ref('')
const writesEnabled = ref(true)

const dialogTitle = computed(() => current.value ? '复核：' + (current.value.shape || '未知') + ' / ' + (current.value.length || '未知') : '复核')
const needsManual = computed(() => decision.value === 'corrected')

function formatTime(value: number | null) {
  if (!value) return '—'
  const date = new Date(value * 1000)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {hour12: false})
}

async function load() {
  busy.value = true
  error.value = ''
  try {
    const data = await fetchQueue(pageSize, (page.value - 1) * pageSize)
    items.value = data.items
    total.value = data.total
    try {
      writesEnabled.value = (await fetchSkill()).writes_enabled !== false
    } catch {
      writesEnabled.value = false
    }
  } catch (exception) {
    error.value = describeError(exception)
  } finally {
    busy.value = false
  }
}

function open(item: RecognitionRun) {
  current.value = item
  decision.value = item.status === 'failed' ? 'corrected' : 'corrected'
  shape.value = item.shape && item.shape !== '未知' ? item.shape : '未知'
  length.value = item.length && item.length !== '未知' ? item.length : '未知'
  note.value = ''
  dialogOpen.value = true
}

async function submit() {
  if (!current.value || busy.value) return
  if (needsManual.value && (shape.value === '未知' || length.value === '未知')) {
    ElMessage.warning('修正时请给出明确的甲型与甲长；无法判定请选择驳回')
    return
  }
  busy.value = true
  try {
    await submitReview(current.value.run_id, {
      decision: decision.value,
      nail_shape: needsManual.value ? shape.value : null,
      nail_length: needsManual.value ? length.value : null,
      note: note.value || undefined,
    })
    ElMessage.success('复核已提交')
    dialogOpen.value = false
    await load()
  } catch (exception) {
    error.value = describeError(exception)
  } finally {
    busy.value = false
  }
}

onMounted(load)
defineExpose({load, open, submit, items, total, page})
</script>

<template>
  <div class="panel">
    <div class="toolbar">
      <h3>待复核结果</h3>
      <el-tag type="warning" size="small">共 {{ total }} 条</el-tag>
      <el-button size="small" :loading="busy" @click="load">刷新</el-button>
    </div>
    <el-alert v-if="!writesEnabled" type="warning" show-icon :closable="false" title="识别写操作未开启">
      复核提交会被拒绝。请以 <code>NAIL_MEDIA_ENABLE_WRITES=1</code> 重启后端后再试。
    </el-alert>
    <p class="muted">这里只列出识别失败或甲型/甲长未知的结果；复核后从队列移除，原始识别记录保持不变。</p>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
    <el-table v-loading="busy" :data="items" size="small" row-key="run_id" @row-click="open">
      <el-table-column label="图片" width="92">
        <template #default="scope">
          <el-image :src="'/api/images/' + scope.row.image_sha" fit="cover"
                    :preview-src-list="['/api/images/' + scope.row.image_sha]" preview-teleported
                    style="width: 64px; height: 64px; border-radius: 6px" />
        </template>
      </el-table-column>
      <el-table-column label="识别时间" width="170">
        <template #default="scope">{{ formatTime(scope.row.created) }}</template>
      </el-table-column>
      <el-table-column label="结果" width="120">
        <template #default="scope">
          <el-tag :type="scope.row.status === 'failed' ? 'danger' : 'warning'" size="small">
            {{ scope.row.status_label }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="甲型" width="100">
        <template #default="scope">{{ scope.row.shape || '—' }}</template>
      </el-table-column>
      <el-table-column label="甲长" width="100">
        <template #default="scope">{{ scope.row.length || '—' }}</template>
      </el-table-column>
      <el-table-column label="需复核原因" min-width="220">
        <template #default="scope">
          <el-tag v-for="issue in scope.row.issues" :key="issue.code" type="danger" size="small" class="tag-gap">
            {{ issue.label }}
          </el-tag>
          <el-tag v-for="reason in scope.row.review_reasons" :key="reason.code" type="warning" size="small" class="tag-gap">
            {{ reason.label }}
          </el-tag>
          <span v-if="!scope.row.issues.length && !scope.row.review_reasons.length">结果为未知</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="scope">
          <el-button link type="primary" :disabled="!writesEnabled" @click.stop="open(scope.row)">复核</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-if="!busy && !items.length" description="没有待复核结果" />
    <el-pagination v-if="total > pageSize" v-model:current-page="page" :page-size="pageSize" :total="total"
                   layout="prev, pager, next" class="queue-pager" @current-change="load" />

    <el-dialog v-model="dialogOpen" append-to-body class="workspace-dialog" :title="dialogTitle"
               width="min(520px,92vw)">
      <el-form label-position="top">
        <el-form-item label="复核结论">
          <el-radio-group v-model="decision">
            <el-radio value="corrected">人工修正</el-radio>
            <el-radio value="rejected">无法判定（驳回）</el-radio>
          </el-radio-group>
        </el-form-item>
        <template v-if="needsManual">
          <el-form-item label="甲型" required>
            <el-select v-model="shape" style="width:100%">
              <el-option v-for="item in SHAPES" :key="item" :label="item" :value="item" />
            </el-select>
          </el-form-item>
          <el-form-item label="甲长" required>
            <el-select v-model="length" style="width:100%">
              <el-option v-for="item in LENGTHS" :key="item" :label="item" :value="item" />
            </el-select>
          </el-form-item>
        </template>
        <el-form-item label="备注">
          <el-input v-model="note" type="textarea" :rows="2" maxlength="300" show-word-limit
                    placeholder="例如：甲缘被手指遮挡，按可见部分判为方圆甲" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!writesEnabled" @click="submit">提交复核</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.tag-gap { margin: 0 6px 6px 0; }
.queue-pager { margin-top: 12px; justify-content: flex-end; }
</style>
