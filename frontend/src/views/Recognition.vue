<script setup lang="ts">
import {onMounted, ref} from 'vue'
import RecognitionPanel from '../components/recognition/RecognitionPanel.vue'

type Asset = { image_sha: string; status?: string }

const imageSha = ref('')
const draftSha = ref('')
const assets = ref<Asset[]>([])
const error = ref('')

async function loadAssets() {
  try {
    const response = await fetch('/api/assets?limit=24')
    if (!response.ok) throw new Error('请求失败 HTTP ' + response.status)
    const data = await response.json()
    assets.value = data.items || []
  } catch (exception) {
    error.value = '素材列表加载失败：' + String(exception)
  }
}

function applySha() {
  const value = draftSha.value.trim().toLowerCase()
  imageSha.value = /^[a-f0-9]{64}$/.test(value) ? value : ''
  error.value = imageSha.value ? '' : '请输入 64 位素材编号'
}

function pick(sha: string) {
  draftSha.value = sha
  imageSha.value = sha
  error.value = ''
}

onMounted(loadAssets)
</script>

<template>
  <div class="view-content">
    <div class="panel">
      <div class="toolbar">
        <h3>选择素材</h3>
        <el-input v-model="draftSha" placeholder="粘贴 64 位素材编号" clearable style="max-width: 420px" />
        <el-button type="primary" @click="applySha">载入</el-button>
      </div>
      <el-alert v-if="error" :title="error" type="warning" show-icon :closable="false" />
      <p class="muted">仅对清晰成品图运行；非成品或不清晰素材应返回"未知"，并在原因中说明。</p>
      <el-table :data="assets" size="small" max-height="260" @row-click="(row: Asset) => pick(row.image_sha)">
        <el-table-column prop="image_sha" label="素材编号" min-width="320" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="140" />
        <el-table-column label="操作" width="120">
          <template #default="scope">
            <el-button link type="primary" @click.stop="pick(scope.row.image_sha)">选择</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
    <RecognitionPanel :image-sha="imageSha" />
  </div>
</template>
