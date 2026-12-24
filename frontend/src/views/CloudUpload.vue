<script setup lang="ts">
import {onMounted, ref, computed} from 'vue'
import {ElMessageBox} from 'element-plus'
import {useWorkspace} from '../composables/useWorkspace'

type Status = {configured: boolean; eligible_count: number; required_env: string[]}
type Result = {
  dry_run: boolean
  uploaded: number
  skipped: number
  would_upload: number
  failed: {sha256?: string; cloud_key?: string; error?: string}[]
}
type CloudObject = {key: string; sha256: string; orphan: boolean; protected?: boolean}
type Objects = {configured: boolean; objects: CloudObject[]; total: number; orphan_count: number; hint?: string}
type ManifestSync = {
  dry_run: boolean
  would_remove_works?: number
  removed_works?: number
  remaining_works: number
  written?: boolean
  key?: string
}
type DeleteResult = {
  dry_run: boolean
  deleted: number
  skipped: number
  would_delete: number
  rejected: {key: string; reason: string}[]
  failed: {key?: string; error?: string}[]
  manifest_sync?: ManifestSync
}
type PendingMark = {
  sha: string
  key: string
  work: {id: string; title: string; images?: string[]}
}
type MarksData = {
  configured: boolean
  marks_count: number
  deleted_shas: string[]
  pending_count: number
  pending: PendingMark[]
  hint?: string
}
type PermResult = {
  dry_run: boolean
  would_remove_works?: number
  removed_works?: number
  remaining_works: number
  consumed_marks?: number
  deleted_objects?: number
  written?: boolean
  key?: string
}

const {navigate} = useWorkspace()
const status = ref<Status>({configured: false, eligible_count: 0, required_env: []})
const result = ref<Result | null>(null)
const busy = ref(false)
const error = ref('')
const limit = ref(10)
const authorized = ref(false)
const envHint = computed(() => status.value.required_env.join('、'))

// 删除区状态
const objects = ref<CloudObject[]>([])
const objectsHint = ref('')
const selectedKeys = ref<string[]>([])
const onlyOrphans = ref(true)
const deleteAuthorized = ref(false)
const deleteLimit = ref(0)
const syncManifest = ref(true)  // 默认同步更新作品清单，删图即下架、免提审
const deleteResult = ref<DeleteResult | null>(null)
const deleteBusy = ref(false)
const deleteError = ref('')
const visibleObjects = computed(() => onlyOrphans.value ? objects.value.filter(o => o.orphan) : objects.value)

// 小程序后台删除标记 + 永久删除
const marks = ref<MarksData>({configured: false, marks_count: 0, deleted_shas: [], pending_count: 0, pending: []})
const marksBusy = ref(false)
const marksError = ref('')
const selectedShas = ref<string[]>([])
const permAuthorized = ref(false)
const permDeleteObjects = ref(true)
const permResult = ref<PermResult | null>(null)
const permBusy = ref(false)
const permError = ref('')

// 错误只展示可理解的中文原因（领域错误的 message / 状态码提示），不把原始响应体写进界面
const STATUS_HINTS: Record<number, string> = {
  403: '写操作被拒绝：请确认已开启本地写入、从工作台页面访问，并已勾选授权确认',
  409: '该操作与当前数据状态冲突，请刷新后重试',
  422: '提交内容不符合要求，请检查后重试',
  503: '服务暂不可用，请确认本地服务已启动',
}
async function request(path: string, options?: RequestInit) {
  const r = await fetch('/api' + path, options)
  if (!r.ok) {
    let message = ''
    try {
      const body = await r.json()
      const detail = body?.detail
      if (typeof detail === 'string') message = detail
      else if (detail && typeof detail === 'object' && typeof detail.message === 'string') message = detail.message
    } catch { /* 非结构化响应：只用状态码提示 */ }
    throw new Error(message || STATUS_HINTS[r.status] || '请求失败，请稍后重试')
  }
  return r.json()
}

function errorText(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback
}

async function loadStatus() {
  busy.value = true; error.value = ''
  try { status.value = await request('/cloud/status') }
  catch (e) { error.value = errorText(e, '操作失败，请稍后重试') }
  finally { busy.value = false }
}

async function run(dryRun: boolean) {
  if (!dryRun && !authorized.value) {
    error.value = '请先勾选「我已确认仅上传自有或已授权素材」'
    return
  }
  busy.value = true; error.value = ''
  try {
    result.value = await request('/cloud/upload', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({dry_run: dryRun, confirm_authorized: authorized.value, limit: limit.value}),
    })
  } catch (e) { error.value = errorText(e, '操作失败，请稍后重试') }
  finally { busy.value = false }
}

