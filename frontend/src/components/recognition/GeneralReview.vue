<script setup lang="ts">
import {useWorkspace} from '../../composables/useWorkspace'
import {zh, statusType} from '../../labels'

const {reviews, imageUrl} = useWorkspace()
</script>

<template>
  <div class="view-content">
    <h3>常规复核</h3>
    <p class="muted">备用模型复核记录，仅供查看；人工修正请在“甲型甲长复核”页签完成。</p>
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
  </div>
</template>
