<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import ExecutionReport from '../components/ExecutionReport.vue'
import {zh,statusType,runStatus,diagnosticSummary} from '../labels'
type Task={id?:string;name:string;platform:string;keyword:string;input:string;specified_ids?:string[];show_browser?:boolean|null;limit:number;interval_hours:number;enabled:boolean;scheduled:boolean;postprocess:string[];sleep_seconds?:number;cooldown_minutes?:number;mode?:string;execution?:{status:string;next_at:number;attempts:number}}
// 新建任务默认勾"聚类 + AI 标签"：采集完自动打标，避免用户手动补打
const blank=():Task=>({name:'',platform:'baidu',keyword:'',input:'',specified_ids:[],limit:10,interval_hours:24,enabled:true,scheduled:false,show_browser:true,sleep_seconds:6,cooldown_minutes:15,postprocess:['frames','cluster','primary_tags']})
// 采集方式：实时（指定内容）/ 关键词发现（搜索）/ 本地导入 / 链接清单；前两种都要登录
type CollectMode='live'|'search'|'import'|'link_list'
const social=(platform:string)=>platform==='xiaohongshu'||platform==='douyin'
const modeOf=(task:Task):CollectMode=>{
  if(task.specified_ids?.length||task.mode==='detail') return 'live'
  if(task.mode==='search') return 'search'
  // TikTok 两条路：关键词搜索（真实浏览器）或视频链接清单
  if(task.platform==='tiktok') return task.input? 'link_list':'search'
  if(social(task.platform)) return task.input? 'import':'search'
  return 'live'
}
const modeText=(task:Task)=>{
  const mode=modeOf(task)
  if(mode==='live') return task.platform==='baidu'?'关键词采集':'实时采集'
  if(mode==='search') return '关键词发现'
  return mode==='import'?'本地导入':'链接清单'
}
const draftMode=ref<CollectMode>('search')
const idsText=ref('')
const parseIds=()=>idsText.value.split(/[\s,，;；]+/).map(item=>item.trim()).filter(Boolean)
const formValid=()=>{
  if(!draft.value.name.trim()) return false
  if(draft.value.platform==='baidu') return !!draft.value.keyword.trim()
  if(draft.value.platform==='tiktok') return !!draft.value.keyword.trim()
    &&(draftMode.value==='search'||!!draft.value.input.trim())
  if(draftMode.value==='live') return parseIds().length>0
  if(draftMode.value==='search') return !!draft.value.keyword.trim()
  return !!draft.value.input.trim()
}
type Session={platform:string;label:string;requires_login:boolean;logged_in:boolean;hint:string;mode?:string;last_login?:number|null;login_required_for_live?:boolean;session_present?:boolean;login_supported?:boolean;login_running?:boolean;login_started_at?:number|null;cooldown_seconds?:number;cooldown_strikes?:number}
const tasks=ref<Task[]>([]),history=ref<any[]>([]),job=ref<any>({}),draft=ref<Task>(blank()),open=ref(false),busy=ref(false),error=ref('')
const sessions=ref<Session[]>([])
const sessionOf=(platform:string)=>sessions.value.find(item=>item.platform===platform)
// 采集前必须先登录对应平台；"确认授权"勾选框已按负责人要求移除
const needsLogin=(platform:string)=>!!sessionOf(platform)?.requires_login&&!sessionOf(platform)?.logged_in
// 冷却中（防风控）：按钮提前变灰并说明原因，不让用户白点一次
const coolingDown=(platform:string)=>(sessionOf(platform)?.cooldown_seconds||0)>0
const cooldownLeft=(platform:string)=>{
  const seconds=sessionOf(platform)?.cooldown_seconds||0
  return Math.max(1,Math.ceil(seconds/60))+' 分钟'
}
const cooldownReason=(platform:string)=>{
  const strikes=sessionOf(platform)?.cooldown_strikes||0
  return strikes?`连续 ${strikes} 次没抓到内容，冷却自动延长；还需 ${cooldownLeft(platform)}`:`为避免平台风控，还需 ${cooldownLeft(platform)}`
}
const loginHint=(platform:string)=>sessionOf(platform)?.hint||''
const loginStateText=(item:Session)=>{
  if(item.login_running) return '登录中，等待扫码'
  if(item.session_present) return '已登录'          // 真的登录过就显示已登录，不看任务模式
  if(item.requires_login) return '需要登录'
  if(item.login_required_for_live) return (item.mode==='link_list'?'链接清单':'本地导入')+' · 未登录'
  return '无需登录'
}
const loginStateType=(item:Session):'success'|'danger'|'info'=>{
  if(item.session_present && !item.login_running) return 'success'
  if(item.requires_login) return 'danger'
  return 'info'
}
async function req(path:string,method='GET',body?:unknown){const r=await fetch('/api'+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok)throw new Error(await r.text());return r.json()}
async function action(fn:()=>Promise<void>){busy.value=true;error.value='';try{await fn()}catch(e){error.value=String(e)}finally{busy.value=false}}
const scheduler=ref({enabled:false,worker_active:false})
const blockedTasks=()=>tasks.value.filter(task=>task.enabled&&needsLogin(task.platform))
async function schedulerAction(start:boolean){await action(async()=>{await req('/collection/scheduler/'+(start?'start':'stop'),'POST');scheduler.value=await req('/collection/scheduler');ElMessage.success(start?'启动请求已受理':'停止请求已受理，当前任务自然结束')})}
async function reset(t:Task){try{await ElMessageBox.confirm('恢复任务为待执行状态？','确认恢复')}catch{return}await action(async()=>{await req('/collection/tasks/'+encodeURIComponent(t.id!)+'/reset','POST');tasks.value=await req('/collection/tasks');ElMessage.success('已恢复为待执行')})}
const loginBusy=ref('')
// 去登录：拉起 MediaCrawler 扫码登录（只登录、不采集），页面每 3 秒自动检测登录结果
async function startLogin(item:Session){loginBusy.value=item.platform;await action(async()=>{
  try{await req('/collection/sessions/'+item.platform+'/login','POST');ElMessage.success('已打开浏览器，请用手机 App 扫码登录')}
  catch(e){ElMessage.warning(String(e).replace(/^Error:\s*\d+\s*:?\s*/,''))}
  sessions.value=(await req('/collection/sessions')).items})}