async function loadObjects() {
  deleteBusy.value = true; deleteError.value = ''
  try {
    const data: Objects = await request('/cloud/objects')
    objects.value = data.objects || []
    objectsHint.value = data.hint || ''
    selectedKeys.value = []
  } catch (e) { deleteError.value = errorText(e, '操作失败，请稍后重试') }
  finally { deleteBusy.value = false }
}

async function runDelete(dryRun: boolean) {
  if (!selectedKeys.value.length) {
    deleteError.value = '请先勾选要删除的云端对象'
    return
  }
  if (!dryRun && !deleteAuthorized.value) {
    deleteError.value = '请先勾选「我已确认有权删除这些对象」'
    return
  }
  if (!dryRun) {
    const syncHint = syncManifest.value
      ? '将同步更新云端作品清单，小程序下次打开自动生效（无需重新提审）。'
      : '未勾选同步清单：小程序端仍可能显示这些作品，需另行下架。'
    try {
      await ElMessageBox.confirm(
        '即将真实删除 ' + selectedKeys.value.length + ' 个云端对象，此操作不可撤销。' + syncHint + '确认继续？',
        '二次确认：删除云端图片',
        {type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消'},
      )
    } catch { return }
  }
  deleteBusy.value = true; deleteError.value = ''
  try {
    deleteResult.value = await request('/cloud/delete', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        keys: selectedKeys.value,
        dry_run: dryRun,
        confirm_authorized: deleteAuthorized.value,
        limit: deleteLimit.value,
        sync_manifest: syncManifest.value,
      }),
    })
    if (!dryRun) await loadObjects()
  } catch (e) { deleteError.value = errorText(e, '操作失败，请稍后重试') }
  finally { deleteBusy.value = false }
}

async function loadDeletedMarks() {
  marksBusy.value = true; marksError.value = ''
  try {
    const data = await request('/cloud/deleted-marks')
    // 服务端字段缺失时不能把渲染打断：逐字段兜底（空/未知状态要能正常显示）
    marks.value = {
      configured: !!data?.configured, marks_count: data?.marks_count ?? 0,
      deleted_shas: data?.deleted_shas ?? [], pending_count: data?.pending_count ?? 0,
      pending: data?.pending ?? [], hint: data?.hint,
    }
    selectedShas.value = []
  } catch (e) { marksError.value = errorText(e, '操作失败，请稍后重试') }
  finally { marksBusy.value = false }
}

async function runPermanentDelete(dryRun: boolean) {
  if (!selectedShas.value.length) {
    permError.value = '请先勾选要永久删除的标记作品'
    return
  }
  if (!dryRun && !permAuthorized.value) {
    permError.value = '请先勾选「我已确认有权永久删除这些作品」'
    return
  }
  if (!dryRun) {
    try {
      await ElMessageBox.confirm(
        '即将永久删除 ' + selectedShas.value.length + ' 个作品：剔除权威源并重发云端清单，小程序下次打开即下架，此操作不可撤销。确认继续？',
        '二次确认：永久删除',
        {type: 'warning', confirmButtonText: '确认永久删除', cancelButtonText: '取消'},
      )
    } catch { return }
  }
  permBusy.value = true; permError.value = ''
  try {
    permResult.value = await request('/cloud/permanent-delete', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        shas: selectedShas.value,
        dry_run: dryRun,
        confirm_authorized: permAuthorized.value,
        delete_objects: permDeleteObjects.value,
      }),
    })
    if (!dryRun) await loadDeletedMarks()
  } catch (e) {
    // 409 永久删除被拒（存在加工成品或发布记录）时展示服务端给出的中文原因与人工处理提示
    permError.value = errorText(e, '永久删除失败，请稍后重试')
  }
  finally { permBusy.value = false }
}

onMounted(() => { loadStatus(); loadDeletedMarks() })
</script>

