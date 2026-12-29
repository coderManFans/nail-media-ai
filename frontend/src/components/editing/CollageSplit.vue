<script setup lang="ts">
/** 拼图切图（EDIT1-BR-016）：预览切图 → 人工核对勾选 → 确认入库为新素材。
 *
 * 规则：
 * - 预览只生成临时切图，不改原图、不新增素材；
 * - 必须勾选“已核对”才能提交入库；
 * - 失败只展示中文原因（UI-003），不展示原始响应体/JSON。
 */
import {computed, ref, watch} from 'vue'
import {
  commitCollageSplit,
  EditingApiError,
  previewCollageSplit,
  type CollageSplitCommitResult,
  type CollageSplitPreview,
} from '../../api/editing'

const props = defineProps<{
  modelValue: boolean
  sourceSha: string
}>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'committed', assets: CollageSplitCommitResult['assets']): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const mode = ref<'auto' | 'grid'>('auto')
const rows = ref(2)
const cols = ref(2)
const trim = ref(true)
const busy = ref(false)
const error = ref('')
const preview = ref<CollageSplitPreview | null>(null)
const selected = ref<number[]>([])
const confirmReviewed = ref(false)
const committing = ref(false)
const result = ref<CollageSplitCommitResult | null>(null)

function reset(): void {
  mode.value = 'auto'
  rows.value = 2
  cols.value = 2
  trim.value = true
  busy.value = false
  error.value = ''
  preview.value = null
  selected.value = []
  confirmReviewed.value = false
  committing.value = false
  result.value = null
}

watch(() => props.modelValue, (open) => {
  if (open) reset()
})
watch(() => props.sourceSha, () => {
  if (props.modelValue) reset()
})

function message(errorObject: unknown, fallback: string): string {
  return errorObject instanceof EditingApiError ? errorObject.hint : fallback
}

async function generate(): Promise<void> {
  if (!props.sourceSha || busy.value) return
  busy.value = true
  error.value = ''
  result.value = null
  confirmReviewed.value = false
  try {
    const data = await previewCollageSplit({
      source_sha: props.sourceSha,
      mode: mode.value,
      rows: mode.value === 'grid' ? rows.value : undefined,
      cols: mode.value === 'grid' ? cols.value : undefined,
      trim: trim.value,
    })
    preview.value = data
    selected.value = data.tiles.map((tile) => tile.index)
  } catch (exception) {
    preview.value = null
    selected.value = []
    error.value = message(exception, '生成切图预览失败，请稍后重试')
  } finally {
    busy.value = false
  }
}

const canCommit = computed(() =>
  !!preview.value && selected.value.length > 0 && confirmReviewed.value
  && !committing.value && !result.value)