async function cancelLogin(item:Session){loginBusy.value=item.platform;await action(async()=>{
  await req('/collection/sessions/'+item.platform+'/login','DELETE')
  sessions.value=(await req('/collection/sessions')).items;ElMessage.success('已取消登录')})}
async function refresh(){await action(async()=>{tasks.value=await req('/collection/tasks');history.value=await req('/collection/history');job.value=await req('/jobs');scheduler.value=await req('/collection/scheduler');sessions.value=(await req('/collection/sessions')).items})}
function edit(t?:Task){draft.value=t?{...blank(),...t,name:t.name||t.id||''}:blank()
  draftMode.value=t?modeOf(t):'live'
  idsText.value=(t?.specified_ids||[]).join('\n')
  open.value=true}
async function save(){await action(async()=>{
  const t={...draft.value}
  if(social(t.platform)){
    t.specified_ids=draftMode.value==='live'?parseIds():[]
    if(draftMode.value==='live'){t.input='';t.keyword=''}
    if(draftMode.value==='search'){t.input=''}
    if(draftMode.value==='import'){t.keyword=''}
  }else{t.specified_ids=[]
    // TikTok 两条路互斥：关键词搜索不带清单路径，链接清单不丢关键词（用来筛条目）
    if(t.platform==='tiktok'&&draftMode.value==='search'){t.input=''}}
  tasks.value=await req('/collection/tasks'+(t.id?'/'+encodeURIComponent(t.id):''),t.id?'PUT':'POST',t)
  open.value=false;ElMessage.success('保存成功')})}
async function remove(t:Task){try{await ElMessageBox.confirm('删除任务配置？已有素材和历史记录保留。','确认删除')}catch{return}await action(async()=>{tasks.value=await req('/collection/tasks/'+encodeURIComponent(t.id!),'DELETE')})}
async function run(t:Task){if(needsLogin(t.platform)){ElMessage.warning(loginHint(t.platform)||'该平台需要先登录');return}
  if(coolingDown(t.platform)){ElMessage.warning(cooldownReason(t.platform));return}await action(async()=>{job.value=await req('/jobs','POST',{kind:'collection',task_id:t.id,limit:t.limit});ElMessage.success('已提交执行')})}
