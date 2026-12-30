<script setup lang="ts">
/** 素材加工工作台（EDIT1-BR-008）：左侧素材、中间原图/成品对比、右侧步骤参数与运行。
 *
 * 页面：编辑、对比、任务、审核、发布预演；任务轮询 2 秒，离开页面停止，终态停止。
 */
import {computed, onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {useWorkspace} from '../composables/useWorkspace'
import {recipeScaleHint, useEditing} from '../composables/useEditing'
import {editingImageUrl, type EditingDerivative, type EditingRecipeBody} from '../api/editing'
import CompareViewer from '../components/editing/CompareViewer.vue'
import RecipeEditor from '../components/editing/RecipeEditor.vue'
import RunTimeline from '../components/editing/RunTimeline.vue'
import DerivativeReview from '../components/editing/DerivativeReview.vue'
import PublishPreview from '../components/editing/PublishPreview.vue'
import CollageSplit from '../components/editing/CollageSplit.vue'
import PlanEditor from '../components/editing/PlanEditor.vue'

const props = defineProps<{refreshKey?: number}>()

const {imageUrl, navigate: _navigate} = useWorkspace()
const {
  enabled, capabilitiesLoaded, tools,
  recipes, activeRecipeId, recipeName, recipeSteps, recipeBusy, recipeError,
  assets, assetTotal, assetPage, assetState, assetsBusy, assetsError,
  pendingSources, selectedSha, derivatives, derivativesTotal, selectedDerivativeId,
  derivativesBusy, derivativesError,
  tasks, tasksTotal, activeTask, tasksBusy, tasksError, submitBusy, taskActionBusy,
  reviewBusy, reviewError,
  editingModels, manualTemplate, activePlan, planBusy, planPolling, planError,
  loadCapabilities, loadAssets, selectAsset, loadDerivatives,
  loadRecipes, selectRecipe, saveRecipe,
  submitTask, loadTasks, openTask, cancelTaskAction, retryRunAction, reviewAction,
  generatePlan, confirmPlanAction, startPlanPolling, stopPlanPolling,
  applyPlanRecipe, useManualTemplate,
  startPolling, stopPolling, refreshAll,
} = useEditing()

const publishOpen = ref(false)
const splitOpen = ref(false)

const selectedDerivative = computed<EditingDerivative | null>(() =>
  derivatives.value.find((d) => d.id === selectedDerivativeId.value) || null)
const formatLabels: Record<string, string> = {webp: 'WebP', png: 'PNG 无损', jpeg: 'JPEG'}
const stateLabels: Record<string, string> = {success: '已打标', review: '待复核', failed: '失败', pending: '待打标'}

/** 输出预估（只展示业务可理解的尺寸/格式，不展示内部参数） */
const outputEstimate = computed(() => {
  const exportStep = recipeSteps.value.find((s) => s.tool === 'display_export')
  if (!exportStep) return '尚未设置成品导出步骤'
  const maxSide = Number(exportStep.params.max_side ?? 1024)
  const format = String(exportStep.params.format ?? 'webp')
  const quality = Number(exportStep.params.quality ?? 85)
  const sr = recipeSteps.value.find((s) => s.tool === 'super_resolution')
  const scale = sr ? Number(sr.params.scale ?? 2) : 0
  const parts = [`导出长边不超过 ${maxSide} 像素`, `格式 ${formatLabels[format] || format}`]
  if (format !== 'png') parts.push(`画质 ${quality}`)
  if (scale) parts.unshift(`先放大 ${scale} 倍再做成品导出`)
  return '预计输出：' + parts.join(' · ')
})
const selectedAsset = computed(() => assets.value.find((item) => item.image_sha === selectedSha.value) || null)
const scaleHint = computed(() => recipeScaleHint(
  recipeSteps.value, Number(selectedAsset.value?.width) || undefined,
  Number(selectedAsset.value?.height) || undefined))
const originalMeta = computed(() => selectedAsset.value
  ? `${selectedAsset.value.width}×${selectedAsset.value.height}` : '')
const derivativeMeta = computed(() => selectedDerivative.value
  ? `${selectedDerivative.value.width}×${selectedDerivative.value.height} · 第 ${selectedDerivative.value.version} 版` : '')
const originalUrl = computed(() => selectedSha.value ? imageUrl(selectedSha.value) : '')
const derivativeUrl = computed(() => selectedDerivativeId.value ? editingImageUrl(selectedDerivativeId.value) : '')
const processingCount = computed(() =>
  tasks.value.filter((t) => ['QUEUED', 'RUNNING'].includes(t.status)).length)

function cardTags(item: any): string[] {
  return [...(item?.tags?.colors || []), ...(item?.tags?.styles || [])]
}
function pageAssets(offset: number): void {
  assetPage.value = Math.max(1, assetPage.value + offset)
  void loadAssets()
}
function changeFilter(): void {
  assetPage.value = 1
  void loadAssets()
}
async function submit(): Promise<void> {
  const task = await submitTask()
  if (task) startPolling()
}
async function onGeneratePlan(requestText: string): Promise<void> {
  const created = await generatePlan(requestText)
  if (created) startPlanPolling()
}
async function onConfirmPlan(recipe: EditingRecipeBody): Promise<void> {
  if (activePlan.value) {
    const result = await confirmPlanAction(recipe)
    if (result) startPolling()
    return
  }
  applyPlanRecipe(recipe)
  const task = await submitTask()
  if (task) startPolling()
}
function onManualTemplate(recipe?: EditingRecipeBody): void {
  const template = useManualTemplate()
  applyPlanRecipe(recipe?.steps?.length ? recipe : template)
}
async function review(payload: {id: string; decision: 'APPROVED' | 'REJECTED'; reason: string}): Promise<void> {
  await reviewAction(payload.id, payload.decision, payload.reason)
}
async function openPublish(): Promise<void> {
  if (!selectedDerivative.value) return
  publishOpen.value = true
}
async function onPublished(): Promise<void> {
  await loadDerivatives()
}
async function onSplitCommitted(): Promise<void> {
  await loadAssets()
}

onMounted(async () => {
  await refreshAll()
  if (processingCount.value) startPolling()
})
onBeforeUnmount(() => stopPolling())
onBeforeUnmount(() => stopPlanPolling())
watch(() => props.refreshKey, () => { void refreshAll() })
</script>

<template>
  <div class="editing-workbench">
    <el-alert v-if="capabilitiesLoaded && !enabled" type="info" show-icon :closable="false"
              title="素材加工功能当前未开启（默认关闭）。开启后再回到本页使用。"/>

    <template v-else>
      <div class="editing-grid">
        <!-- 左：素材列表与过滤 -->
        <section class="panel editing-col assets-col">
          <div class="col-head">
            <h3>选择素材</h3>
            <span class="muted">共 {{ assetTotal }} 张 · 仅显示美甲成品</span>
          </div>
          <div class="toolbar compact">
            <el-select v-model="assetState" placeholder="全部状态" size="small" @change="changeFilter">
              <el-option label="已打标" value="success"/>
              <el-option label="待复核" value="review"/>
              <el-option label="失败" value="failed"/>
              <el-option label="待打标" value="pending"/>
            </el-select>
            <el-button size="small" :loading="assetsBusy" @click="loadAssets()">刷新</el-button>
          </div>
          <el-alert v-if="assetsError" :title="assetsError" type="error" show-icon :closable="false"/>
          <div class="asset-list" v-loading="assetsBusy">
            <button v-for="item in assets" :key="item.image_sha" type="button" class="asset-card"
                    :class="{active: item.image_sha === selectedSha}"
                    @click="selectAsset(item.image_sha)">
              <img :src="imageUrl(item.image_sha)" alt="素材缩略图" loading="lazy"/>
              <span class="asset-meta">
                <el-tag size="small" effect="plain" :type="item.status === 'review' ? 'warning' : 'info'">
                  {{ stateLabels[item.status] || '未知状态' }}
                </el-tag>
                <el-tag v-for="tag in cardTags(item)" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
              </span>
            </button>
            <el-empty v-if="!assets.length && !assetsBusy" description="当前条件下没有素材"/>
          </div>
          <div class="pager">
            <el-button size="small" plain :disabled="assetPage <= 1 || assetsBusy" @click="pageAssets(-1)">上一页</el-button>
            <span class="muted">第 {{ assetPage }} 页</span>
            <el-button size="small" plain :disabled="assetPage * 12 >= assetTotal || assetsBusy"
                       @click="pageAssets(1)">下一页</el-button>
          </div>
        </section>

        <!-- 中：原图 / 成品对比与审核 -->
        <section class="panel editing-col compare-col">
          <div class="col-head">
            <h3>原图 / 成品对比</h3>
            <span class="col-actions">
              <el-button v-if="selectedSha" size="small" plain @click="splitOpen = true">拼图切图</el-button>
              <el-button v-if="selectedDerivative" size="small" type="primary" plain @click="openPublish">
                发布预演
              </el-button>
            </span>
          </div>
          <el-empty v-if="!selectedSha" description="从左侧选择一张素材开始加工"/>
          <template v-else>
            <CompareViewer :original-url="originalUrl" :derivative-url="derivativeUrl || undefined"
                           :original-meta="originalMeta" :derivative-meta="derivativeMeta"/>
            <div v-if="derivativesTotal > 0" class="review-block">
              <h4 class="block-title">版本与审核（共 {{ derivativesTotal }} 个成品）</h4>
              <DerivativeReview :derivatives="derivatives" :selected-id="selectedDerivativeId"
                                :busy="derivativesBusy" :review-busy="reviewBusy" :error="derivativesError"
                                @select="(id: string) => selectedDerivativeId = id" @review="review"/>
              <el-alert v-if="reviewError" :title="reviewError" type="error" show-icon :closable="false"/>
            </div>
            <p v-else class="muted empty-hint">还没有成品：在右侧配置步骤后点击「开始加工」</p>
          </template>
        </section>

        <!-- 右：步骤参数、输出预估、运行 -->
        <section class="panel editing-col recipe-col">
          <div class="col-head">
            <h3>处理方案</h3>
            <el-button size="small" link @click="loadDerivatives()">刷新成品版本</el-button>
          </div>
          <p class="muted recipe-hint">处理方案 = 对所选素材按顺序执行的步骤与参数（如质量检查 → 锐化 → 导出），保存后可重复使用；不选已有方案也会用当前步骤。</p>
          <h4 class="block-title">智能方案</h4>
          <PlanEditor :models="editingModels" :tools="tools" :plan="activePlan"
                      :busy="planBusy || planPolling" :error="planError"
                      :manual-template="manualTemplate"
                      @generate="onGeneratePlan" @confirm="onConfirmPlan"
                      @manual-template="onManualTemplate"/>
          <div class="recipe-head">
            <el-select :model-value="activeRecipeId"
                       :placeholder="recipes.length ? '选择已保存方案' : '暂无已保存方案（可直接保存当前方案）'"
                       no-data-text="还没有保存过方案：填好名称后点「保存方案」，或直接点「开始加工」自动保存"
                       clearable size="small"
                       @update:model-value="(value: string) => value && selectRecipe(value)">
              <el-option v-for="record in recipes" :key="record.id"
                         :label="(record.name || '未命名方案') + '（第 ' + record.version + ' 版）'" :value="record.id"/>
            </el-select>
            <el-input v-model="recipeName" placeholder="方案名称" maxlength="100" clearable size="small"/>
            <el-button size="small" :loading="recipeBusy" @click="saveRecipe">保存方案</el-button>
          </div>
          <el-alert v-if="recipeError" :title="recipeError" type="error" show-icon :closable="false"/>
          <RecipeEditor v-model="recipeSteps" :tools="tools"/>
          <p class="estimate">{{ outputEstimate }}</p>
          <el-alert v-if="scaleHint" class="scale-hint" type="warning" show-icon :closable="false"
                    :title="scaleHint"/>
          <el-alert v-if="pendingSources.length" type="info" show-icon :closable="false"
                    :title="'已从素材管理选中 ' + pendingSources.length + ' 张素材，点击开始加工将一起提交'"/>
          <el-button type="primary" class="run-btn" :loading="submitBusy" :disabled="submitBusy"
                     @click="submit">开始加工</el-button>
          <p v-if="selectedAsset" class="muted">当前素材：{{ selectedSha.slice(0, 12) }}…</p>
        </section>
      </div>

      <!-- 下：任务列表 -->
      <section class="panel">
        <div class="col-head">
          <h3>加工任务</h3>
          <span class="muted">
            共 {{ tasksTotal }} 个{{ processingCount ? ' · ' + processingCount + ' 个进行中（每 2 秒自动刷新）' : '' }}
          </span>
        </div>
        <RunTimeline :tasks="tasks" :active-task="activeTask" :busy="tasksBusy" :action-busy="taskActionBusy"
                     :error="tasksError" :selected-sha="selectedSha"
                     @open="openTask" @cancel="cancelTaskAction" @retry="retryRunAction"/>
      </section>

      <PublishPreview v-model="publishOpen" :derivative="selectedDerivative" @published="onPublished"/>
      <CollageSplit v-model="splitOpen" :source-sha="selectedSha" @committed="onSplitCommitted"/>
    </template>
  </div>
</template>

<style scoped>
.editing-workbench{display:flex;flex-direction:column;gap:0;min-width:0}
.editing-grid{display:grid;grid-template-columns:260px minmax(0,1.2fr) minmax(300px,1fr);gap:16px}
.editing-col{min-width:0;display:flex;flex-direction:column;gap:12px;margin-bottom:16px}
.col-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.col-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.col-head h3{margin:0}
.toolbar.compact{gap:8px}
.toolbar.compact .el-select{flex:1}
.asset-list{display:flex;flex-direction:column;gap:8px;max-height:520px;overflow-y:auto}
.asset-card{display:flex;gap:10px;align-items:center;border:1px solid #e5e7eb;background:#fff;border-radius:10px;padding:6px;cursor:pointer;text-align:left}
.asset-card.active{border-color:#805779;box-shadow:0 0 0 1px #80577922}
.asset-card img{width:52px;height:52px;object-fit:cover;border-radius:6px;display:block;flex:0 0 auto}
.asset-meta{display:flex;flex-wrap:wrap;gap:4px;min-width:0}
.pager{display:flex;align-items:center;justify-content:space-between;gap:8px}
.review-block{display:flex;flex-direction:column;gap:10px}
.block-title{margin:4px 0 0;font-size:14px;color:#514057}
.empty-hint{margin:0}
.recipe-head{display:grid;grid-template-columns:1fr 1fr auto;gap:8px}
.recipe-hint{margin:0 0 8px;font-size:12px;line-height:1.5}
.scale-hint{margin-bottom:8px}
.run-btn{width:100%}
.estimate{margin:0;font-size:12px;color:#625a6b;background:#f6f4f8;border-radius:8px;padding:8px 10px}
@media(max-width:1180px){.editing-grid{grid-template-columns:1fr}.recipe-head{grid-template-columns:1fr}}
</style>
