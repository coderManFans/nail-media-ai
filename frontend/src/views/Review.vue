<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {ElMessage, ElMessageBox} from 'element-plus'
import {useWorkspace} from '../composables/useWorkspace'
import {zh, statusType} from '../labels'

const {error, reviews, imageUrl} = useWorkspace()

const candidates = ref<any[]>([])
const staleTotal = ref(0)
const total = ref(0)
const page = ref(1)
const chosen = ref<any[]>([])
const table = ref<any>(null)
const batchBusy = ref(false)
const busy = ref(false)
const history = ref<any[]>([])
const historyOpen = ref(false)

async function req(path: string, options?: RequestInit) {
  const response = await fetch('/api' + path, options)
  if (!response.ok) throw new Error('请求失败 ' + response.status)
  return response.json()
}

const rowKey = (row: any) => JSON.stringify([row.image_sha, row.source_model, row.review_model])
const actionable = (row: any) => !row.stale
const selectable = (row: any) => actionable(row) && row.state === 'review'
const confirmable = (row: any) =>
  selectable(row) && ['hand', 'foot', 'both'].includes(row.candidate.nail_part)
const confirmCount = computed(() => chosen.value.filter(confirmable).length)

async function refresh() {
  if (batchBusy.value) return
  busy.value = true
  try {
    const result = await req('/nail-part-candidates?limit=24&offset=' + ((page.value - 1) * 24))
    candidates.value = result.items
    total.value = result.total
    staleTotal.value = result.stale_total ?? 0
  } catch (exception) {
    error.value = String(exception)
  } finally {
    busy.value = false
  }
}

function changePage(value: number) {
  page.value = value
  void refresh()
}

async function showHistory(row: any) {
  try {
    history.value = (await req('/nail-part-candidates/' + row.image_sha + '/history')).items
    historyOpen.value = true
  } catch (exception) {
    error.value = String(exception)
  }
}

const decisionRow = ref<any>(null)
const decisionPart = ref('unknown')
const decisionMode = ref('candidate')
const decisionBusy = ref(false)

function confirm(row: any) {
  decisionRow.value = row
  decisionPart.value = row.candidate.nail_part || 'unknown'
  decisionMode.value = confirmable(row) ? 'candidate' : 'manual'
}

async function saveDecision() {
  if (!decisionRow.value || decisionBusy.value) return
  const row = decisionRow.value
  decisionBusy.value = true
  try {
    const params = new URLSearchParams({source_model: row.source_model, review_model: row.review_model})
    if (decisionMode.value === 'manual') params.set('override_part', decisionPart.value)
    await req('/nail-part-candidates/' + row.image_sha + '/confirm?' + params, {method: 'POST'})
    decisionRow.value = null
    ElMessage.success('人工标签已保存')
    await refresh()
  } catch (exception) {
    ElMessage.error('保存失败：候选的原始标签可能已更新，请刷新后重试')
    console.error(exception)
  } finally {
    decisionBusy.value = false
  }
}

const batchManualOpen = ref(false)
const batchPart = ref('')

