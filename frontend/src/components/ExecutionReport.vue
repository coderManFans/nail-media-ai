<script setup lang="ts">
import {computed} from 'vue'
import {zh,statusType,runStatus} from '../labels'
const props=defineProps<{job:Record<string,any>}>()
const report=computed(()=>{for(const line of String(props.job.log||'').split('\n').reverse()){try{const x=JSON.parse(line);if(x&&typeof x==='object'&&!Array.isArray(x)&&('status' in x||'posts' in x||'images' in x))return x}catch{}}return null})
const metrics=[['posts','处理笔记'],['images','新增图片'],['videos','新增视频'],['duplicates','重复素材']]
</script>
<template>
<el-descriptions :column="2" border>
<el-descriptions-item label="任务">{{job.task_id||zh(job.kind||'idle')}}</el-descriptions-item>
<el-descriptions-item label="状态"><el-tag :type="statusType(job.state)">{{runStatus(job.state||'idle')}}</el-tag></el-descriptions-item>
<el-descriptions-item v-for="[key,label] in metrics" :key="key" :label="label">{{report?.[key]??'未知'}}</el-descriptions-item>
<el-descriptions-item label="异常数量">{{Array.isArray(report?.errors)?report.errors.length:'未知'}}</el-descriptions-item>
<el-descriptions-item label="耗时">{{typeof report?.timestamp==='number'&&typeof report?.started==='number'?(report.timestamp-report.started).toFixed(2)+' 秒':'未知'}}</el-descriptions-item>
</el-descriptions>
<el-alert v-if="report?.status==='success'&&report.images===0&&report.videos===0" title="执行成功，本次无新增素材" type="info" :closable="false"/>
<div v-for="d in report?.diagnostics||[]" :key="d.code">{{d.message}}：{{d.action}}</div>
<el-table v-if="report?.processing?.length" :data="report.processing"><el-table-column label="阶段"><template #default="s">{{zh(s.row.stage)}}</template></el-table-column><el-table-column label="状态"><template #default="s">{{runStatus(s.row.status)}}</template></el-table-column><el-table-column prop="seconds" label="耗时（秒）"/></el-table>
<el-collapse><el-collapse-item title="原始技术日志" name="diagnostic"><!-- sdd-ui-exception: technical-log --><pre>{{job.log||'暂无日志'}}</pre></el-collapse-item></el-collapse>
</template>
