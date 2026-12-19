<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
import {useWorkspace} from '../composables/useWorkspace'
import {zh,stageLabel,statusType} from '../labels'
const {error,reviews,state,imageUrl}=useWorkspace()
const history=ref<any[]>([]),historyOpen=ref(false)
async function showHistory(row:any){try{history.value=(await req('/nail-part-candidates/'+row.image_sha+'/history')).items;historyOpen.value=true}catch(e){error.value=String(e)}}
const candidates=ref<any[]>([]),total=ref(0),page=ref(1),job=ref<any>({}),limit=ref(3),retryFailed=ref(true),scope=ref('foot'),force=ref(false),full=ref(false),chosen=ref<any[]>([]),reviewModel=ref('qwen2.5vl:7b'),imageSha=ref(''),busy=ref(false)
async function req(path:string,options?:RequestInit){const r=await fetch('/api'+path,options);if(!r.ok)throw new Error('请求失败 '+r.status+' '+(await r.text()).slice(0,200));return r.json()}
const batchBusy=ref(false)
const rowKey=(row:any)=>JSON.stringify([row.image_sha,row.source_model,row.review_model])
const selectable=(row:any)=>row.state==='review'
const confirmable=(row:any)=>selectable(row)&&['hand','foot','both'].includes(row.candidate.nail_part)
const confirmCount=computed(()=>chosen.value.filter(confirmable).length)
let refreshSeq=0
async function refresh(forceRefresh=false){
  if(batchBusy.value&&!forceRefresh)return
  const seq=++refreshSeq
try{const r=await req('/nail-part-candidates?limit=24&offset='+((page.value-1)*24));if(seq!==refreshSeq||batchBusy.value&&!forceRefresh)return; if(JSON.stringify(candidates.value)!==JSON.stringify(r.items)){candidates.value=r.items};total.value=r.total;job.value=await req('/jobs')}catch(e){error.value=String(e)}}
async function start(){busy.value=true;try{await req('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'nail_part_review',limit:limit.value,retry_failed:retryFailed.value,scope:scope.value,force:force.value,full:full.value,review_model:reviewModel.value,image_sha:scope.value==='selected'?imageSha.value:null})});await refresh()}catch(e){error.value=String(e)}finally{busy.value=false}}
const decisionRow=ref<any>(null),decisionPart=ref('unknown'),decisionMode=ref('candidate'),decisionBusy=ref(false)
function confirm(row:any){
  decisionRow.value=row
  decisionPart.value=row.candidate.nail_part||'unknown'
  decisionMode.value=confirmable(row)?'candidate':'manual'
}
async function saveDecision(){
  if(!decisionRow.value||decisionBusy.value)return
  const row=decisionRow.value
  decisionBusy.value=true
  try{
    const params=new URLSearchParams({source_model:row.source_model,review_model:row.review_model})
    if(decisionMode.value==='manual')params.set('override_part',decisionPart.value)
    await req('/nail-part-candidates/'+row.image_sha+'/confirm?'+params,{method:'POST'})
    decisionRow.value=null
    ElMessage.success('人工标签已保存')
    await refresh()
  }catch(e){ElMessage.error(String(e))}finally{decisionBusy.value=false}
}
const batchManualOpen=ref(false),batchPart=ref('')
async function batch(action:string,override?:string){
  if(batchBusy.value)return
  const rows=chosen.value.filter(action==='confirm'&&!override?confirmable:selectable).map(row=>({...row}))
  if(!rows.length)return
  batchBusy.value=true
  ++refreshSeq
  try{
    await ElMessageBox.confirm(override?'将 '+rows.length+' 条素材部位修改为 '+zh(override)+'，保留其他原始标签？':'确认'+(action==='confirm'?'采用':'拒绝')+'选中的 '+rows.length+' 条候选？','批量操作')
    batchManualOpen.value=false
    let failures=0
    for(const row of rows){
      try{await req('/nail-part-candidates/'+row.image_sha+'/'+action+'?'+new URLSearchParams({source_model:row.source_model,review_model:row.review_model,...(override?{override_part:override}:{})}),{method:'POST'})}catch{failures++}
    }
    chosen.value=[]
    table.value?.clearSelection()
    await refresh(true)
    ElMessage[failures?'warning':'success']('成功 '+(rows.length-failures)+' 条，失败 '+failures+' 条')
  }catch{}finally{batchBusy.value=false}
}
const table=ref()
function changePage(){chosen.value=[];table.value?.clearSelection();void refresh()}
let timer:ReturnType<typeof setInterval>;onMounted(()=>{void refresh();timer=setInterval(()=>{if(!chosen.value.length&&!batchBusy.value&&!decisionRow.value)void refresh()},3000)});onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="view-content"><h3>手足专项复核</h3><div class="toolbar"><el-select v-model="scope" style="width:180px"><el-option label="足部标签素材" value="foot"/><el-option label="自动异常素材" value="anomaly"/><el-option label="全部未人工确认素材" value="all"/><el-option label="指定素材" value="selected"/></el-select><el-input v-if="scope==='selected'" v-model="imageSha" placeholder="素材 SHA256" style="width:240px"/><el-select v-model="reviewModel" style="width:170px"><el-option label="qwen2.5vl:7b" value="qwen2.5vl:7b"/><el-option label="qwen3.5:9b" value="qwen3.5:9b"/></el-select><el-checkbox v-model="full">全字段重新打标</el-checkbox><el-checkbox v-model="force">重新识别已有候选</el-checkbox><el-input-number v-model="limit" :min="1" :max="100"/><el-checkbox v-model="retryFailed">重试失败素材</el-checkbox><el-button type="primary" :loading="busy" :disabled="job.state==='running'||job.state==='cancelling'" @click="start">启动专项识别</el-button><el-button @click="refresh()">刷新</el-button><span v-if="job.kind==='nail_part_review'">{{zh(job.state)}}</span></div><div class="toolbar"><el-button :disabled="!confirmCount||batchBusy" @click="batch('confirm')">批量确认 ({{confirmCount}})</el-button><el-button :disabled="!chosen.length||batchBusy" @click="batch('reject')">批量拒绝 ({{chosen.length}})</el-button><el-button :disabled="!chosen.length||batchBusy" @click="batchPart='';batchManualOpen=true">批量指定部位</el-button><span>仅待复核记录可勾选，已选 {{chosen.length}} 条</span></div><el-table ref="table" :row-key="rowKey" @selection-change="(v:any[])=>chosen=v.filter(selectable)" :data="candidates" empty-text="暂无专项复核结果"><el-table-column type="selection" :selectable="selectable"/><el-table-column label="素材" width="100"><template #default="s"><el-image :src="imageUrl(s.row.image_sha)" :preview-src-list="[imageUrl(s.row.image_sha)]" preview-teleported style="width:64px;height:64px" fit="cover"/></template></el-table-column><el-table-column label="原始部位"><template #default="s">{{zh(s.row.candidate.original_part||'unknown')}}</template></el-table-column><el-table-column label="候选部位"><template #default="s">{{zh(s.row.candidate.nail_part||'unknown')}}</template></el-table-column><el-table-column label="视觉依据或失败原因"><template #default="s">{{s.row.candidate.evidence||s.row.candidate.error||"—"}}<p v-for="e in s.row.candidate.validation_errors||[]" :key="e.field+e.type">{{e.field||"响应格式"}}：{{e.type}}</p></template></el-table-column><el-table-column label="完整标签候选"><template #default="s"><div v-if="s.row.candidate.full_tags">颜色：{{s.row.candidate.full_tags.colors?.join("、")}}；款式：{{s.row.candidate.full_tags.styles?.join("、")}}；甲型：{{zh(s.row.candidate.full_tags.nail_shape)}}</div><span v-else>仅部位</span></template></el-table-column><el-table-column label="置信度"><template #default="s">{{s.row.candidate.confidence===undefined?'未知':Math.round(s.row.candidate.confidence*100)+'%'}}</template></el-table-column><el-table-column label="状态"><template #default="s">{{s.row.state==='confirmed'?'已确认':zh(s.row.state)}}</template></el-table-column><el-table-column label="操作"><template #default="s"><el-button @click="showHistory(s.row)">历史</el-button><el-button v-if="selectable(s.row)" @click="confirm(s.row)">确认部位</el-button></template></el-table-column></el-table><el-pagination v-model:current-page="page" :page-size="24" :total="total" @current-change="changePage"/><el-dialog :model-value="!!decisionRow" title="确认部位" width="min(520px,90vw)" :close-on-click-modal="false" @close="decisionRow=null"><template v-if="decisionRow"><el-image :src="imageUrl(decisionRow.image_sha)" fit="contain" style="width:100%;height:180px;cursor:zoom-in" :preview-src-list="[imageUrl(decisionRow.image_sha)]" :z-index="3000" preview-teleported hide-on-click-modal/><p>原始部位：{{zh(decisionRow.candidate.original_part||'unknown')}}；AI 候选：{{zh(decisionRow.candidate.nail_part||'unknown')}}</p><el-radio-group v-model="decisionMode"><el-radio value="candidate" :disabled="!confirmable(decisionRow)">采用 AI 候选</el-radio><el-radio value="manual">自定义修改</el-radio></el-radio-group><div v-if="decisionMode==='manual'"><p>人工指定部位</p><el-select v-model="decisionPart" style="width:100%"><el-option label="手部" value="hand"/><el-option label="足部" value="foot"/><el-option label="手足都有" value="both"/><el-option label="未知" value="unknown"/></el-select><p>仅修改原始标签的美甲部位，保留其他标签及 AI 候选。</p></div><p v-else>{{decisionRow.candidate.full_tags?'采用全字段候选，将更新全部标签。':'仅修改美甲部位。'}}</p></template><template #footer><el-button :disabled="decisionBusy" @click="decisionRow=null">取消</el-button><el-button type="primary" :loading="decisionBusy" @click="saveDecision">确定</el-button></template></el-dialog><el-dialog v-model="batchManualOpen" title="批量指定部位" width="min(480px,90vw)"><p>已选 {{chosen.length}} 条，仅修改部位，保留其他原始标签。</p><el-select v-model="batchPart" placeholder="请选择部位"><el-option label="手部" value="hand"/><el-option label="足部" value="foot"/><el-option label="手足都有" value="both"/><el-option label="未知" value="unknown"/></el-select><template #footer><el-button @click="batchManualOpen=false">取消</el-button><el-button type="primary" :disabled="!batchPart||batchBusy" @click="batch('confirm',batchPart)">确定</el-button></template></el-dialog><el-dialog v-model="historyOpen" title="历史识别候选"><el-table :data="history"><el-table-column prop="review_model" label="模型"/><el-table-column prop="updated_at" label="时间"/><el-table-column label="部位"><template #default="s">{{zh(s.row.candidate.nail_part||"unknown")}}</template></el-table-column><el-table-column prop="candidate.evidence" label="依据"/></el-table></el-dialog><h3>常规复核</h3><el-table :data="reviews"><el-table-column label="素材" width="100"><template #default="s"><img class="thumb" :src="imageUrl(s.row.image_sha)"/></template></el-table-column><el-table-column label="状态" min-width="130"><template #default="s"><el-tag :type="statusType(s.row.state)">{{zh(s.row.state)}}</el-tag></template></el-table-column><el-table-column prop="backup_model" label="复核模型"/><el-table-column label="异常或分歧"><template #default="s">{{s.row.detail.error?zh(s.row.detail.error):(s.row.detail.differences?.map(zh).join('、')||'—')}}</template></el-table-column></el-table><p class="muted">显示前100条复核记录，暂不支持人工修改。</p></div>
</template>
