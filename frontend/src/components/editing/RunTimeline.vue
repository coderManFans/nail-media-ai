<script setup lang="ts">
/** 任务列表：成功/失败/取消数、可读错误文案、步骤进度、取消与重试（EDIT1-BR-008）。 */
import {computed} from 'vue'
import type {EditingTask} from '../../api/editing'
import {
  ERROR_CODE_LABELS,
  TASK_STATUS_LABELS,
  TOOL_LABELS,
  useEditing,
} from '../../composables/useEditing'

const props = defineProps<{
  tasks: EditingTask[]
  activeTask: EditingTask | null
  busy: boolean
  actionBusy: boolean
  error: string
  selectedSha: string
}>()
const emit = defineEmits<{
  (e: 'open', taskId: string): void
  (e: 'cancel', taskId: string): void
  (e: 'retry', runId: string): void
}>()

const {taskCounts} = useEditing()

function counts(task: EditingTask) {
  return taskCounts(task)
}
function statusLabel(status: string): string {
  return TASK_STATUS_LABELS[status] || '未知状态'
}
function statusTone(status: string): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  if (status === 'SUCCEEDED') return 'success'
  if (status === 'PARTIAL') return 'warning'
  if (status === 'FAILED') return 'danger'
  if (status === 'RUNNING' || status === 'QUEUED') return 'primary'
  return 'info'
}
function errorLabel(code?: string | null): string {
  if (!code) return ''
  return ERROR_CODE_LABELS[code] || '处理未完成'
}
function toolLabel(toolId: string): string {
  return TOOL_LABELS[toolId] || '处理步骤'
}
function canCancel(task: EditingTask): boolean {
  return ['QUEUED', 'RUNNING'].includes(task.status)
}
function canRetry(status: string): boolean {
  return ['FAILED', 'CANCELLED'].includes(status)
}
function createdText(task: EditingTask): string {
  if (!task.created_at) return '—'
  const date = new Date(task.created_at)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {hour12: false})
}
const rows = computed(() => props.tasks)
</script>

<template>
  <div class="run-timeline">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/>
    <el-empty v-if="!rows.length && !busy" description="还没有加工任务"/>
    <el-table v-else :data="rows" size="small" v-loading="busy" @row-click="(row: EditingTask) => emit('open', row.id)">
      <el-table-column label="提交时间" width="170">
        <template #default="scope">{{ createdText(scope.row) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="110">
        <template #default="scope">
          <el-tag size="small" :type="statusTone(scope.row.status)">{{ statusLabel(scope.row.status) }}</el-tag>
          <el-tag v-if="scope.row.cancel_requested && canCancel(scope.row)" size="small" type="warning"
                  effect="plain">取消中</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="运行结果" min-width="200">
        <template #default="scope">
          <span>成功 {{ counts(scope.row).succeeded }}</span>
          <span class="dot">·</span>
          <span>失败 {{ counts(scope.row).failed }}</span>
          <span class="dot">·</span>
          <span>已取消 {{ counts(scope.row).cancelled }}</span>
          <span v-if="counts(scope.row).running" class="dot">·</span>
          <span v-if="counts(scope.row).running">处理中 {{ counts(scope.row).running }}</span>
          <span v-if="counts(scope.row).queued" class="dot">·</span>
          <span v-if="counts(scope.row).queued">排队 {{ counts(scope.row).queued }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="150">
        <template #default="scope">
          <el-button v-if="canCancel(scope.row)" link type="warning" size="small"
                     :loading="actionBusy" @click.stop="emit('cancel', scope.row.id)">取消任务</el-button>
          <el-button link type="primary" size="small" @click.stop="emit('open', scope.row.id)">查看步骤</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="activeTask" class="task-detail">
      <h4>任务步骤（{{ statusLabel(activeTask.status) }}）</h4>
      <div v-for="run in activeTask.runs || []" :key="run.id" class="run-block">
        <div class="run-head">
          <el-tag size="small" :type="statusTone(run.status)">{{ statusLabel(run.status) }}</el-tag>
          <span class="muted">原图 {{ (run.source_sha || '').slice(0, 12) }}</span>
          <span v-if="errorLabel(run.error_code)" class="run-error">{{ errorLabel(run.error_code) }}</span>
          <el-button v-if="canRetry(run.status)" size="small" :loading="actionBusy"
                     @click="emit('retry', run.id)">重试该运行</el-button>
        </div>
        <el-steps :active="(run.steps || []).length" align-center finish-status="success" class="run-steps">
          <el-step v-for="step in run.steps || []" :key="step.step_no"
                   :title="toolLabel(step.tool_id)"
                   :description="statusLabel(step.status) + (step.attempts && step.attempts > 1 ? '（第 ' + step.attempts + ' 次尝试）' : '')"/>
        </el-steps>
      </div>
      <p v-if="!(activeTask.runs || []).length" class="muted">该任务还在排队，还没有运行记录</p>
    </div>
  </div>
</template>

<style scoped>
.run-timeline{display:flex;flex-direction:column;gap:12px;min-width:0}
.dot{margin:0 6px;color:#b7b1bf}
.task-detail{border-top:1px solid #ececf0;padding-top:12px}
.task-detail h4{margin:0 0 10px;font-size:14px;color:#514057}
.run-block{border:1px solid #ebe7ee;border-radius:10px;padding:12px;margin-bottom:10px}
.run-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.run-error{color:#b04a4a;font-size:12px}
.run-steps{margin-top:6px}
@media(max-width:700px){.run-steps{display:none}}
</style>
