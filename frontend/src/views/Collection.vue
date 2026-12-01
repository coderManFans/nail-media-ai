<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {zh,statusType} from '../labels'
type Task={id?:string;name:string;platform:string;keyword:string;input:string;limit:number;interval_hours:number;enabled:boolean;mode?:string}
const blank=():Task=>({name:'',platform:'baidu',keyword:'',input:'',limit:10,interval_hours:24,enabled:true})
const tasks=ref<Task[]>([]),history=ref<any[]>([]),job=ref<any>({}),draft=ref<Task>(blank()),open=ref(false),busy=ref(false),authorized=ref(false),error=ref('')
async function req(path:string,method='GET',body?:unknown){const r=await fetch('/api'+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok)throw new Error(await r.text());return r.json()}
async function action(fn:()=>Promise<void>){busy.value=true;error.value='';try{await fn()}catch(e){error.value=String(e)}finally{busy.value=false}}
async function refresh(){await action(async()=>{tasks.value=await req('/collection/tasks');history.value=await req('/collection/history');job.value=await req('/jobs')})}
function edit(t?:Task){draft.value=t?{...blank(),...t,name:t.name||t.id||''}:blank();open.value=true}
async function save(){await action(async()=>{const t=draft.value;tasks.value=await req('/collection/tasks'+(t.id?'/'+encodeURIComponent(t.id):''),t.id?'PUT':'POST',t);open.value=false;ElMessage.success('保存成功')})}
async function remove(t:Task){try{await ElMessageBox.confirm('删除任务配置？已有素材和历史记录保留。','确认删除')}catch{return}await action(async()=>{tasks.value=await req('/collection/tasks/'+encodeURIComponent(t.id!),'DELETE')})}
async function run(t:Task){await action(async()=>{job.value=await req('/jobs','POST',{kind:'collection',task_id:t.id,limit:t.limit,authorized:authorized.value});ElMessage.success('已提交执行')})}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{void refresh();timer=setInterval(()=>{if(!busy.value&&!open.value&&job.value.state==='running')void refresh()},3000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="view-content">
<el-alert v-if="error" :title="error" type="error" show-icon/>
<div class="panel"><div class="toolbar" style="justify-content:space-between"><h3>采集任务</h3><div><el-button @click="refresh">刷新</el-button><el-button type="primary" @click="edit()">新建采集任务</el-button></div></div>
<p class="muted">百度按关键词采集图片；小红书和抖音导入本地素材；TikTok 使用视频链接清单。立即执行不依赖完整流水线。</p>
<el-checkbox v-model="authorized">确认已获采集及保存授权</el-checkbox>
<el-table :data="tasks" v-loading="busy"><el-table-column label="任务名称" min-width="170"><template #default="s">{{s.row.name||s.row.id}}</template></el-table-column><el-table-column label="平台" width="110"><template #default="s">{{zh(s.row.platform)}}</template></el-table-column><el-table-column prop="keyword" label="关键词" min-width="120"/><el-table-column prop="limit" label="数量" width="75"/><el-table-column label="状态" width="90"><template #default="s">{{s.row.enabled?'启用':'停用'}}</template></el-table-column><el-table-column label="操作" width="220" fixed="right"><template #default="s"><el-button link type="primary" :disabled="!authorized||!s.row.enabled||busy||job.state==='running'" @click="run(s.row)">立即执行</el-button><el-button link :disabled="s.row.mode==='detail'" @click="edit(s.row)">编辑</el-button><el-button link type="danger" @click="remove(s.row)">删除</el-button></template></el-table-column></el-table></div>
<div class="panel"><h3>后台执行状态</h3><el-tag :type="statusType(job.state)">{{zh(job.state||'idle')}}</el-tag><pre>{{job.log||'暂无日志'}}</pre></div>
<div class="panel"><h3>采集历史</h3><el-table :data="history"><el-table-column prop="id" label="任务编号" min-width="140"/><el-table-column label="平台"><template #default="s">{{zh(s.row.platform)}}</template></el-table-column><el-table-column label="结果"><template #default="s">{{zh(s.row.status)}}</template></el-table-column><el-table-column label="详情" min-width="240" show-overflow-tooltip><template #default="s">{{JSON.stringify(s.row)}}</template></el-table-column></el-table></div>
<el-dialog v-model="open" append-to-body class="workspace-dialog" :title="draft.id?'编辑采集任务':'新建采集任务'" width="min(560px,92vw)"><el-form label-position="top"><el-form-item label="任务名称" required><el-input v-model="draft.name"/></el-form-item><el-form-item label="采集平台"><el-select v-model="draft.platform" :disabled="!!draft.id"><el-option v-for="p in ['baidu','xiaohongshu','douyin','tiktok']" :key="p" :label="zh(p)" :value="p"/></el-select></el-form-item><el-form-item v-if="['baidu','tiktok'].includes(draft.platform)" label="关键词" required><el-input v-model="draft.keyword"/></el-form-item><el-form-item v-if="draft.platform!=='baidu'" :label="draft.platform==='tiktok'?'视频链接清单路径':'本地导入目录'" required><el-input v-model="draft.input" placeholder="相对于 config 目录的路径"/></el-form-item><div class="tag-form-grid"><el-form-item label="单次采集数量"><el-input-number v-model="draft.limit" :min="1" :max="20"/></el-form-item><el-form-item label="调度间隔（小时）"><el-input-number v-model="draft.interval_hours" :min="1" :max="8760"/></el-form-item></div><el-form-item label="启用状态"><el-switch v-model="draft.enabled" active-text="启用" inactive-text="停用"/></el-form-item><p class="muted">间隔供已有调度器使用，页面不会自动启动周期调度。</p></el-form><template #footer><el-button @click="open=false">取消</el-button><el-button type="primary" :loading="busy" :disabled="!draft.name.trim()||(['baidu','tiktok'].includes(draft.platform)&&!draft.keyword.trim())||(draft.platform!=='baidu'&&!draft.input.trim())" @click="save">保存</el-button></template></el-dialog>
</div>
</template>
