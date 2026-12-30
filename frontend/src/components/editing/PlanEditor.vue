<script setup lang="ts">
/** 第二期：自然语言智能方案编辑器（EDIT2-BR-007）。
 *
 * - 自然语言需求（1..1000 字）提交后异步生成 recipe，轮询结果；
 * - 展示本地模型可用状态（翻译为中文，不展示 URL/凭证/原始 JSON）；
 * - 方案步骤由结构化 RecipeEditor 编辑，风险标记中文化；
 * - 模型不可用可回退手工模板；人工点击「确认方案并开始加工」才创建任务。
 */
import {computed, ref, watch} from 'vue'
import type {EditingPlan, EditingRecipeBody, LocalModelCapability, RecipeStep, ToolCapability} from '../../api/editing'
import {
  MANUAL_FALLBACK_STEPS,
  PLAN_STATUS_LABELS,
  RISK_FLAG_LABELS,
  cloneRecipeSteps,
  planStatusLabel,
  riskFlagLabel,
} from '../../composables/useEditing'
import RecipeEditor from './RecipeEditor.vue'

const props = defineProps<{
  models?: LocalModelCapability[]
  tools: ToolCapability[]
  plan?: EditingPlan | null
  busy?: boolean
  error?: string
  manualTemplate?: EditingRecipeBody | null
}>()
const emit = defineEmits<{
  (e: 'generate', requestText: string): void
  (e: 'confirm', recipe: EditingRecipeBody): void
  (e: 'manual-template', recipe: EditingRecipeBody): void
}>()

const requestText = ref('')
const localSteps = ref<RecipeStep[]>([])
const localRecipeError = ref('')
const statusLabels = PLAN_STATUS_LABELS
const riskLabels = RISK_FLAG_LABELS

const modelAvailable = computed(() => (props.models || []).some((model) => model.available))
const availableModelId = computed(() => (props.models || []).find((model) => model.available)?.id || '')
const modelStatusText = computed(() => modelAvailable.value
  ? `本地模型可用：${availableModelId.value}`
  : '本地规划模型不可用，可回退手工模板')
const request_text = computed(() => requestText.value.trim())
const riskFlagLabels = computed(() => (props.plan?.risk_flags || []).map((flag) => riskFlagLabel(flag)))
const planStatusText = computed(() => planStatusLabel(props.plan?.status || 'PROPOSED'))
const canConfirm = computed(() => !!localSteps.value.length && props.plan?.status !== 'CONFIRMED')

watch(() => props.plan?.id, () => {
  if (props.plan?.recipe?.steps?.length) {
    localSteps.value = cloneRecipeSteps(props.plan.recipe.steps)
  }
}, {immediate: true})
watch(() => props.plan?.recipe, (recipe) => {
  if (recipe?.steps?.length) localSteps.value = cloneRecipeSteps(recipe.steps)
})

function generate(): void {
  if (props.busy || !modelAvailable.value) return
  if (!request_text.value || request_text.value.length > 1000) {
    localRecipeError.value = '请填写加工需求（1-1000 字）'
    return
  }
  localRecipeError.value = ''
  emit('generate', request_text.value)
}

function fallbackRecipe(): EditingRecipeBody {
  const source = props.manualTemplate?.steps?.length
    ? props.manualTemplate.steps
    : MANUAL_FALLBACK_STEPS
  return {recipe_version: '1.0', steps: cloneRecipeSteps(source)}
}

function applyManual(): void {
  const recipe = fallbackRecipe()
  localSteps.value = cloneRecipeSteps(recipe.steps)
  localRecipeError.value = ''
  emit('manual-template', recipe)
}

function confirm(): void {
  if (props.busy || !localSteps.value.length) return
  localRecipeError.value = ''
  emit('confirm', {recipe_version: '1.0', steps: cloneRecipeSteps(localSteps.value)})
}
</script>

<template>
  <section class="plan-editor">
    <div class="plan-head">
      <h4>智能方案（自然语言）</h4>
      <el-tag size="small" effect="plain" :type="modelAvailable ? 'success' : 'warning'">
        {{ modelStatusText }}
      </el-tag>
    </div>
    <el-alert v-if="!modelAvailable && models && models.length" type="info" show-icon :closable="false"
              title="本地规划模型不可用，可回退手工模板；手工模板无需模型即可继续加工"/>
    <div class="plan-request">
      <el-input v-model="requestText" type="textarea" :rows="3" maxlength="1000"
                show-word-limit
                placeholder="用自然语言描述加工需求，例如：把指甲裁成 1:1，背景虚化后导出 WebP（最多 1000 字）"/>
      <div class="plan-actions">
        <el-button type="primary" :loading="!!busy" :disabled="!!busy || !modelAvailable || !request_text"
                   @click="generate">生成方案</el-button>
        <el-button :disabled="!!busy" @click="applyManual">使用手工模板</el-button>
      </div>
    </div>
    <el-alert v-if="error || localRecipeError" :title="error || localRecipeError"
              type="error" show-icon :closable="false"/>
    <div v-if="plan" class="plan-meta">
      <span class="muted">方案状态：</span>
      <el-tag size="small" effect="plain">{{ statusLabels[plan.status] || planStatusText }}</el-tag>
      <span v-if="plan.model_id" class="muted">生成模型：{{ plan.model_id }}</span>
    </div>
    <div v-if="riskFlagLabels.length" class="plan-risks">
      <span class="muted">风险提示：</span>
      <el-tag v-for="label in riskFlagLabels" :key="label" size="small" type="warning" effect="plain">
        {{ label }}
      </el-tag>
    </div>
    <div v-if="localSteps.length" class="plan-steps">
      <RecipeEditor v-model="localSteps" :tools="tools"/>
      <el-button type="primary" class="confirm-btn" :loading="!!busy" :disabled="!!busy || !canConfirm"
                 @click="confirm">确认方案并开始加工</el-button>
    </div>
    <p class="hint muted">生成结果由本地模型给出，需人工核对方案与风险提示后再确认；模型不可用时可随时改用手工模板。</p>
  </section>
</template>

<style scoped>
.plan-editor{display:flex;flex-direction:column;gap:10px;border:1px solid #ebe7ee;border-radius:10px;padding:12px;background:#faf8fb;margin-bottom:12px}
.plan-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.plan-head h4{margin:0;font-size:14px}
.plan-request{display:flex;flex-direction:column;gap:8px}
.plan-actions{display:flex;gap:8px;flex-wrap:wrap}
.plan-meta{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px}
.plan-risks{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px}
.plan-steps{display:flex;flex-direction:column;gap:10px}
.confirm-btn{width:100%}
.hint{margin:0;font-size:12px;line-height:1.5}
</style>
