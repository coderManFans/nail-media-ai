<script setup lang="ts">
/** 发布预演与提交（EDIT1-BR-007/008）。
 *
 * - 预演（dry-run）返回旧/新图片、作品编号与清单摘要；
 * - 真实发布必须勾选明确授权，并带预演返回的清单摘要；
 * - 预演后清单发生变化（409 CONFLICT）自动重新预演并提示用户再次确认；
 * - 不展示本地路径、对象 key 等内部信息。
 */
import {computed, ref, watch} from 'vue'
import {
  EditingApiError,
  commitPublish,
  editingImageUrl,
  previewPublish,
  previewRollback,
  rollbackPublication,
  type EditingDerivative,
  type PublishPreview,
} from '../../api/editing'

const props = defineProps<{
  modelValue: boolean
  derivative: EditingDerivative | null
}>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'published', payload: PublishPreview): void
}>()

const workId = ref('')
const slot = ref(0)
const preview = ref<PublishPreview | null>(null)
const authorized = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const rollbackReady = ref<{expected_manifest_sha: string} | null>(null)

watch(() => props.derivative?.id, () => {
  preview.value = null
  rollbackReady.value = null
  authorized.value = false
  error.value = ''
  notice.value = ''
  if (props.derivative?.published_work_id) workId.value = props.derivative.published_work_id
})

const canPreview = computed(() => !!props.derivative && !!workId.value.trim())
const canCommit = computed(() =>
  !!preview.value && preview.value.dry_run === true && authorized.value && !busy.value)
const canRollback = computed(() => {
  if (!props.derivative || !props.derivative.publication_id) return false
  return ['PUBLISHED', 'RECONCILIATION_REQUIRED'].includes(String(props.derivative.publication_status))
})

function fail(e: unknown, fallback: string): void {
  error.value = e instanceof EditingApiError ? e.hint : fallback
}

async function requestPreview(derivativeId: string, id: string, position: number): Promise<boolean> {
  try {
    preview.value = await previewPublish(derivativeId, id, position)
    return true
  } catch (e) {
    preview.value = null
    fail(e, '发布预演失败，请稍后重试')
    return false
  }
}

async function runPreview(): Promise<boolean> {
  if (!props.derivative || busy.value) return false
  const id = workId.value.trim()
  if (!id) {
    error.value = '请填写作品编号（work ID）'
    return false
  }
  if (!Number.isInteger(slot.value) || slot.value < 0) {
    error.value = '图片位置必须是从 0 开始的整数'
    return false
  }
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    return await requestPreview(props.derivative.id, id, slot.value)
  } finally {
    busy.value = false
  }
}

async function commit(): Promise<void> {
  if (!props.derivative || !preview.value || busy.value) return
  if (!authorized.value) {
    error.value = '请先勾选「我已确认授权发布到线上作品清单」'
    return
  }
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await commitPublish(props.derivative.id, preview.value.work_id,
      preview.value.slot, preview.value.expected_manifest_sha)
    preview.value = result
    notice.value = '发布成功，小程序下次打开即可看到新成品'
    emit('published', result)
  } catch (e) {
    if (e instanceof EditingApiError && e.status === 409) {
      // 409：清单或状态已变化 → 刷新预演，要求用户重新确认（不清空输入）
      const targetId = preview.value.work_id
      const targetSlot = preview.value.slot
      authorized.value = false
      fail(e, '清单已变化，请重新预演')
      if (props.derivative) {
        await requestPreview(props.derivative.id, targetId, targetSlot)
      }
      notice.value = '发布清单在预演后发生了变化，已自动重新预演，请核对后再次确认提交'
    } else {
      fail(e, '发布失败，请稍后重试')
    }
  } finally {
    busy.value = false
  }
}

async function prepareRollback(): Promise<void> {
  const pubId = props.derivative?.publication_id
  if (!pubId || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await previewRollback(pubId)
    rollbackReady.value = {expected_manifest_sha: result.expected_manifest_sha}
    notice.value = '已生成回滚预演：将把该位置恢复为之前的图片，成品对象不会被删除'
  } catch (e) {
    fail(e, '回滚预演失败，请稍后重试')
  } finally {
    busy.value = false
  }
}

