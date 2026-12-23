<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {useEditing} from '../composables/useEditing'
import CloudUpload from './CloudUpload.vue'
const {assetFilters,page,items,openItem,total,current,state,q,imageText,color,style,shape,include,colors,styles,shapes,imageUrl,load,search,upload,pendingTags,tagBusy,backfillTags,cloudBusy,cloudError,cloudNote,cloudUpload,cloudDeleteAssets,navigate}=useWorkspace()
// 素材加工入口：单选（表格行）与多选（勾选后批量送入加工工作台），仅在功能开启时显示
const {enabled:editingEnabled,loadCapabilities,queueSources}=useEditing()
onMounted(()=>{void loadCapabilities()})
function openEditing(shas:string[]){
  queueSources(shas.slice())
  navigate('素材加工')
}

// 卡片只保留"看图 + 颜色/款式"；采集时间、描述、状态统一放在素材详情里
const cardTags = (item: any) => [...(item.tags?.colors || []), ...(item.tags?.styles || [])]
const emptyLabel = (item: any) => {
  if (item.status === 'pending') return '待打标签'
  if (item.status === 'review') return '待人工复核'
  if (item.status === 'failed') return '打标失败'
  return '无颜色/款式信息'
}
const emptyTone = (item: any) => (item.status === 'review' ? 'warning' : 'info')

// 素材勾选：批量上传/删除（云端）；单条在详情弹窗与表格行里
const checked = ref<string[]>([])
function onCheckedChange(rows:any[]){ checked.value = rows.map((r:any)=>r.image_sha) }
async function batchUpload(){ await cloudUpload(checked.value.slice()) }
async function batchDelete(){ await cloudDeleteAssets(checked.value.slice()); checked.value=[] }
</script>
<template>
<div class="view-content">
 <div class="panel toolbar" v-if="page==='素材管理'"><el-select v-model="state" placeholder="全部状态" clearable @change="current=1;load()"><el-option label="成功" value="success"/><el-option label="待审核" value="review"/><el-option label="失败" value="failed"/></el-select><el-select v-model="assetFilters.platform" clearable placeholder="采集平台"><el-option label="百度" value="baidu"/><el-option label="小红书" value="xiaohongshu"/><el-option label="抖音" value="douyin"/><el-option label="TikTok" value="tiktok"/></el-select><el-input v-model="assetFilters.keyword" placeholder="采集关键词（精确）" clearable/><el-input v-model="assetFilters.task_id" placeholder="任务编号" clearable/><el-input v-model="assetFilters.run_id" placeholder="批次编号" clearable/><el-date-picker v-model="assetFilters.start" type="date" value-format="YYYY-MM-DD" placeholder="开始日期"/><el-date-picker v-model="assetFilters.end" type="date" value-format="YYYY-MM-DD" placeholder="结束日期"/><el-button type="primary" @click="current=1;load()">查询</el-button><span>共 {{total}} 张</span><template v-if="pendingTags"><span class="muted">还有 {{pendingTags}} 张未打标签（下次采集后会自动补齐）</span><el-button plain :loading="tagBusy" @click="backfillTags">现在补打</el-button></template></div>
 <div class="panel toolbar" v-else><el-select v-model="color" placeholder="颜色" clearable><el-option v-for="x in colors" :key="x" :value="x"/></el-select><el-select v-model="style" placeholder="款式" clearable><el-option v-for="x in styles" :key="x" :value="x"/></el-select><el-select v-model="shape" placeholder="甲型" clearable><el-option v-for="x in shapes" :key="x" :value="x"/></el-select><el-input v-model="q" placeholder="画面描述，例如 裸粉色猫眼美甲" @keyup.enter="search"/><el-input v-model="imageText" placeholder="图片文字，例如 圣诞 / 教程（多个词用空格）" clearable @keyup.enter="search"/><el-checkbox v-model="include">包含未审核</el-checkbox><el-button type="primary" @click="search">搜索</el-button><label class="upload">上传图片<input type="file" accept="image/jpeg,image/png,image/webp" @change="upload"/></label></div>

 <!-- 云端操作条：勾选批量上传/删除；单条在表格行与详情弹窗里 -->
 <div class="panel cloud-bar" v-if="page==='素材管理'">
   <span class="cloud-title">云端同步</span>
   <el-tag v-if="checked.length" type="primary" size="small">已选 {{checked.length}} 张</el-tag>
   <el-tag v-else size="small" type="info">勾选下方素材可批量上传/删除</el-tag>
   <el-button size="small" type="primary" :loading="cloudBusy" :disabled="!checked.length" @click="batchUpload">批量上传选中</el-button>
   <el-button size="small" type="danger" plain :loading="cloudBusy" :disabled="!checked.length" @click="batchDelete">批量删除选中</el-button>
   <el-button v-if="editingEnabled" size="small" plain :disabled="!checked.length" @click="openEditing(checked)">加工选中素材</el-button>
   <el-alert v-if="cloudError" :title="cloudError" type="error" show-icon :closable="false"/>
   <el-alert v-if="cloudNote" :title="cloudNote" type="success" show-icon :closable="false"/>
 </div>

 <!-- 素材管理：表格视图支持批量勾选与单条上传/删除 -->
 <div class="cloud-table-wrap" v-if="page==='素材管理'">
  <el-table :data="items" size="small" max-height="420" @selection-change="onCheckedChange" @row-click="openItem">
   <el-table-column type="selection" width="42"/>
   <el-table-column label="缩略图" width="72">
     <template #default="scope"><img class="thumb" :src="imageUrl(scope.row.image_sha)" loading="lazy" alt="美甲素材"/></template>
   </el-table-column>
   <el-table-column label="状态" width="100">
     <template #default="scope">{{ emptyLabel(scope.row) }}</template>
   </el-table-column>
   <el-table-column label="标签" min-width="160">
     <template #default="scope">
       <el-tag v-for="tag in cardTags(scope.row)" :key="tag" size="small" effect="plain">{{tag}}</el-tag>
       <span v-if="!cardTags(scope.row).length">—</span>
     </template>
   </el-table-column>
   <el-table-column label="操作" width="200" fixed="right">
     <template #default="scope">
       <el-button v-if="editingEnabled" link type="primary" size="small" @click.stop="openEditing([scope.row.image_sha])">加工</el-button>
       <el-button link type="primary" size="small" :loading="cloudBusy" @click.stop="cloudUpload([scope.row.image_sha])">上传</el-button>
       <el-button link type="danger" size="small" :loading="cloudBusy" @click.stop="cloudDeleteAssets([scope.row.image_sha])">删除</el-button>
     </template>
   </el-table-column>
  </el-table>
 </div>

 <!-- 智能检索页继续用卡片视图 -->
 <div class="gallery" v-else>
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

 <!-- 云端上传/删除标记管理并入素材管理页底部 -->
 <CloudUpload v-if="page==='素材管理'"/>
 </div>
</template>
<style scoped>
.score { color: #817989; }
.gallery .meta { min-height: 0; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; padding-top: 8px; }
.gallery .meta p { margin: 0; }
.cloud-bar{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.cloud-bar .cloud-title{font-weight:600;color:#4b4453}
.cloud-bar .el-alert{flex-basis:100%}
.cloud-table-wrap{background:#fff;border:1px solid #eef0f2;border-radius:12px;padding:8px}
.thumb{width:52px;height:52px;object-fit:cover;border-radius:6px;display:block}
</style>
