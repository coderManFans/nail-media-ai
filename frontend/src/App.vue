<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {useWorkspace} from './composables/useWorkspace'
import {useEditing} from './composables/useEditing'
import Dashboard from './views/Dashboard.vue'
import Assets from './views/Assets.vue'
import Search from './views/Search.vue'
import Tags from './views/Tags.vue'
import Recognition from './views/Recognition.vue'
import Tasks from './views/Tasks.vue'
import CollectionSettings from './views/CollectionSettings.vue'
import AssetDialog from './components/AssetDialog.vue'
import Editing from './views/Editing.vue'
import './styles/workspace.css'
const {page,pages,busy,error,navigate,search,load}=useWorkspace()
const {enabled:editingEnabled,loadCapabilities}=useEditing()
// 加工工作台菜单只在后端声明功能开启时出现（默认关闭，不显示空入口）
const menu=computed(()=>editingEnabled.value?[...pages,'素材加工']:pages)
const editingRefresh=ref(0)
function reload(){
  if(page.value==='素材加工'){editingRefresh.value+=1;return}
  if(page.value==='智能检索')search();else load()
}
onMounted(()=>{load();void loadCapabilities()})
</script>
<template>
<div class="shell"><aside><div class="brand">NAIL<span>MEDIA AI</span><small>美甲素材工作台</small></div><button v-for="p in menu" :key="p" :class="{active:page===p}" @click="navigate(p)">{{p}}</button><footer>本地工作空间</footer></aside><main><header><div><small>素材生产与检索 / {{page}}</small><h1>{{page}}</h1></div><el-button :loading="busy" @click="reload">刷新</el-button></header><el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/><section v-loading="busy"><Dashboard v-if="page==='数据总览'"/><Assets v-else-if="page==='素材管理'"/><Search v-else-if="page==='智能检索'"/><Tags v-else-if="page==='标签管理'"/><Recognition v-else-if="page==='识别复核'"/><Tasks v-else-if="page==='任务管理'"/><CollectionSettings v-else-if="page==='采集配置'"/><Editing v-else-if="page==='素材加工'" :refresh-key="editingRefresh"/></section></main><AssetDialog/></div>
</template>