async function confirmRollback(): Promise<void> {
  const pubId = props.derivative?.publication_id
  if (!pubId || !rollbackReady.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await rollbackPublication(pubId, rollbackReady.value.expected_manifest_sha)
    rollbackReady.value = null
    notice.value = '已回滚：小程序下次打开看到的是之前发布的图片'
  } catch (e) {
    fail(e, '回滚失败，请稍后重试')
  } finally {
    busy.value = false
  }
}

function close(): void {
  emit('update:modelValue', false)
}
</script>

<template>
  <el-dialog :model-value="modelValue" title="发布成品到线上作品" width="min(680px,92vw)"
             class="workspace-dialog publish-dialog" append-to-body
             @update:model-value="(value: boolean) => emit('update:modelValue', value)">
    <template v-if="derivative">
      <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/>
      <el-alert v-if="notice" :title="notice" type="info" show-icon :closable="false"/>

      <div class="publish-form">
        <label>作品编号（work ID）
          <el-input v-model="workId" placeholder="例如 cloud_xxxxxxxxxxxx" clearable :disabled="busy"/>
        </label>
        <label>图片位置（第几张，从 0 开始）
          <el-input-number v-model="slot" :min="0" :max="63" :step="1" :disabled="busy"/>
        </label>
        <el-button type="primary" plain :loading="busy" :disabled="!canPreview" @click="runPreview">
          预演（不写入线上）
        </el-button>
      </div>

      <template v-if="preview">
        <h4 class="section-title">预演结果</h4>
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="作品编号">{{ preview.work_id }}</el-descriptions-item>
          <el-descriptions-item label="图片位置">第 {{ preview.slot + 1 }} 张</el-descriptions-item>
          <el-descriptions-item label="当前线上图片" :span="2">
            <img class="publish-thumb" :src="preview.old_url" alt="当前线上图片"/>
          </el-descriptions-item>
          <el-descriptions-item label="发布后图片" :span="2">
            <img class="publish-thumb" :src="editingImageUrl(preview.derivative_id)" alt="准备发布的成品图片"/>
          </el-descriptions-item>
          <el-descriptions-item label="清单摘要（用于防并发覆盖）" :span="2">
            <code class="digest">{{ preview.expected_manifest_sha.slice(0, 16) }}…</code>
          </el-descriptions-item>
        </el-descriptions>

        <el-checkbox v-model="authorized" :disabled="busy">
          我已确认授权把该成品发布到线上作品清单
        </el-checkbox>
        <div class="publish-actions">
          <el-button @click="close">取消</el-button>
          <el-button type="primary" :loading="busy" :disabled="!canCommit" @click="commit">
            确认发布
          </el-button>
        </div>
      </template>

      <div v-if="canRollback" class="rollback-block">
        <h4 class="section-title">回滚</h4>
        <p class="muted">回滚会把该位置恢复为之前的图片；成品对象不会被删除，可再次发布。</p>
        <el-button plain :loading="busy" :disabled="busy" @click="prepareRollback">回滚预演</el-button>
        <el-button v-if="rollbackReady" type="warning" plain :loading="busy" :disabled="busy"
                   @click="confirmRollback">确认回滚</el-button>
      </div>
    </template>
    <div v-else class="muted">请先选择一个加工成品</div>
  </el-dialog>
</template>

<style scoped>
.publish-form{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:12px;align-items:end;margin:12px 0}
.publish-form label{display:flex;flex-direction:column;gap:6px;font-size:12px;color:#625a6b}
.section-title{margin:16px 0 8px;font-size:14px;color:#514057}
.publish-thumb{max-height:120px;border-radius:8px;display:block}
.digest{font-size:12px;color:#6b5784}
.publish-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:14px}
.rollback-block{margin-top:18px;border-top:1px solid #ececf0;padding-top:12px;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.rollback-block p{flex-basis:100%;margin:0}
@media(max-width:700px){.publish-form{grid-template-columns:1fr}}
</style>
