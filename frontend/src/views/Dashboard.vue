<script setup lang="ts">
import {computed, onMounted} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {useAiStatus} from '../composables/useAiStatus'
const {stats,names}=useWorkspace()
const {status:aiStatus,error:aiError,loadAiStatus}=useAiStatus()
const providerNames:Record<string,string>={vision:'Apple Vision',rapidocr:'RapidOCR',opencv_yunet:'OpenCV YuNet',unavailable:'不可用'}
const capabilityLabel=(ok:boolean,provider?:string)=>ok?(provider&&providerNames[provider]?`可用（${providerNames[provider]}）`:'可用'):'不可用'
const capabilityRows=computed(()=>{
  const s=aiStatus.value
  if(!s)return []
  return [
    {label:'模型服务',value:s.ollama.reachable?'已连接':'未连接'},
    {label:'AI 打标模型',value:s.ollama.tagging_model+(s.ollama.tagging_ready?'（已就绪）':'（未就绪）')},
    {label:'AI 打标',value:capabilityLabel(s.capabilities.ai_tagging)},
    {label:'语义检索 / 以图搜图',value:capabilityLabel(s.capabilities.semantic_search)},
    {label:'图片文字识别',value:capabilityLabel(s.capabilities.ocr_text,s.providers?.ocr)},
    {label:'人脸检测',value:capabilityLabel(s.capabilities.face_detection,s.providers?.face)},
  ]
})
onMounted(()=>{void loadAiStatus()})
</script>
<template>
<div class="view-content"><p class="muted">本地素材库实时统计</p><div class="metrics"><div class="panel" v-for="(v,k) in stats" :key="k"><small>{{names[k]||k}}</small><strong>{{v}}</strong></div></div><div class="panel"><h3>数据生产流程</h3><div class="process">采集 → 抽帧 → 聚类 → 标签 → 复核 → 推荐 → 归档</div></div><div class="panel"><h3>AI 能力状态</h3><p class="muted">{{ aiStatus ? aiStatus.notice : (aiError || '正在检测 AI 能力…') }}</p><el-descriptions v-if="aiStatus" :column="3" border size="small"><el-descriptions-item v-for="row in capabilityRows" :key="row.label" :label="row.label">{{ row.value }}</el-descriptions-item><el-descriptions-item label="演示数据">{{ aiStatus.demo.assets }} 张素材 · {{ aiStatus.demo.tags }} 条标签</el-descriptions-item></el-descriptions></div></div>
</template>