<template>
<div class="panel cloud-upload">
  <h3>云端上传（合格美甲图 → 微信云存储）</h3>
  <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/>

  <el-descriptions :column="2" border class="status-box">
    <el-descriptions-item label="凭证配置">
      <el-tag :type="status.configured ? 'success' : 'warning'">
        {{ status.configured ? '已配置' : '未配置' }}
      </el-tag>
    </el-descriptions-item>
    <el-descriptions-item label="合格图数量">{{ status.eligible_count }} 张<span class="muted">（仅内容类型为美甲成品且未检出人脸）</span></el-descriptions-item>
  </el-descriptions>

  <el-alert v-if="!status.configured" type="info" :closable="false"
    :title="'尚未配置 COS 凭证。请在工作台服务进程设置环境变量：' + envHint + '。配置后点「刷新状态」。'"/>

  <div class="controls">
    <span class="ctrl-label">本次数量上限</span>
    <el-input-number v-model="limit" :min="1" :max="500" size="small"/>
    <el-checkbox v-model="authorized">我已确认仅上传自有或已授权素材</el-checkbox>
  </div>

  <div class="actions">
    <el-button :loading="busy" @click="loadStatus">刷新状态</el-button>
    <el-button :loading="busy" @click="run(true)">预览（dry-run，不联网）</el-button>
    <el-button :loading="busy" type="primary" @click="run(false)">开始上传</el-button>
  </div>

  <div v-if="result" class="result">
    <h4>{{ result.dry_run ? '预览结果' : '上传结果' }}</h4>
    <p v-if="result.dry_run">将要上传：<b>{{ result.would_upload }}</b> 张（未产生网络写入）</p>
    <p v-else>
      已上传：<b>{{ result.uploaded }}</b> 张 ·
      跳过：<b>{{ result.skipped }}</b> 张 ·
      失败：<b>{{ result.failed.length }}</b> 张
    </p>
    <ul v-if="result.failed.length" class="fail-list">
      <li v-for="(f, i) in result.failed" :key="i">{{ f.cloud_key }} — {{ f.error }}</li>
    </ul>
  </div>

  <div class="delete-zone">
    <h4>云端删除（受控）</h4>
    <p class="delete-note">删除不可撤销；默认只列出孤儿对象（云端有、合格清单已无）。建议勾选「同步更新作品清单」，删图即从小程序下架，无需重新提审。</p>
    <el-alert v-if="deleteError" :title="deleteError" type="error" show-icon :closable="false"/>
    <div class="controls">
      <el-checkbox v-model="onlyOrphans" @change="selectedKeys = []">只看孤儿对象</el-checkbox>
      <span class="ctrl-label">本次上限</span>
      <el-input-number v-model="deleteLimit" :min="0" :max="500" size="small"/>
      <el-checkbox v-model="deleteAuthorized">我已确认有权删除这些对象</el-checkbox>
    </div>
    <div class="controls">
      <el-checkbox v-model="syncManifest">同步更新作品清单（删除后小程序自动下架，免提审）</el-checkbox>
    </div>
    <div class="actions">
      <el-button :loading="deleteBusy" @click="loadObjects">加载云端对象</el-button>
      <el-button :loading="deleteBusy" @click="runDelete(true)">预览删除（dry-run，不联网）</el-button>
      <el-button :loading="deleteBusy" type="danger" @click="runDelete(false)">确认删除</el-button>
    </div>
    <p v-if="objectsHint" class="delete-note">{{ objectsHint }}</p>
    <el-table v-if="visibleObjects.length" :data="visibleObjects" size="small" max-height="320" @selection-change="(rows: CloudObject[]) => selectedKeys = rows.map(r => r.key)">
      <el-table-column type="selection" width="42"/>
      <el-table-column prop="key" label="云端对象 Key" min-width="220"/>
      <el-table-column prop="sha256" label="SHA256" min-width="180"/>
      <el-table-column label="类型" width="90">
        <template #default="scope">
          <el-tag v-if="scope.row.protected" type="success" size="small">成品受保护</el-tag>
          <el-tag v-else :type="scope.row.orphan ? 'warning' : 'info'" size="small">{{ scope.row.orphan ? '孤儿' : '在用' }}</el-tag>
        </template>
      </el-table-column>
    </el-table>
    <p v-else-if="status.configured" class="delete-note">当前筛选下没有可删除的对象。</p>
    <div v-if="deleteResult" class="result">
      <h4>{{ deleteResult.dry_run ? '删除预览结果' : '删除结果' }}</h4>
      <p v-if="deleteResult.dry_run">将要删除：<b>{{ deleteResult.would_delete }}</b> 个（未产生网络删除）</p>
      <p v-else>
        已删除：<b>{{ deleteResult.deleted }}</b> 个 ·
        跳过：<b>{{ deleteResult.skipped }}</b> 个 ·
        拒绝：<b>{{ deleteResult.rejected.length }}</b> 个 ·
        失败：<b>{{ deleteResult.failed.length }}</b> 个
      </p>
      <ul v-if="deleteResult.rejected.length" class="fail-list">
        <li v-for="(r, i) in deleteResult.rejected" :key="'r' + i">{{ r.key }} — {{ r.reason }}</li>
      </ul>
      <ul v-if="deleteResult.failed.length" class="fail-list">
        <li v-for="(f, i) in deleteResult.failed" :key="'f' + i">{{ f.key }} — {{ f.error }}</li>
      </ul>
      <div v-if="deleteResult.manifest_sync" class="sync-result">
        <b>作品清单联动：</b>
        <template v-if="deleteResult.manifest_sync.dry_run">
          将剔除 <b>{{ deleteResult.manifest_sync.would_remove_works }}</b> 个作品 ·
          剩余 <b>{{ deleteResult.manifest_sync.remaining_works }}</b> 个（未写入）
        </template>
        <template v-else>
          已剔除 <b>{{ deleteResult.manifest_sync.removed_works }}</b> 个作品 ·
          剩余 <b>{{ deleteResult.manifest_sync.remaining_works }}</b> 个 ·
          {{ deleteResult.manifest_sync.written ? 'works.json 已发布' : '清单未发布' }}
        </template>
      </div>
    </div>
  </div>

  <div class="perm-zone">
    <h4>小程序后台删除标记 · 永久删除</h4>
    <p class="delete-note">美甲师在小程序后台删除时，云端图片与作品清单已即时下架，并写入删除标记。这里同步标记后可永久删除：从本地权威源剔除并重发云端清单，标记消费后不再显示为待处理。永久删除不可撤销。</p>
    <el-alert v-if="marksError" :title="marksError" type="error" show-icon :closable="false"/>
    <div class="actions">
      <el-button :loading="marksBusy" @click="loadDeletedMarks">刷新删除标记</el-button>
    </div>
    <p v-if="marks.hint" class="delete-note">{{ marks.hint }}</p>
    <p class="delete-note">云端标记 <b>{{ marks.marks_count }}</b> 条 · 待永久删除 <b>{{ marks.pending_count }}</b> 个作品</p>
    <el-alert v-if="permError" :title="permError" type="warning" show-icon :closable="false"/>
    <div class="publish-conflict">
      <p class="delete-note">成品对象（加工后的图）受保护，不会随删除/孤儿清理被删；有加工成品或发布记录的素材不能永久删除，需先在素材加工工作台人工处理（发布预演、回滚与授权确认也在那里）。</p>
      <el-button size="small" plain @click="navigate('素材加工')">前往素材加工工作台</el-button>
    </div>
    <div v-if="marks.pending.length" class="controls">
      <el-checkbox v-model="permDeleteObjects">同时清理云端残留图片</el-checkbox>
      <el-checkbox v-model="permAuthorized">我已确认有权永久删除这些作品</el-checkbox>
    </div>
    <div v-if="marks.pending.length" class="actions">
      <el-button :loading="permBusy" @click="runPermanentDelete(true)">预览永久删除（dry-run）</el-button>
      <el-button :loading="permBusy" type="danger" @click="runPermanentDelete(false)">永久删除</el-button>
    </div>
    <el-table v-if="marks.pending.length" :data="marks.pending" size="small" max-height="320" @selection-change="(rows: PendingMark[]) => selectedShas = rows.map(r => r.sha)">
      <el-table-column type="selection" width="42"/>
      <el-table-column prop="work.title" label="待永久删除作品" min-width="180"/>
      <el-table-column prop="work.id" label="作品 ID" min-width="140"/>
      <el-table-column prop="sha" label="SHA256" min-width="180"/>
    </el-table>
    <div v-if="permResult" class="result">
      <h4>{{ permResult.dry_run ? '永久删除预览结果' : '永久删除结果' }}</h4>
      <p v-if="permResult.dry_run">将剔除 <b>{{ permResult.would_remove_works }}</b> 个作品 · 剩余 <b>{{ permResult.remaining_works }}</b> 个（未写入）</p>
      <p v-else>
        已剔除 <b>{{ permResult.removed_works }}</b> 个作品 ·
        剩余 <b>{{ permResult.remaining_works }}</b> 个 ·
        消费标记 <b>{{ permResult.consumed_marks }}</b> 条 ·
        清理云端残留 <b>{{ permResult.deleted_objects }}</b> 张 ·
        {{ permResult.written ? 'works.json 已发布' : '清单未发布' }}
      </p>
    </div>
  </div>
</div>
</template>

<style scoped>
.cloud-upload h3{margin:0 0 16px}
.status-box{margin-bottom:16px}
.controls{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin:16px 0}
.ctrl-label{color:#6b7280;font-size:13px}
.actions{display:flex;gap:10px;flex-wrap:wrap}
.result{margin-top:20px;padding:16px;background:#faf5f6;border-radius:12px}
.result h4{margin:0 0 10px}
.fail-list{margin:8px 0 0;padding-left:20px;color:#c0392b;font-size:12px}
.delete-zone{margin-top:28px;padding-top:20px;border-top:1px solid #e5e7eb}
.perm-zone{margin-top:28px;padding-top:20px;border-top:1px solid #e5e7eb}
.delete-zone h4,.perm-zone h4{margin:0 0 8px}
.delete-note{color:#6b7280;font-size:12px;line-height:1.6;margin:6px 0}
.sync-result{margin-top:12px;padding:10px 12px;background:#eef7f0;border-radius:8px;color:#276749;font-size:13px}
</style>
