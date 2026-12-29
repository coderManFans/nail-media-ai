<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {useEditing, PUBLICATION_LABELS, REVIEW_LABELS, VERSION_TYPE_LABELS} from '../composables/useEditing'
import {editingImageUrl, type EditingDerivative} from '../api/editing'
import CompareViewer from '../components/editing/CompareViewer.vue'
import CloudUpload from './CloudUpload.vue'
const {assetFilters,page,items,openItem,total,current,state,q,imageText,color,style,shape,include,colors,styles,shapes,imageUrl,load,search,upload,pendingTags,tagBusy,backfillTags,cloudBusy,cloudError,cloudNote,cloudUpload,cloudDeleteAssets,purgeLocalAssets,navigate,mediaScope,approvedItems,approvedTotal,approvedBusy,approvedError,viewMode,toggleViewMode}=useWorkspace()
// 素材加工入口：单选（表格行）与多选（勾选后批量送入加工工作台），仅在功能开启时显示
const {enabled:editingEnabled,loadCapabilities,queueSources}=useEditing()
onMounted(async()=>{await loadCapabilities();if(!editingEnabled.value&&mediaScope.value==='derivatives'){mediaScope.value='assets';current.value=1;void load()}})

// 素材列表「加工成品」视图：只读展示已通过审核的本地成品，不复制原图、不发布云端
type DerivativeSummary=Pick<EditingDerivative,'id'|'source_sha'|'version'|'derivative_type'|'width'|'height'|'review_status'|'reviewed_at'|'recipe_name'|'publication_status'>
const compareTarget=ref<DerivativeSummary|null>(null)
const compareOriginalUrl=computed(()=>compareTarget.value?imageUrl(compareTarget.value.source_sha):'')
const compareDerivativeUrl=computed(()=>compareTarget.value?editingImageUrl(compareTarget.value.id):'')
const versionTypeText=(value:string)=>VERSION_TYPE_LABELS[value]||'成品'
const reviewText=(value:string)=>REVIEW_LABELS[value]||'未知状态'
const publicationText=(row:Pick<DerivativeSummary,'publication_status'>)=>row.publication_status?(PUBLICATION_LABELS[row.publication_status]||'发布状态未知'):'未发布'
const formatTime=(value?:string|null)=>{
  if(!value)return '—'
  const date=new Date(value)
  return Number.isNaN(date.getTime())?'—':date.toLocaleString('zh-CN',{hour12:false})
}
function switchScope(){current.value=1;checked.value=[];void load()}
function changePage(){void load()}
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
// 云端操作（云端上传/删除/永久删除）改用工具栏按钮 + 弹框展示，不再铺在列表下方
const cloudDialogOpen = ref(false)
function onCheckedChange(rows:any[]){ checked.value = rows.map((r:any)=>r.image_sha) }
async function batchUpload(){ await cloudUpload(checked.value.slice()) }
async function batchDelete(){ await cloudDeleteAssets(checked.value.slice()); checked.value=[] }
</script>
<template>
<div class="view-content">
 <div class="panel toolbar media-toolbar" v-if="page==='素材管理'">
  <div class="toolbar-filters">
   <el-select v-if="editingEnabled" v-model="mediaScope" style="width:168px" @change="switchScope">
    <el-option label="原始素材" value="assets"/>
    <el-option label="加工成品（已通过）" value="derivatives"/>
   </el-select>
   <template v-if="mediaScope==='assets'">
    <el-select v-model="state" placeholder="全部状态" clearable @change="current=1;load()"><el-option label="成功" value="success"/><el-option label="待审核" value="review"/><el-option label="失败" value="failed"/><el-option label="已删除" value="deleted"/></el-select><el-select v-model="assetFilters.platform" clearable placeholder="采集平台"><el-option label="百度" value="baidu"/><el-option label="小红书" value="xiaohongshu"/><el-option label="抖音" value="douyin"/><el-option label="TikTok" value="tiktok"/></el-select><el-input v-model="assetFilters.keyword" placeholder="采集关键词（精确）" clearable/><el-input v-model="assetFilters.task_id" placeholder="任务编号" clearable/><el-input v-model="assetFilters.run_id" placeholder="批次编号" clearable/><el-date-picker v-model="assetFilters.start" type="date" value-format="YYYY-MM-DD" placeholder="开始日期"/><el-date-picker v-model="assetFilters.end" type="date" value-format="YYYY-MM-DD" placeholder="结束日期"/><el-button type="primary" @click="current=1;load()">查询</el-button><span>共 {{total}} 张</span>
   </template>
   <template v-else>
    <span class="muted">仅显示已通过审核的加工成品（本地查看，不发布云端）</span>
    <el-button type="primary" :loading="approvedBusy" @click="current=1;load()">刷新</el-button>
    <span>共 {{approvedTotal}} 个成品</span>
   </template>
  </div>
  <div class="toolbar-actions">
   <el-button v-if="mediaScope==='assets'" @click="cloudDialogOpen=true">云端操作</el-button>
   <el-button @click="toggleViewMode">{{ viewMode==='list' ? '切换为卡片视图' : '切换为列表视图' }}</el-button>
  </div>
 </div>
 <div class="pending-notice" v-if="page==='素材管理' && mediaScope==='assets' && pendingTags">
  <span class="muted">还有 {{pendingTags}} 张未打标签（下次采集后会自动补齐）</span>
  <el-button plain size="small" :loading="tagBusy" @click="backfillTags">现在补打</el-button>
 </div>
 <div class="panel toolbar" v-else><el-select v-model="color" placeholder="颜色" clearable><el-option v-for="x in colors" :key="x" :value="x"/></el-select><el-select v-model="style" placeholder="款式" clearable><el-option v-for="x in styles" :key="x" :value="x"/></el-select><el-select v-model="shape" placeholder="甲型" clearable><el-option v-for="x in shapes" :key="x" :value="x"/></el-select><el-input v-model="q" placeholder="画面描述，例如 裸粉色猫眼美甲" @keyup.enter="search"/><el-input v-model="imageText" placeholder="图片文字，例如 圣诞 / 教程（多个词用空格）" clearable @keyup.enter="search"/><el-checkbox v-model="include">包含未审核</el-checkbox><el-button type="primary" @click="search">搜索</el-button><label class="upload">上传图片<input type="file" accept="image/jpeg,image/png,image/webp" @change="upload"/></label></div>

 <!-- 云端操作条：勾选批量上传/删除；单条在表格行与详情弹窗里 -->
 <div class="panel cloud-bar" v-if="page==='素材管理' && mediaScope==='assets' && viewMode==='list'">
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
 <div class="cloud-table-wrap" v-if="page==='素材管理' && mediaScope==='assets' && viewMode==='list'">
  <el-table :data="items" size="small" max-height="420" @selection-change="onCheckedChange" @row-click="openItem">
   <el-table-column type="selection" width="42" :selectable="(row:any)=>!row.deleted"/>
   <el-table-column label="缩略图" width="72">
     <template #default="scope"><img class="thumb" :src="imageUrl(scope.row.image_sha)" loading="lazy" alt="美甲素材"/></template>
   </el-table-column>
   <el-table-column label="状态" width="100">
     <template #default="scope"><el-tag v-if="scope.row.deleted" type="danger" size="small" effect="plain">已删除</el-tag><template v-else>{{ emptyLabel(scope.row) }}</template></template>
   </el-table-column>
   <el-table-column label="标签" min-width="160">
     <template #default="scope">
       <el-tag v-for="tag in cardTags(scope.row)" :key="tag" size="small" effect="plain">{{tag}}</el-tag>
       <span v-if="!cardTags(scope.row).length">—</span>
     </template>
   </el-table-column>
   <el-table-column label="操作" width="200" fixed="right">
     <template #default="scope">
       <template v-if="!scope.row.deleted">
         <el-button v-if="editingEnabled" link type="primary" size="small" @click.stop="openEditing([scope.row.image_sha])">加工</el-button>
         <el-button link type="primary" size="small" :loading="cloudBusy" @click.stop="cloudUpload([scope.row.image_sha])">上传</el-button>
         <el-button link type="danger" size="small" :loading="cloudBusy" @click.stop="cloudDeleteAssets([scope.row.image_sha])">删除</el-button>
       </template>
       <el-button v-else link type="danger" size="small" :loading="cloudBusy" @click.stop="purgeLocalAssets([scope.row.image_sha])">彻底删除</el-button>
     </template>
   </el-table-column>
  </el-table>
 </div>

 <!-- 素材管理·加工成品：只读列表（已通过审核） -->
 <el-alert v-if="page==='素材管理' && mediaScope==='derivatives' && approvedError" :title="approvedError" type="error" show-icon :closable="false"/>
 <div v-if="page==='素材管理' && mediaScope==='derivatives' && approvedBusy" class="empty-hint">正在加载已通过的加工成品…</div>
 <div class="cloud-table-wrap" v-if="page==='素材管理' && mediaScope==='derivatives' && viewMode==='list' && !approvedError && !approvedBusy">
  <el-table :data="approvedItems" size="small" max-height="420" empty-text="暂无已通过审核的加工成品">
   <el-table-column label="成品" width="190">
    <template #default="scope">
     <div class="derivative-cell">
      <img class="thumb" :src="editingImageUrl(scope.row.id)" loading="lazy" alt="加工成品缩略图"/>
      <span>第 {{ scope.row.version }} 版 · {{ versionTypeText(scope.row.derivative_type) }}</span>
     </div>
    </template>
   </el-table-column>
   <el-table-column label="来源原图" width="92">
    <template #default="scope"><img class="thumb" :src="imageUrl(scope.row.source_sha)" loading="lazy" alt="来源原图缩略图"/></template>
   </el-table-column>
   <el-table-column label="处理方案" min-width="130">
    <template #default="scope">{{ scope.row.recipe_name || '未记录方案' }}</template>
   </el-table-column>
   <el-table-column label="规格" width="116">
    <template #default="scope">{{ scope.row.width }} × {{ scope.row.height }}</template>
   </el-table-column>
   <el-table-column label="审核" width="150">
    <template #default="scope">
     <el-tag type="success" size="small" effect="plain">{{ reviewText(scope.row.review_status) }}</el-tag>
     <span class="muted time-text">{{ formatTime(scope.row.reviewed_at) }}</span>
    </template>
   </el-table-column>
   <el-table-column label="发布状态" width="96">
    <template #default="scope">{{ publicationText(scope.row) }}</template>
   </el-table-column>
   <el-table-column label="操作" width="86" fixed="right">
    <template #default="scope">
     <el-button link type="primary" size="small" @click="compareTarget=scope.row">对比</el-button>
    </template>
   </el-table-column>
  </el-table>
 </div>

 <!-- 素材管理·加工成品卡片视图：只读，点击卡片打开对比 -->
 <div class="gallery" v-if="page==='素材管理' && mediaScope==='derivatives' && viewMode==='cards' && !approvedError && !approvedBusy">
  <article v-for="item in approvedItems" :key="item.id" @click="compareTarget=item">
   <img :src="editingImageUrl(item.id)" loading="lazy" alt="加工成品"/>
   <div class="meta">
    <el-tag size="small" effect="plain">第 {{ item.version }} 版 · {{ versionTypeText(item.derivative_type) }}</el-tag>
    <el-tag size="small" effect="plain">{{ item.recipe_name || '未记录方案' }}</el-tag>
    <el-tag size="small" type="success" effect="plain">{{ reviewText(item.review_status) }}</el-tag>
    <el-tag size="small" type="info" effect="plain">{{ publicationText(item) }}</el-tag>
   </div>
  </article>
 </div>
 <el-empty v-if="page==='素材管理' && mediaScope==='derivatives' && viewMode==='cards' && !approvedItems.length && !approvedBusy && !approvedError"
           description="暂无已通过审核的加工成品"/>

 <!-- 智能检索页继续用卡片视图 -->
 <div class="gallery" v-if="page!=='素材管理' || (mediaScope==='assets' && viewMode==='cards')">
  <article v-for="item in items" :key="item.image_sha" @click="openItem(item)">
    <img :src="imageUrl(item.image_sha)" loading="lazy" alt="美甲素材"/>
    <div class="meta">
      <small v-if="item.score!==undefined" class="score">相关性 {{item.score.toFixed(3)}}</small>
      <el-tag v-for="tag in cardTags(item)" :key="tag" size="small" effect="plain">{{tag}}</el-tag>
      <el-tag v-if="!cardTags(item).length" size="small" :type="emptyTone(item)" effect="plain">{{emptyLabel(item)}}</el-tag>
    </div>
  </article>