async function cancel(){try{await ElMessageBox.confirm('停止当前后台任务？已入库素材将保留。','确认取消')}catch{return}await action(async()=>{job.value=await req('/jobs/cancel','POST');ElMessage.success('已发送停止请求')})}
const detail=ref<any>(null)
let timer:ReturnType<typeof setInterval>
onMounted(()=>{void refresh();timer=setInterval(()=>{if(!busy.value&&!open.value)void refresh()},3000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="view-content">
<el-alert v-if="error" :title="error" type="error" show-icon/>
<div class="panel"><div class="toolbar" style="justify-content:space-between"><h3>采集任务</h3><div><el-button @click="refresh">刷新</el-button><el-button type="primary" @click="edit()">新建采集任务</el-button></div></div>
<p class="muted">百度按关键词采集图片（无需登录）；小红书、抖音需要登录后采集；TikTok 使用视频链接清单（该模式无需登录）。</p>
<div class="session-bar">
  <span class="muted">平台登录：</span>
  <span v-for="item in sessions" :key="item.platform" class="session-item">
    <el-tag :type="loginStateType(item)" size="small">{{ item.label }} {{ loginStateText(item) }}</el-tag>
    <el-button v-if="item.login_supported&&!item.session_present&&!item.login_running" link type="primary" size="small" :disabled="loginBusy===item.platform" @click="startLogin(item)">去登录</el-button>
    <el-button v-if="item.login_running" link type="warning" size="small" :disabled="loginBusy===item.platform" @click="cancelLogin(item)">取消登录</el-button>
  </span>
  <span v-if="blockedTasks().length" class="muted warn">
    未登录：{{ blockedTasks().map(task=>task.name||task.id).join('、') }}——请先在 MediaCrawler 扫码登录后再采集。
  </span>
  <el-button link @click="refresh">重新检测</el-button>
</div>
<div class="toolbar"><strong>调度器：</strong><el-tag :type="scheduler.worker_active?'success':'info'">{{scheduler.worker_active?(scheduler.enabled?'运行中':'启动或停止中'):(scheduler.enabled?'工作进程未运行':'已停止')}}</el-tag><el-button type="primary" :disabled="busy||!!blockedTasks().length||scheduler.worker_active" @click="schedulerAction(true)">启动调度</el-button><el-button :disabled="busy||!scheduler.enabled" @click="schedulerAction(false)">停止调度</el-button></div>
<el-table :data="tasks" v-loading="busy"><el-table-column label="任务名称" min-width="170"><template #default="s">{{s.row.name||s.row.id}}</template></el-table-column><el-table-column label="平台" width="110"><template #default="s">{{zh(s.row.platform)}}</template></el-table-column><el-table-column label="采集方式" width="110"><template #default="s">{{modeText(s.row)}}</template></el-table-column><el-table-column prop="keyword" label="关键词" min-width="120"/><el-table-column prop="limit" label="数量" width="75"/><el-table-column label="状态" width="90"><template #default="s">{{s.row.enabled?'启用':'停用'}}</template></el-table-column><el-table-column label="调度方式" width="110"><template #default="s">{{s.row.scheduled?'周期执行':'手动执行'}}</template></el-table-column><el-table-column label="执行状态" min-width="130"><template #default="s">{{({blocked:'等待人工处理',retry_wait:'等待重试',pending:'待执行',running:'运行中',failed:'执行失败',success:'执行成功',empty_or_filtered:'无新增素材',unconfigured:'配置错误',cancelling:'取消中',cancelled:'已取消'} as Record<string,string>)[s.row.execution?.status||'pending']||'待确认'}}</template></el-table-column><el-table-column label="下次执行" min-width="170"><template #default="s">{{s.row.enabled&&s.row.scheduled&&s.row.execution?.next_at&&!['blocked','failed','unconfigured','running','cancelling','cancelled'].includes(s.row.execution.status)?new Date(s.row.execution.next_at*1000).toLocaleString('zh-CN'):'—'}}</template></el-table-column><el-table-column label="操作" width="280" fixed="right"><template #default="s"><el-tooltip :content="cooldownReason(s.row.platform)" :disabled="!coolingDown(s.row.platform)" placement="top"><span><el-button link type="primary" :disabled="needsLogin(s.row.platform)||coolingDown(s.row.platform)||!s.row.enabled||busy||['running','cancelling'].includes(job.state)||['running','cancelling','cancelled'].includes(s.row.execution?.status)" @click="run(s.row)">{{coolingDown(s.row.platform)?'冷却中':'立即执行'}}</el-button></span></el-tooltip><el-button v-if="['cancelled','blocked','failed','unconfigured'].includes(s.row.execution?.status)" link type="warning" :disabled="busy" @click="reset(s.row)">恢复</el-button><el-button link :disabled="s.row.mode==='detail'" @click="edit(s.row)">编辑</el-button><el-button link type="danger" @click="remove(s.row)">删除</el-button></template></el-table-column></el-table></div>
<div class="panel"><div class="toolbar" style="justify-content:space-between"><h3>后台执行状态</h3><el-button type="danger" plain :disabled="job.state!=='running'||busy" @click="cancel">取消当前任务</el-button></div><ExecutionReport :job="job"/></div>
<div class="panel"><h3>采集历史</h3><el-table :data="history"><el-table-column prop="id" label="任务编号" min-width="140"/><el-table-column label="平台"><template #default="s">{{zh(s.row.platform)}}</template></el-table-column><el-table-column label="结果"><template #default="s"><el-tag :type="statusType(s.row.status)">{{runStatus(s.row.status)}}</el-tag></template></el-table-column><el-table-column label="加工结果" min-width="160"><template #default="s"><div v-for="p in (s.row.processing||[])" :key="p.stage">{{zh(p.stage)}}：{{zh(p.status)}}（{{p.seconds}}秒）</div><span v-if="!s.row.processing?.length">未执行</span></template></el-table-column><el-table-column label="执行详情" width="100"><template #default="s"><el-button link @click="detail=s.row">查看详情</el-button></template></el-table-column><el-table-column label="执行次数" width="100"><template #default="s">{{s.row.attempt||1}}</template></el-table-column><el-table-column label="失败原因及处理建议" min-width="300"><template #default="s"><div v-for="d in (s.row.diagnostics||[])" :key="d.code" style="padding:6px 0"><el-tag :type="d.retryable?'warning':'danger'">{{d.message}}</el-tag><div>{{d.action}}</div></div><div v-if="diagnosticSummary(s.row)" class="muted">{{diagnosticSummary(s.row)}}</div><div v-if="s.row.retry_scheduled">本次失败后安排重试：{{s.row.retry_after_seconds}} 秒</div><span v-if="!s.row.diagnostics?.length">{{s.row.status==='success'?'执行成功':s.row.status==='empty_or_filtered'?'没有新增有效素材':'暂无详细诊断'}}</span></template></el-table-column></el-table></div>
<el-dialog :model-value="!!detail" append-to-body class="workspace-dialog" title="采集执行详情" width="min(680px,92vw)" @close="detail=null"><template v-if="detail"><el-descriptions :column="2" border><el-descriptions-item label="任务编号">{{detail.id}}</el-descriptions-item><el-descriptions-item label="结果">{{runStatus(detail.status)}}</el-descriptions-item><el-descriptions-item label="开始时间">{{detail.started?new Date(detail.started*1000).toLocaleString('zh-CN'):'—'}}</el-descriptions-item><el-descriptions-item label="结束时间">{{detail.timestamp?new Date(detail.timestamp*1000).toLocaleString('zh-CN'):'—'}}</el-descriptions-item><el-descriptions-item label="耗时">{{detail.started&&detail.timestamp?Math.round(detail.timestamp-detail.started)+'秒':'—'}}</el-descriptions-item><el-descriptions-item label="执行次数">{{detail.attempt||1}}</el-descriptions-item><el-descriptions-item label="访问地址" :span="2"><template v-if="detail.access_url"><a v-for="line in String(detail.access_url).split('\n')" :key="line" :href="line" target="_blank" rel="noopener noreferrer" style="display:block;word-break:break-all">{{line}}</a></template><span v-else>—（本地导入不访问平台）</span></el-descriptions-item></el-descriptions><h3 style="margin-top:20px">异常及处理建议</h3><p v-for="d in (detail.diagnostics||[])" :key="d.code">{{d.message}}：{{d.action}}</p><h3>加工阶段</h3><p v-for="p in (detail.processing||[])" :key="p.stage">{{zh(p.stage)}}：{{zh(p.status)}}（{{p.seconds}}秒）</p></template></el-dialog><el-dialog v-model="open" append-to-body class="workspace-dialog" :title="draft.id?'编辑采集任务':'新建采集任务'" width="min(560px,92vw)"><el-form label-position="top"><el-form-item label="任务名称" required><el-input v-model="draft.name"/></el-form-item><el-form-item label="采集平台"><el-select v-model="draft.platform" :disabled="!!draft.id"><el-option v-for="p in ['baidu','xiaohongshu','douyin','tiktok']" :key="p" :label="zh(p)" :value="p"/></el-select></el-form-item><el-form-item v-if="draft.platform==='tiktok'" label="采集方式">
  <el-radio-group v-model="draftMode"><el-radio value="search">关键词搜索</el-radio><el-radio value="link_list">视频链接清单</el-radio></el-radio-group>
  <p class="muted">{{draftMode==='search'?'用已登录的真实浏览器打开 TikTok 搜索页，按人类节奏滚动取回视频链接；需要先登录。':'读本地整理的视频链接清单（JSON），不访问平台；关键词只用来在清单里挑条目。'}}</p>
</el-form-item>
<el-form-item v-if="['baidu','tiktok'].includes(draft.platform)" label="关键词" required><el-input v-model="draft.keyword"/></el-form-item>
<el-form-item v-if="social(draft.platform)" label="采集方式">
  <el-radio-group v-model="draftMode"><el-radio value="search">关键词发现</el-radio><el-radio value="live">实时采集（指定内容）</el-radio><el-radio value="import">本地导入</el-radio></el-radio-group>
</el-form-item>
<el-form-item v-if="social(draft.platform)&&draftMode==='search'" label="关键词" required>
  <el-input v-model="draft.keyword" placeholder="例如 美甲,美甲款式,圣诞美甲（逗号分隔可多个）"/>
  <p class="muted">按关键词搜索并下载匹配内容（抖音含视频与图文，视频会自动抽帧）。需要先登录；平台按页抓取（抖音 10 条/页、小红书 20 条/页），"单次采集数量"决定最终入库多少条。</p>
</el-form-item>
<el-form-item v-if="social(draft.platform)&&draftMode==='live'" label="链接或 ID" required>
  <el-input v-model="idsText" type="textarea" :rows="4" placeholder="每条一行，例如 https://www.xiaohongshu.com/explore/68a1b2c3…"/>
  <p class="muted">实时采集会用已登录的账号打开浏览器抓取这些内容的图片；条数不能超过单次采集数量。已识别 {{parseIds().length}} 条。</p>
</el-form-item>
<el-form-item v-if="(draft.platform==='tiktok'&&draftMode==='link_list')||(draftMode==='import'&&social(draft.platform))" :label="draft.platform==='tiktok'?'视频链接清单（JSON）':'本地导入目录'" required><el-input v-model="draft.input" placeholder="相对于 config 目录的路径"/></el-form-item><div class="tag-form-grid"><el-form-item label="单次采集数量"><el-input-number v-model="draft.limit" :min="1" :max="20"/></el-form-item><el-form-item label="调度间隔（小时）"><el-input-number v-model="draft.interval_hours" :min="1" :max="8760"/></el-form-item></div><el-form-item v-if="modeOf(draft)!=='import'||!social(draft.platform)" label="运行时显示浏览器">
  <el-switch v-model="draft.show_browser" active-text="显示" inactive-text="后台静默"/>
  <p class="muted">社交平台建议保持显示：走你自己 Chrome 的真浏览器（CDP），比无头模式更不容易被风控识别；关掉则后台静默运行，看不到验证码。</p>
</el-form-item>
<el-form-item v-if="social(draft.platform)" label="采集节奏">
  <div class="tag-form-grid">
    <el-form-item label="翻页间隔（秒）"><el-input-number v-model="draft.sleep_seconds" :min="1" :max="60"/></el-form-item>
    <el-form-item label="同平台冷却（分钟）"><el-input-number v-model="draft.cooldown_minutes" :min="0" :max="240"/></el-form-item>
  </div>
  <p class="muted">手动执行也受冷却约束：同一平台两次采集至少间隔上面的分钟数，冷却期内点“立即执行”会直接拦下并提示剩余时间，避免连续重试把账号送进风控。排查问题时可临时设为 0。</p>
</el-form-item>
<el-form-item label="启用状态"><el-switch v-model="draft.enabled" active-text="启用" inactive-text="停用"/></el-form-item><el-form-item label="周期调度"><el-switch v-model="draft.scheduled" :disabled="!draft.enabled" active-text="周期执行" inactive-text="手动执行"/></el-form-item><el-form-item label="采集后自动加工"><el-checkbox-group v-model="draft.postprocess"><el-checkbox v-for="s in [{v:'frames',n:'视频抽帧'},{v:'cluster',n:'图片去重聚类'},{v:'primary_tags',n:'AI标签'},{v:'recommendation',n:'推荐规则'},{v:'index',n:'向量生成'}]" :key="s.v" :value="s.v">{{s.n}}</el-checkbox></el-checkbox-group></el-form-item><p class="muted">默认勾选"视频抽帧 + 图片去重聚类 + AI标签"：视频会先抽成图片再打标，采集后自动补齐库里所有未打标签的素材（单次上限 400 张）。跑得久一点也不用你手动补。</p><p class="muted">周期执行需要启动本地调度服务；停用后不再启动新任务。</p></el-form><template #footer><el-button @click="open=false">取消</el-button><el-button type="primary" :loading="busy" :disabled="!formValid()" @click="save">保存</el-button></template></el-dialog>
</div>
</template>
