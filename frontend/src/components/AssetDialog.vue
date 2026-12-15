<script setup lang="ts">
import {computed} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {ElMessage} from 'element-plus'
import {zh} from '../labels'
const {provenance,provenanceTotal,busy,items,schema,formTags,advanced,saveReview,style,selected,styles,imageUrl}=useWorkspace()
advanced.value=false
const editableSchema=computed(()=>Object.fromEntries(Object.entries(schema.value).filter(([key])=>!['confidence','inference_confidence'].includes(key))))
async function retag(){
  if(!selected.value)return
  try{
    const r=await fetch('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'nail_part_review',scope:'selected',image_sha:selected.value.image_sha,limit:1,force:true})})
    if(!r.ok)throw new Error('请求失败 '+r.status)
    ElMessage.success('已启动专项重新识别，请到复核页面查看')
  }catch(e){ElMessage.error(String(e))}
}
</script>
<template><el-dialog append-to-body class="workspace-dialog asset-dialog" :model-value="!!selected" title="素材详情" width="min(720px,90vw)" @close="selected=null"><template v-if="selected"><img class="detail" :src="imageUrl(selected.image_sha)"/><h3>采集来源（最近24条，共{{provenanceTotal}}条）</h3><el-table :data="provenance" empty-text="历史来源未知"><el-table-column label="平台"><template #default="s">{{zh(s.row.platform)}}</template></el-table-column><el-table-column prop="keyword" label="关键词"/><el-table-column label="采集时间"><template #default="s">{{new Date(s.row.collected_at*1000).toLocaleString('zh-CN')}}</template></el-table-column><el-table-column label="来源域名"><template #default="s">{{s.row.source_domain||'未知'}}</template></el-table-column></el-table><p>人工标签修正（保留原始 AI 结果）</p><div class="tag-form-grid"><div v-for="(spec,key) in editableSchema" :key="key" class="tag-form-field" :class="{wide:['description','visual_evidence','inference_evidence','style_evidence'].includes(String(key))}"><label>{{zh(String(key))}}</label><el-select v-if="spec.enum||spec.items?.enum" v-model="formTags[key]" :multiple="!!spec.items" placeholder="请选择" style="width:100%"><el-option v-for="v in (spec.enum||spec.items.enum)" :key="v" :value="v" :label="zh(v)"/></el-select><el-switch v-else-if="spec.type==='boolean'" v-model="formTags[key]" active-text="是" inactive-text="否"/><el-input-number v-else-if="spec.type==='number'" v-model="formTags[key]" :min="0" :max="1" :step="0.05"/><el-input v-else-if="spec.type==='string'" v-model="formTags[key]"/><div v-else-if="key==='style_evidence'"><el-input v-for="s in (formTags.styles||[])" :key="s" :placeholder="s+' 视觉依据'" :model-value="formTags.style_evidence?.[s]||''" @update:model-value="(v:string)=>{formTags.style_evidence={...formTags.style_evidence,[s]:v}}"/></div></div></div></template><template #footer><el-button @click="retag">重新识别手足部位</el-button><el-button @click="selected=null">取消</el-button><el-button type="primary" :loading="busy" @click="saveReview">保存人工标签</el-button></template></el-dialog></template>