async function batch(action: string, override?: string) {
  if (batchBusy.value) return
  const rows = chosen.value.filter(action === 'confirm' && !override ? confirmable : selectable).map((row) => ({...row}))
  if (!rows.length) return
  batchBusy.value = true
  try {
    await ElMessageBox.confirm(
      override ? '将 ' + rows.length + ' 条素材部位修改为 ' + zh(override) + '，保留其他原始标签？'
        : '确认' + (action === 'confirm' ? '采用' : '拒绝') + '选中的 ' + rows.length + ' 条候选？', '批量操作')
    batchManualOpen.value = false
    let failures = 0
    for (const row of rows) {
      try {
        await req('/nail-part-candidates/' + row.image_sha + '/' + action + '?' +
          new URLSearchParams({source_model: row.source_model, review_model: row.review_model,
            ...(override ? {override_part: override} : {})}), {method: 'POST'})
      } catch {
        failures += 1
      }
    }
    chosen.value = []
    table.value?.clearSelection()
    await refresh()
    ElMessage[failures ? 'warning' : 'success']('成功 ' + (rows.length - failures) + ' 条，失败 ' + failures + ' 条')
  } catch {
    /* 用户取消 */
  } finally {
    batchBusy.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <div class="view-content">
    <h3>手足专项复核</h3>
    <p class="muted">这里只做人工确认/拒绝，不发起重新识别。需要重新识别时请运行专项识别任务。</p>

    <el-alert v-if="staleTotal" type="warning" show-icon :closable="false" class="stale-alert"
              title="存在已失效的历史候选">
      <template #default>
        共 {{ total }} 条候选，其中 {{ staleTotal }} 条的原始标签已被重新识别覆盖，无法复核（确认会失败）。
        这些是历史记录，不会影响当前素材标签。
      </template>
    </el-alert>

    <div class="toolbar">
      <el-button :disabled="!confirmCount || batchBusy" @click="batch('confirm')">批量确认 ({{ confirmCount }})</el-button>
      <el-button :disabled="!chosen.length || batchBusy" @click="batch('reject')">批量拒绝 ({{ chosen.length }})</el-button>
      <el-button :disabled="!chosen.length || batchBusy" @click="batchPart='';batchManualOpen=true">批量指定部位</el-button>
      <el-button :loading="busy" @click="refresh">刷新</el-button>
      <span class="muted">仅待复核记录可勾选，已选 {{ chosen.length }} 条</span>
    </div>

    <el-table ref="table" :row-key="rowKey" :data="candidates" v-loading="busy"
              empty-text="暂无可复核候选"
              @selection-change="(rows:any[])=>chosen=rows.filter(selectable)">
      <el-table-column type="selection" :selectable="selectable" width="46"/>
      <el-table-column label="素材" width="100">
        <template #default="scope">
          <el-image :src="imageUrl(scope.row.image_sha)" :preview-src-list="[imageUrl(scope.row.image_sha)]"
                    preview-teleported style="width:64px;height:64px" fit="cover"/>
        </template>
      </el-table-column>
      <el-table-column label="原始部位" width="110">
        <template #default="scope">{{ zh(scope.row.candidate.original_part || 'unknown') }}</template>
      </el-table-column>
      <el-table-column label="候选部位" width="110">
        <template #default="scope">{{ zh(scope.row.candidate.nail_part || 'unknown') }}</template>
      </el-table-column>
      <el-table-column label="视觉依据或失败原因" min-width="220">
        <template #default="scope">
          {{ scope.row.candidate.evidence || scope.row.candidate.error || '—' }}
          <p v-for="item in scope.row.candidate.validation_errors || []" :key="item.field + item.type">
            {{ item.field || '响应格式' }}：{{ item.type }}
          </p>
        </template>
      </el-table-column>
      <el-table-column label="候选时间" width="170">
        <template #default="scope">{{ scope.row.updated_at }}</template>
      </el-table-column>
      <el-table-column label="状态" width="150">
        <template #default="scope">
          <el-tag v-if="scope.row.stale" type="info" size="small">已失效</el-tag>
          <el-tag v-else :type="scope.row.state === 'confirmed' ? 'success' : 'warning'" size="small">
            {{ scope.row.state === 'confirmed' ? '已确认' : zh(scope.row.state) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="scope">
          <el-button link @click="showHistory(scope.row)">历史</el-button>
          <el-button v-if="selectable(scope.row)" link type="primary" @click="confirm(scope.row)">确认部位</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-pagination v-model:current-page="page" :page-size="24" :total="total" @current-change="changePage"/>

    <el-dialog :model-value="!!decisionRow" title="确认部位" width="min(520px,90vw)"
               :close-on-click-modal="false" @close="decisionRow=null">
      <template v-if="decisionRow">
        <el-image :src="imageUrl(decisionRow.image_sha)" fit="contain"
                  style="width:100%;height:180px" :preview-src-list="[imageUrl(decisionRow.image_sha)]"
                  preview-teleported/>
        <p>原始部位：{{ zh(decisionRow.candidate.original_part || 'unknown') }}；
          AI 候选：{{ zh(decisionRow.candidate.nail_part || 'unknown') }}</p>
        <el-radio-group v-model="decisionMode">
          <el-radio value="candidate" :disabled="!confirmable(decisionRow)">采用 AI 候选</el-radio>
          <el-radio value="manual">自定义修改</el-radio>
        </el-radio-group>
        <div v-if="decisionMode === 'manual'">
          <p>人工指定部位</p>
          <el-select v-model="decisionPart" style="width:100%">
            <el-option label="手部" value="hand"/>
            <el-option label="足部" value="foot"/>
            <el-option label="手足都有" value="both"/>
            <el-option label="未知" value="unknown"/>
          </el-select>
          <p>仅修改原始标签的美甲部位，保留其他标签及 AI 候选。</p>
        </div>
        <p v-else>仅修改美甲部位，保留其他标签。</p>
      </template>
      <template #footer>
        <el-button :disabled="decisionBusy" @click="decisionRow=null">取消</el-button>
        <el-button type="primary" :loading="decisionBusy" @click="saveDecision">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchManualOpen" title="批量指定部位" width="min(480px,90vw)">
      <p>已选 {{ chosen.length }} 条，仅修改部位，保留其他原始标签。</p>
      <el-select v-model="batchPart" placeholder="请选择部位">
        <el-option label="手部" value="hand"/>
        <el-option label="足部" value="foot"/>
        <el-option label="手足都有" value="both"/>
        <el-option label="未知" value="unknown"/>
      </el-select>
      <template #footer>
        <el-button @click="batchManualOpen=false">取消</el-button>
        <el-button type="primary" :disabled="!batchPart || batchBusy" @click="batch('confirm',batchPart)">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="historyOpen" title="历史识别候选">
      <el-table :data="history">
        <el-table-column prop="review_model" label="模型"/>
        <el-table-column prop="updated_at" label="时间"/>
        <el-table-column label="部位">
          <template #default="scope">{{ zh(scope.row.candidate?.nail_part || 'unknown') }}</template>
        </el-table-column>
        <el-table-column prop="candidate.evidence" label="依据"/>
      </el-table>
    </el-dialog>

    <h3>常规复核</h3>
    <el-table :data="reviews">
      <el-table-column label="素材" width="100">
        <template #default="scope"><img class="thumb" :src="imageUrl(scope.row.image_sha)"/></template>
      </el-table-column>
      <el-table-column label="状态" min-width="130">
        <template #default="scope">
          <el-tag :type="statusType(scope.row.state)">{{ zh(scope.row.state) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="backup_model" label="复核模型"/>
      <el-table-column label="异常或分歧">
        <template #default="scope">
          {{ scope.row.detail.error ? zh(scope.row.detail.error) : (scope.row.detail.differences?.map(zh).join('、') || '—') }}
        </template>
      </el-table-column>
    </el-table>
    <p class="muted">显示前100条复核记录，人工修正请在"识别复核"页签完成。</p>
  </div>
</template>

<style scoped>
.stale-alert { margin-bottom: 12px; }
</style>
