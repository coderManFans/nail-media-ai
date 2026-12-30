import {ref} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
type Item={image_sha:string;collected_at?:number|null;status?:string;score?:number;tags?:Record<string,any>;source_url?:string|null;deleted?:boolean;deleted_at?:number|null;local_purged?:boolean;purged_at?:number|null}
type ApprovedDerivative={id:string;source_sha:string;version:number;derivative_type:string;width:number;height:number;file_size?:number;review_status:string;reviewed_at?:string|null;recipe_name?:string|null;publication_status?:string|null}
// 云端上传能力已并入「素材管理」；新增独立顶层菜单「云端对账」（不嵌入其它页面）
const pages=['数据总览','素材管理','智能检索','标签管理','识别复核','任务管理','采集配置','云端对账']

// --- 云端操作（素材列表单条/批量上传 + 详情单条上传/删除，云端与小程序端同步）---
const cloudBusy=ref(false),cloudError=ref('')
const cloudNote=ref('')
async function cloudUpload(shas:string[]){
  if(!shas.length){cloudError.value='请先选择素材';return}
  cloudBusy.value=true;cloudError.value='';cloudNote.value=''
  try{
    const r=await request('/cloud/upload',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dry_run:false,confirm_authorized:true,limit:Math.max(shas.length,1),shas})})
    cloudNote.value='上传完成：'+r.uploaded+' 张成功，'+r.skipped+' 张跳过，'+r.failed.length+' 张失败'
  }catch(e){cloudError.value='上传失败：'+String(e).slice(0,160)}
  finally{cloudBusy.value=false}
}
async function cloudDeleteAssets(shas:string[]){
  if(!shas.length){cloudError.value='请先选择素材';return}
  try{
    await ElMessageBox.confirm(
      '将删除 '+shas.length+' 个素材：云端图片与小程序端同步下架（写入删除标记，小程序下次打开即不可见），此操作不可撤销。确认继续？',
      '删除云端与小程序端',{type:'warning',confirmButtonText:'确认删除',cancelButtonText:'取消'})
  }catch{return}
  cloudBusy.value=true;cloudError.value='';cloudNote.value=''
  try{
    const r=await request('/cloud/delete-assets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({shas,dry_run:false,confirm_authorized:true,delete_objects:true})})
    cloudNote.value='已删除：云端 '+r.deleted_cloud+' 张，小程序端下架 '+r.removed_works+' 个，标记 '+r.marked+' 条'+(r.marked_local?'，本地已标记 '+r.marked_local+' 张':'')
    selected.value=null
    await load()
  }catch(e){cloudError.value='删除失败：'+String(e).slice(0,160)}
  finally{cloudBusy.value=false}
}
async function purgeLocalAssets(shas:string[]){
  if(!shas.length){cloudError.value='请先选择素材';return}
  try{
    await ElMessageBox.confirm(
      '将永久删除 '+shas.length+' 个素材的本地图片、缩略图、标签及全部关联记录，不可恢复（云端与小程序端此前已下架）。确认继续？',
      '彻底删除素材',{type:'warning',confirmButtonText:'确认彻底删除',cancelButtonText:'取消'})
  }catch{return}
  cloudBusy.value=true;cloudError.value='';cloudNote.value=''
  try{
    const r=await request('/assets/purge-local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({shas,confirm_authorized:true})})
    cloudNote.value='已彻底删除 '+r.purged_shas.length+' 个素材，清理 '+r.removed_records+' 条关联记录，释放 '+(r.freed_bytes/1024/1024).toFixed(2)+' MB'+(r.failed.length?'，失败 '+r.failed.length+' 个':'')
    await load()
  }catch(e){cloudError.value='彻底删除失败：'+String(e).slice(0,160)}
  finally{cloudBusy.value=false}
}
// --- 用户互动热度（匿名汇总，从本地库读取；工作台定时同步云端）---
// 素材 image_sha 是 64 位 sha，小程序作品 id 为 cloud_<sha前12位>。
const interactions=ref<Record<string,any>>({})
const interactionLoaded=ref(false)
function workIdOfSha(sha:string){return 'cloud_'+String(sha||'').slice(0,12)}
function interactionFor(sha:string){return interactions.value[workIdOfSha(sha)]||null}
async function loadInteractions(){
  try{
    const data=await request('/interactions')
    const works=data?.works||{}
    interactions.value=works
    interactionLoaded.value=true
  }catch(e){/* 互动数据不可用时静默，不影响素材详情 */}
}

const page=ref('数据总览'),busy=ref(false),error=ref('')
const stats=ref<Record<string,number>>({}),items=ref<Item[]>([]),reviews=ref<any[]>([]),runs=ref<any[]>([]),steps=ref<any[]>([])
type DictTag={category:string;code:string;label:string;enabled:boolean|number;builtin:boolean|number}
const dictionary=ref<DictTag[]>([])
const dictGroups=[{name:'颜色',category:'colors'},{name:'款式',category:'styles'},{name:'甲型',category:'nail_shape'}]
const dictDraft=ref({category:'colors',code:'',label:'',enabled:true,operation:'create'})
const dictOpen=ref(false),dictCategory=ref('colors')
function editTag(category:string,t?:DictTag){dictDraft.value={category,code:t?.code||'',label:t?.label||'',enabled:t?!!t.enabled:true,operation:t?'update':'create'};dictOpen.value=true}
async function saveTag(){await action(async()=>{const d=dictDraft.value;dictionary.value=await request('/tag-dictionary',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...d,code:d.operation==='create'?d.label.trim():d.code})});dictOpen.value=false;ElMessage.success('保存成功')})}
async function deleteTag(t:DictTag){try{await ElMessageBox.confirm(t.builtin?'内置标签将停用，保留历史识别值。':'确认删除自定义标签？','确认操作')}catch{return}await action(async()=>{dictionary.value=await request('/tag-dictionary',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({category:t.category,code:t.code,operation:'delete'})});ElMessage.success('操作成功')})}
const collection=ref<any[]>([]),authorized=ref(false),schema=ref<Record<string, any>>({}),formTags=ref<Record<string,any>>({}),advanced=ref(false)
async function saveCollection(){await action(async()=>{collection.value=await request('/collection',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(collection.value.map(t=>({...t,keyword:t.keyword||''})))})})}
const job=ref<any>({}),kind=ref('index'),jobLimit=ref(10),draft=ref('')
async function refreshJob(){await action(async()=>{job.value=await request('/jobs')})}
async function startJob(){await action(async()=>{job.value=await request('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:kind.value,limit:jobLimit.value,authorized:authorized.value})})})}
// 待打标签的素材数：采集后自动打标只处理少量图片，剩下的需要显式补打
const pendingTags=ref(0),tagBusy=ref(false)
async function loadPendingTags(){
  try{const result=await request('/assets?state=pending&limit=1');pendingTags.value=result.total||0}
  catch{pendingTags.value=0}
}
async function backfillTags(){
  tagBusy.value=true
  try{
    const limit=Math.min(100,pendingTags.value)
    await request('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'tags',limit})})
    ElMessage.success('已开始为 '+limit+' 张素材补打标签，跑完刷新即可')
    await loadPendingTags()
  }catch(e){ElMessage.error('补打标签未能启动：'+String(e).slice(0,120))}
  finally{tagBusy.value=false}
}
const provenance=ref<any[]>([]),provenanceTotal=ref(0)
async function openItem(item:Item){provenance.value=[];provenanceTotal.value=0;selected.value=item;const tags={...item.tags};for(const key of ['need_review','review_reasons','recommendation_eligible'])delete tags[key];draft.value=JSON.stringify(tags,null,2);formTags.value=tags;advanced.value=false;void loadInteractions();await action(async()=>{schema.value=(await request('/tag-schema')).properties;const result=await request('/assets/'+item.image_sha+'/provenance');provenance.value=result.items;provenanceTotal.value=result.total})}
async function saveReview(){if(!selected.value)return;await action(async()=>{const tags=await request('/assets/'+selected.value!.image_sha+'/review',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(advanced.value?JSON.parse(draft.value):formTags.value)});selected.value!.tags=tags;selected.value!.status='manual';selected.value=null})}
const assetFilters=ref({platform:'',keyword:'',task_id:'',run_id:'',start:'',end:''})
const total=ref(0),current=ref(1),state=ref(''),q=ref(''),imageText=ref(''),color=ref(''),style=ref(''),shape=ref(''),include=ref(false),selected=ref<Item|null>(null)
// 素材列表「素材范围」：原始素材 / 加工成品（只读列出已批准成品；功能关闭时不显示入口）
const VIEW_STORAGE_KEY='nail-media:media-view'
function initialViewMode():'list'|'cards'{try{return localStorage.getItem(VIEW_STORAGE_KEY)==='cards'?'cards':'list'}catch{return 'list'}}
const viewMode=ref<'list'|'cards'>(initialViewMode())
function toggleViewMode(){viewMode.value=viewMode.value==='list'?'cards':'list';try{localStorage.setItem(VIEW_STORAGE_KEY,viewMode.value)}catch{/* 忽略存储不可用，仅影响记忆 */}}
const mediaScope=ref<'assets'|'derivatives'>('assets')
const approvedItems=ref<ApprovedDerivative[]>([]),approvedTotal=ref(0),approvedBusy=ref(false),approvedError=ref('')
const names:Record<string,string>={crawler_assets:'图片素材',video_assets:'视频素材',image_clusters:'图片聚类',image_tags:'标签记录',image_vectors:'视觉向量',tag_review_queue:'复核任务'}
const colors=['裸粉色','奶白色','酒红色','奶茶色','雾霾蓝','抹茶绿','焦糖棕','黑色','白色','红色','粉色','蓝色','绿色','紫色','金色','银色','透明']
const styles=['法式','猫眼','渐变','晕染','镜面','纯色','珍珠','碎钻','蝴蝶结','立体花朵']
const shapes=['短圆甲','圆甲','杏仁甲','方甲','方圆甲','尖甲','棺材甲']
const imageUrl=(sha:string)=>'/api/images/'+encodeURIComponent(sha)
async function request(path:string,options?:RequestInit){
 const r=await fetch('/api'+path,options)
 if(!r.ok){
  // 优先展示后端结构化中文原因（如 403 演示模式/写保护、503 语义检索不可用），否则回退状态码
  const raw=(await r.text()).slice(0,300)
  let detail=raw
  try{const data=JSON.parse(raw);if(typeof data?.detail==='string')detail=data.detail}
  catch{/* 非 JSON 响应按原文展示 */}
  throw new Error('请求失败 HTTP '+r.status+' '+detail)
 }
 return r.json()
}
async function action(fn:()=>Promise<void>){
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=String(e)}finally{busy.value=false}
}
async function load(){
 await action(async()=>{
   void loadPendingTags()
 if(page.value==='标签管理') dictionary.value=await request('/tag-dictionary')
 else if(page.value==='采集配置') collection.value=await request('/collection')
 else if(page.value==='数据总览') stats.value=await request('/statistics')
 else if(page.value==='素材管理'){
   if(mediaScope.value==='derivatives'){
     approvedBusy.value=true;approvedError.value=''
     try{const r=await request('/editing/derivatives?'+new URLSearchParams({review_status:'APPROVED',limit:'24',offset:String((current.value-1)*24)}));approvedItems.value=r.items||[];approvedTotal.value=r.total||0}
     catch{approvedItems.value=[];approvedTotal.value=0;approvedError.value='加工成品加载失败，请确认素材加工功能已开启后重试'}
     finally{approvedBusy.value=false}
     items.value=[]
   }else{const r=await request('/assets?'+new URLSearchParams({limit:'24',offset:String((current.value-1)*24),state:state.value,...Object.fromEntries(Object.entries(assetFilters.value).filter(([,v])=>v).map(([k,v])=>[k,k==='start'||k==='end'?String(new Date(v+'T00:00:00').getTime()/1000+(k==='end'?86400:0)):v]))}));items.value=r.items;total.value=r.total}
 }
 else if(page.value==='AI审核中心') reviews.value=await request('/reviews')
 else if(page.value==='任务管理'){const r=await request('/pipeline');runs.value=r.runs;steps.value=r.steps;job.value=await request('/jobs')}
 })
}
function navigate(p:string){page.value=p;items.value=[];current.value=1;if(p!=='素材管理'){mediaScope.value='assets';approvedItems.value=[];approvedTotal.value=0;approvedError.value=''}void load()}
async function search(){
 await action(async()=>{items.value=await request('/search?'+new URLSearchParams({q:q.value,text:imageText.value,color:color.value,style:style.value,shape:shape.value,include_unreviewed:String(include.value),limit:'60'}))})
}
async function upload(e:Event){
 const input=e.target as HTMLInputElement
 const file=input.files?.[0];if(!file)return
 await action(async()=>{const data=new FormData();data.append('file',file);items.value=await request('/search/image?limit=30',{method:'POST',body:data})})
 input.value=''
}
export function useWorkspace(){return {provenance,provenanceTotal,assetFilters,page,busy,error,stats,items,reviews,runs,steps,dictionary,dictGroups,dictDraft,dictOpen,dictCategory,editTag,saveTag,deleteTag,collection,authorized,schema,formTags,advanced,saveCollection,job,kind,jobLimit,draft,refreshJob,startJob,openItem,saveReview,total,current,state,q,imageText,color,style,shape,include,selected,names,colors,styles,shapes,imageUrl,load,navigate,search,upload,pages,pendingTags,tagBusy,loadPendingTags,backfillTags,cloudBusy,cloudError,cloudNote,cloudUpload,cloudDeleteAssets,purgeLocalAssets,interactions,interactionLoaded,interactionFor,loadInteractions,mediaScope,approvedItems,approvedTotal,approvedBusy,approvedError,viewMode,toggleViewMode}}
