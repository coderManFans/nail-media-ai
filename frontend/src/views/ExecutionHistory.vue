<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {zh,statusType,stageLabel} from '../labels'
type Stage={stage:string;status:string;attempts:number;payload:string}
type Run={id:string;task_id:string;state:string;started:number;ended?:number;payload?:Record<string,any>;attempts?:any[];stages?:Stage[]}
const rows=ref<Run[]>([]),total=ref(0),page=ref(1),taskId=ref(''),busy=ref(false),error=ref(''),detail=ref<Run|null>(null)
const size=20
const date=(n?:number)=>n?new Date(n*1000).toLocaleString('zh-CN'):'—'
async function req(path:string,method='GET'){
 const r=await fetch('/api'+path,{method})
 if(!r.ok)throw new Error('HTTP '+r.status+' '+await r.text())
 return r.json()
}
async function action(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=String(e)}finally{busy.value=false}
}
async function load(){
 const q=new URLSearchParams({limit:String(size),offset:String((page.value-1)*size)})
 if(taskId.value.trim())q.set('task_id',taskId.value.trim())
 const result=await req('/collection/runs?'+q)
 rows.value=result.items;total.value=result.total
 if(detail.value)detail.value=await req('/collection/runs/'+encodeURIComponent(detail.value.id))
}
function refresh(){return action(load)}
function filter(){page.value=1;void refresh()}
function show(row:Run){return action(async()=>{detail.value=await req('/collection/runs/'+encodeURIComponent(row.id))})}
function canResume(row:Run){return !['running','cancelling','cancelled'].includes(row.state)&&!!row.stages?.some(s=>s.status!=='success')}
async function resume(row:Run){
 try{await ElMessageBox.confirm('保留成功阶段，从未完成阶段继续，不重新采集。','确认加工恢复')}catch{return}
 await action(async()=>{await req('/collection/runs/'+encodeURIComponent(row.id)+'/resume','POST');ElMessage.success('加工恢复已受理，请查看后台执行状态');await load()})
}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{void refresh();timer=setInterval(()=>void refresh(),5000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="view-content">
 <el-alert v-if="error" :title="error" type="error" show-icon/>
 <div class="panel">
 <div class="toolbar"><h3>执行历史</h3><el-input v-model="taskId" placeholder="按任务编号筛选" clearable style="max-width:240px" @keyup.enter="filter"/><el-button @click="filter">查询</el-button><el-button @click="refresh">刷新</el-button></div>
 <el-table :data="rows" v-loading="busy">
 <el-table-column prop="task_id" label="任务编号" min-width="160" show-overflow-tooltip/>
 <el-table-column label="执行状态" width="120"><template #default="s"><el-tag :type="statusType(s.row.state)">{{zh(s.row.state)}}</el-tag></template></el-table-column>
 <el-table-column label="开始时间" min-width="170"><template #default="s">{{date(s.row.started)}}</template></el-table-column>
 <el-table-column label="结束时间" min-width="170"><template #default="s">{{date(s.row.ended)}}</template></el-table-column>
 <el-table-column label="操作" width="100"><template #default="s"><el-button link type="primary" @click="show(s.row)">查看详情</el-button></template></el-table-column>
 </el-table>
 <el-pagination v-model:current-page="page" :page-size="size" :total="total" layout="total,prev,pager,next" @current-change="refresh"/>
 <p class="muted">此处展示新版持久化执行记录，旧版采集历史仍保留在采集任务页。</p>
 </div>
 <el-dialog :model-value="!!detail" append-to-body title="任务执行详情" width="min(800px,94vw)" @close="detail=null">
 <template v-if="detail">
 <el-descriptions :column="2" border><el-descriptions-item label="任务编号">{{detail.task_id}}</el-descriptions-item><el-descriptions-item label="状态">{{zh(detail.state)}}</el-descriptions-item><el-descriptions-item label="开始时间">{{date(detail.started)}}</el-descriptions-item><el-descriptions-item label="结束时间">{{date(detail.ended)}}</el-descriptions-item></el-descriptions>
 <h3>加工阶段</h3>
 <el-table :data="detail.stages||[]"><el-table-column label="阶段"><template #default="s">{{stageLabel(s.row.stage)}}</template></el-table-column><el-table-column label="状态"><template #default="s"><el-tag :type="statusType(s.row.status)">{{zh(s.row.status)}}</el-tag></template></el-table-column><el-table-column prop="attempts" label="执行次数"/><el-table-column prop="payload" label="结果" show-overflow-tooltip/></el-table>
 <el-button v-if="canResume(detail)" type="primary" :disabled="busy" @click="resume(detail)">从失败阶段继续</el-button>
 <h3>采集尝试及诊断</h3><div v-for="(a,i) in detail.attempts||[]" :key="i"><p>第 {{a.attempt||i+1}} 次 · {{date(a.started)}} — {{date(a.ended)}}</p><p v-for="d in a.payload?.diagnostics||[]" :key="d.code">{{d.message}}：{{d.action}}</p></div>
 </template>
 </el-dialog>
</div>
</template>
