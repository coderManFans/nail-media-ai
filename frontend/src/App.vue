<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {useWorkspace} from './composables/useWorkspace'
import {useEditing} from './composables/useEditing'
import {useAiStatus} from './composables/useAiStatus'
import Dashboard from './views/Dashboard.vue'
import Assets from './views/Assets.vue'
import Search from './views/Search.vue'
import Tags from './views/Tags.vue'
import Recognition from './views/Recognition.vue'
import Tasks from './views/Tasks.vue'
import CollectionSettings from './views/CollectionSettings.vue'
import AssetDialog from './components/AssetDialog.vue'
import Editing from './views/Editing.vue'
import CloudInventory from './views/CloudInventory.vue'
import './styles/workspace.css'
const {page,pages,busy,error,navigate,search,load}=useWorkspace()
const {enabled:editingEnabled,loadCapabilities}=useEditing()
const {status:aiStatus,loadAiStatus}=useAiStatus()
// 离线演示模式：可浏览演示数据，AI 打标/语义检索不可用需明确标识
const aiOnline=computed(()=>aiStatus.value?.mode==='online')
// 加工工作台菜单只在后端声明功能开启时出现（默认关闭，不显示空入口）
const menu=computed(()=>editingEnabled.value?[...pages,'素材加工']:pages)
const editingRefresh=ref(0)
const cloudInventoryRefresh=ref(0)
function reload(){
  if(page.value==='素材加工'){editingRefresh.value+=1;return}
  if(page.value==='云端对账'){cloudInventoryRefresh.value+=1;return}
  if(page.value==='智能检索')search();else load()
}
onMounted(()=>{load();void loadCapabilities();void loadAiStatus()})
</script>
<template>
<div class="shell"><aside><div class="brand">NAIL<span>MEDIA AI</span><small>美甲素材工作台</small></div><button v-for="p in menu" :key="p" :class="{active:page===p}" @click="navigate(p)">{{p}}</button><footer>本地工作空间</footer></aside><main><header><div><small>素材生产与检索 / {{page}}</small><h1>{{page}}</h1></div><el-tag v-if="aiStatus" :type="aiOnline?'success':'warning'" effect="plain" class="ai-mode">{{aiOnline?'AI 在线':'AI 离线演示'}}</el-tag><el-button :loading="busy" @click="reload">刷新</el-button></header><el-alert v-if="aiStatus&&!aiOnline" :title="aiStatus.notice" type="warning" show-icon :closable="false"/><el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/><section v-loading="busy"><Dashboard v-if="page==='数据总览'"/><Assets v-else-if="page==='素材管理'"/><Search v-else-if="page==='智能检索'"/><Tags v-else-if="page==='标签管理'"/><Recognition v-else-if="page==='识别复核'"/><Tasks v-else-if="page==='任务管理'"/><CollectionSettings v-else-if="page==='采集配置'"/><Editing v-else-if="page==='素材加工'" :refresh-key="editingRefresh"/><CloudInventory v-else-if="page === '云端对账'" :refresh-key="cloudInventoryRefresh"/></section></main><AssetDialog/></div>
</template>