async function commit(): Promise<void> {
  if (!preview.value || !canCommit.value) return
  committing.value = true
  error.value = ''
  try {
    const data = await commitCollageSplit(preview.value.plan_id, {
      source_sha: props.sourceSha,
      tile_indexes: [...selected.value].sort((a, b) => a - b),
      confirm_reviewed: true,
    })
    result.value = data
    emit('committed', data.assets)
  } catch (exception) {
    error.value = message(exception, '切图入库失败，请稍后重试')
  } finally {
    committing.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" title="拼图切图（多图拼接素材）" width="min(900px,94vw)"
             class="workspace-dialog collage-split-dialog" append-to-body destroy-on-close>
    <el-alert type="info" :closable="false" show-icon class="split-rule">
      把多图拼接成一张的素材切成独立图片：先预览，人工核对并勾选需要的切图，确认入库后会生成新的美甲素材；
      原图不会被修改，也不会自动上传云端。
    </el-alert>

    <el-form label-position="top" class="split-form">
      <el-form-item label="切图方式">
        <el-radio-group v-model="mode">
          <el-radio value="auto">自动识别分隔（适合有白边/间隔的拼图）</el-radio>
          <el-radio value="grid">手动指定行列</el-radio>
        </el-radio-group>
      </el-form-item>
      <div v-if="mode === 'grid'" class="split-params">
        <label>行数（1-6）
          <el-input-number v-model="rows" :min="1" :max="6" :step="1" />
        </label>
        <label>列数（1-6）
          <el-input-number v-model="cols" :min="1" :max="6" :step="1" />
        </label>
      </div>
      <el-form-item>
        <el-checkbox v-model="trim">自动裁掉每张切图边缘的白边/间隔</el-checkbox>
      </el-form-item>
    </el-form>

    <div class="split-actions-top">
      <el-button type="primary" :loading="busy" :disabled="busy || !sourceSha" @click="generate">
        生成切图预览
      </el-button>
      <span class="muted">预览不会修改原图，也不会新增素材</span>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="split-error"/>
    <el-alert v-if="!sourceSha" type="warning" show-icon :closable="false"
              title="请先在左侧选择一张素材"/>

    <template v-if="preview">
      <el-alert type="success" :closable="false" show-icon class="split-result-info"
                :title="`识别结果：${preview.rows} 行 × ${preview.cols} 列，共 ${preview.tile_count} 张切图。请逐张核对，取消勾选不需要的图片。`"/>
      <el-alert v-for="(warning, index) in preview.warnings" :key="index" :title="warning"
                type="warning" show-icon :closable="false"/>

      <el-checkbox-group v-model="selected" class="split-grid">
        <label v-for="tile in preview.tiles" :key="tile.index" class="split-tile"
               :class="{selected: selected.includes(tile.index)}">
          <el-checkbox :value="tile.index" :label="`第 ${tile.index + 1} 张`" />
          <el-image :src="tile.image_url" fit="contain" class="split-tile-image"
                    :preview-src-list="[tile.image_url]" preview-teleported
                    :alt="`第 ${tile.index + 1} 张切图`"/>
          <span class="muted split-tile-meta">
            第 {{ tile.index + 1 }} 张 · {{ tile.width }}×{{ tile.height }}
          </span>
        </label>
      </el-checkbox-group>

      <el-checkbox v-if="!result" v-model="confirmReviewed" class="split-confirm">
        我已核对所选的 {{ selected.length }} 张切图，确认作为新的美甲素材入库（原图保持不变）
      </el-checkbox>
    </template>

    <template v-if="result">
      <el-alert :type="result.created_count ? 'success' : 'info'" :closable="false" show-icon
                class="split-commit-summary"
                :title="`核对完成：已入库 ${result.created_count} 张新素材，跳过 ${result.existing_count} 张已存在素材。新素材已进入素材库（待打标），后续按既有识别/复核流程处理。`"/>
      <div class="split-committed-list">
        <div v-for="asset in result.assets" :key="asset.image_sha" class="split-committed-item">
          <img :src="asset.image_url" :alt="`第 ${asset.tile_index + 1} 张入库切图`" loading="lazy"/>
          <div>
            <strong>第 {{ asset.tile_index + 1 }} 张 · {{ asset.width }}×{{ asset.height }}</strong>
            <div class="muted">{{ asset.created ? '已入库为新素材' : '素材库中已存在，已复用' }}</div>
          </div>
        </div>
      </div>
    </template>

    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
      <el-button v-if="preview && !result" type="primary" :loading="committing" :disabled="!canCommit"
                 @click="commit">
        确认核对并入库{{ selected.length ? `（${selected.length} 张）` : '' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.split-rule{margin-bottom:12px}
.split-form{margin-bottom:4px}
.split-params{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:8px}
.split-params label{display:flex;align-items:center;gap:8px;font-size:13px;color:#4b4453}
.split-actions-top{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:4px 0 12px}
.split-error,.split-result-info,.split-commit-summary{margin-bottom:10px}
.split-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px;margin:8px 0 12px}
.split-tile{display:flex;flex-direction:column;gap:6px;border:1px solid #e5e7eb;border-radius:10px;padding:8px;background:#fff;min-width:0}
.split-tile.selected{border-color:#805779;box-shadow:0 0 0 1px #80577922}
.split-tile-image{width:100%;height:150px;border-radius:6px;background:#f6f4f8;display:block}
.split-tile-meta{font-size:12px}
.split-confirm{margin-top:4px}
.split-committed-list{display:flex;flex-direction:column;gap:8px;max-height:260px;overflow-y:auto}
.split-committed-item{display:flex;gap:10px;align-items:center;border:1px solid #eef0f2;border-radius:8px;padding:6px}
.split-committed-item img{width:56px;height:56px;object-fit:contain;border-radius:6px;background:#f6f4f8}
</style>