</div>
 <el-empty v-if="!items.length && !(page==='素材管理' && (mediaScope==='derivatives' || approvedBusy))" description="暂无匹配素材"/>
 <el-pagination v-if="page==='素材管理' && (mediaScope==='assets' || approvedTotal>0)" v-model:current-page="current" :page-size="24" :total="mediaScope==='derivatives'?approvedTotal:total" layout="prev,pager,next" @current-change="changePage"/>

 <el-dialog append-to-body :model-value="!!compareTarget" title="原图 / 加工成品对比"
            width="min(680px,92vw)" class="workspace-dialog" @close="compareTarget=null">
  <template v-if="compareTarget">
   <el-descriptions :column="2" border size="small" class="compare-info">
    <el-descriptions-item label="成品">第 {{ compareTarget.version }} 版 · {{ versionTypeText(compareTarget.derivative_type) }}</el-descriptions-item>
    <el-descriptions-item label="处理方案">{{ compareTarget.recipe_name || '未记录方案' }}</el-descriptions-item>
    <el-descriptions-item label="成品尺寸">{{ compareTarget.width }} × {{ compareTarget.height }}</el-descriptions-item>
    <el-descriptions-item label="审核时间">{{ formatTime(compareTarget.reviewed_at) }}</el-descriptions-item>
    <el-descriptions-item label="审核状态">{{ reviewText(compareTarget.review_status) }}</el-descriptions-item>
    <el-descriptions-item label="发布状态">{{ publicationText(compareTarget) }}</el-descriptions-item>
   </el-descriptions>
   <CompareViewer :original-url="compareOriginalUrl" :derivative-url="compareDerivativeUrl"
                  :derivative-meta="`${compareTarget.width}×${compareTarget.height} · 第 ${compareTarget.version} 版`"/>
  </template>
 </el-dialog>

 <!-- 云端操作弹框：云端上传、云端删除、删除标记与永久删除都在弹框内按需打开 -->
 <el-dialog v-if="page==='素材管理' && mediaScope==='assets'" v-model="cloudDialogOpen" title="云端操作"
            width="min(920px,92vw)" class="workspace-dialog cloud-ops-dialog" append-to-body destroy-on-close>
  <CloudUpload/>
 </el-dialog>
 </div>
