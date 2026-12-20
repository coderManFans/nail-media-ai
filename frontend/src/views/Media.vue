<script setup lang="ts">
import {useWorkspace} from '../composables/useWorkspace'
import {zh,stageLabel} from '../labels'
const {assetFilters,page,items,openItem,total,current,state,q,imageText,color,style,shape,include,colors,styles,shapes,imageUrl,load,search,upload,pendingTags,tagBusy,backfillTags}=useWorkspace()

// 卡片只保留"看图 + 颜色/款式"；采集时间、描述、状态统一放在素材详情里
const cardTags = (item: any) => [...(item.tags?.colors || []), ...(item.tags?.styles || [])]
// 没有颜色/款式时别一律显示"暂无标签"：要区分"还没打标"和"打了但需要人工复核"
const emptyLabel = (item: any) => {
  if (item.status === 'pending') return '待打标签'
  if (item.status === 'review') return '待人工复核'
  if (item.status === 'failed') return '打标失败'
  return '无颜色/款式信息'
}
const emptyTone = (item: any) => (item.status === 'review' ? 'warning' : 'info')
</script>
<template>
<div class="view-content">
 <div class="panel toolbar" v-if="page==='素材管理'"><el-select v-model="state" placeholder="全部状态" clearable @change="current=1;load()"><el-option label="成功" value="success"/><el-option label="待审核" value="review"/><el-option label="失败" value="failed"/></el-select><el-select v-model="assetFilters.platform" clearable placeholder="采集平台"><el-option label="百度" value="baidu"/><el-option label="小红书" value="xiaohongshu"/><el-option label="抖音" value="douyin"/><el-option label="TikTok" value="tiktok"/></el-select><el-input v-model="assetFilters.keyword" placeholder="采集关键词（精确）" clearable/><el-input v-model="assetFilters.task_id" placeholder="任务编号" clearable/><el-input v-model="assetFilters.run_id" placeholder="批次编号" clearable/><el-date-picker v-model="assetFilters.start" type="date" value-format="YYYY-MM-DD" placeholder="开始日期"/><el-date-picker v-model="assetFilters.end" type="date" value-format="YYYY-MM-DD" placeholder="结束日期"/><el-button type="primary" @click="current=1;load()">查询</el-button><span>共 {{total}} 张</span><template v-if="pendingTags"><span class="muted">还有 {{pendingTags}} 张未打标签（下次采集后会自动补齐）</span><el-button plain :loading="tagBusy" @click="backfillTags">现在补打</el-button></template></div>
 <div class="panel toolbar" v-else><el-select v-model="color" placeholder="颜色" clearable><el-option v-for="x in colors" :key="x" :value="x"/></el-select><el-select v-model="style" placeholder="款式" clearable><el-option v-for="x in styles" :key="x" :value="x"/></el-select><el-select v-model="shape" placeholder="甲型" clearable><el-option v-for="x in shapes" :key="x" :value="x"/></el-select><el-input v-model="q" placeholder="画面描述，例如 裸粉色猫眼美甲" @keyup.enter="search"/><el-input v-model="imageText" placeholder="图片文字，例如 圣诞 / 教程（多个词用空格）" clearable @keyup.enter="search"/><el-checkbox v-model="include">包含未审核</el-checkbox><el-button type="primary" @click="search">搜索</el-button><label class="upload">上传图片<input type="file" accept="image/jpeg,image/png,image/webp" @change="upload"/></label></div>
 <div class="gallery">
  <article v-for="item in items" :key="item.image_sha" @click="openItem(item)">
    <img :src="imageUrl(item.image_sha)" loading="lazy" alt="美甲素材"/>
    <div class="meta">
      <small v-if="item.score!==undefined" class="score">相关性 {{item.score.toFixed(3)}}</small>
      <el-tag v-for="tag in cardTags(item)" :key="tag" size="small" effect="plain">{{tag}}</el-tag>
      <el-tag v-if="!cardTags(item).length" size="small" :type="emptyTone(item)" effect="plain">{{emptyLabel(item)}}</el-tag>
    </div>
  </article>
</div>
 <el-empty v-if="!items.length" description="暂无匹配素材"/>
 <el-pagination v-if="page==='素材管理'" v-model:current-page="current" :page-size="24" :total="total" layout="prev,pager,next" @current-change="load"/>
 </div>
</template>
<style scoped>
.score { color: #817989; }
.gallery .meta { min-height: 0; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; padding-top: 8px; }
.gallery .meta p { margin: 0; }
</style>
