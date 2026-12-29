<script setup lang="ts">
import {ref} from 'vue'
import ReviewQueue from '../components/recognition/ReviewQueue.vue'
import NailPartReview from '../components/recognition/NailPartReview.vue'
import ContentTypeReview from '../components/recognition/ContentTypeReview.vue'

const tab = ref('queue')
</script>

<template>
  <div class="view-content">
    <el-tabs v-model="tab">
      <el-tab-pane label="甲型甲长复核" name="queue">
        <ReviewQueue />
      </el-tab-pane>

      <el-tab-pane label="手足部位复核" name="nail-part">
        <NailPartReview />
      </el-tab-pane>

      <el-tab-pane label="内容类型复核" name="content-type">
        <ContentTypeReview />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>