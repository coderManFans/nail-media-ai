<script setup lang="ts">
import {onMounted, ref, computed} from 'vue'

type Status = {configured: boolean; eligible_count: number; required_env: string[]}
type Result = {
  dry_run: boolean
  uploaded: number
  skipped: number
  would_upload: number
  failed: {sha256?: string; cloud_key?: string; error?: string}[]
}

const status = ref<Status>({configured: false, eligible_count: 0, required_env: []})
const result = ref<Result | null>(null)
const busy = ref(false)
const error = ref('')
const limit = ref(10)
const authorized = ref(false)
const envHint = computed(() => status.value.required_env.join('、'))

async function request(path: string, options?: RequestInit) {
  const r = await fetch('/api' + path, options)
  if (!r.ok) throw new Error('请求失败 HTTP ' + r.status + ' ' + (await r.text()).slice(0, 200))
  return r.json()
}

async function loadStatus() {
  busy.value = true; error.value = ''
  try { status.value = await request('/cloud/status') }
  catch (e) { error.value = String(e) }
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
  } catch (e) { error.value = String(e) }
  finally { busy.value = false }
}

onMounted(loadStatus)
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
    <el-descriptions-item label="合格图数量">{{ status.eligible_count }} 张</el-descriptions-item>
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
</style>
