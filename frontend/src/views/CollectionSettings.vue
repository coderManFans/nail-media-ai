<script setup lang="ts">
const platforms=[{name:'百度图片',engine:'icrawler',mode:'关键词搜索'},{name:'小红书',engine:'MediaCrawler',mode:'本地素材导入'},{name:'抖音',engine:'MediaCrawler',mode:'本地素材导入'},{name:'TikTok',engine:'yt-dlp',mode:'视频链接清单'}]
</script>
<template><div class="panel"><h3>平台采集能力</h3><el-alert title="当前为只读能力说明。任务参数请在任务管理中设置；全局平台配置编辑尚未开放。" type="info" :closable="false"/><el-table :data="platforms"><el-table-column prop="name" label="平台"/><el-table-column prop="engine" label="采集引擎"/><el-table-column prop="mode" label="当前管理界面支持方式"/></el-table></div></template>