</template>
<style scoped>
.score { color: #817989; }
.gallery .meta { min-height: 0; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; padding-top: 8px; }
.gallery .meta p { margin: 0; }
.cloud-bar{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.cloud-ops-dialog :deep(.el-dialog__body){max-height:72vh;overflow-y:auto}
.cloud-ops-dialog :deep(.cloud-upload){border:none;box-shadow:none;padding:0;margin:0}
.cloud-bar .cloud-title{font-weight:600;color:#4b4453}
.cloud-bar .el-alert{flex-basis:100%}
.cloud-table-wrap{background:#fff;border:1px solid #eef0f2;border-radius:12px;padding:8px}
.thumb{width:52px;height:52px;object-fit:cover;border-radius:6px;display:block}
.derivative-cell{display:flex;align-items:center;gap:8px}
.time-text{display:block;font-size:12px;margin-top:2px}
.empty-hint{padding:24px;text-align:center;color:#817989}
.compare-info{margin-bottom:10px}
.media-toolbar{align-items:flex-start}
.toolbar-filters{display:flex;flex-wrap:wrap;align-items:center;gap:12px;flex:1;min-width:0}
.toolbar-filters > .el-input{flex:0 1 190px;min-width:140px}
.toolbar-filters > .el-select{flex:0 1 140px;width:auto}
.toolbar-actions{display:flex;align-items:center;gap:12px;margin-left:auto;flex-shrink:0}
.pending-notice{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:-4px 4px 14px}
@media(max-width:900px){.toolbar-actions{margin-left:0;width:100%}}
</style>
