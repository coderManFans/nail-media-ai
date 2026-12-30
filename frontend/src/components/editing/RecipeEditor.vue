<script setup lang="ts">
/** 有序步骤与参数（EDIT1-BR-008）。
 *
 * 只展示有业务意义、用户需要决策的参数（UI-006/UI-010）；工具/版本由后端注册表决定。
 * 模型不可用的工具给出中文原因并禁止添加（不提供静默降级）。
 */
import {computed} from 'vue'
import type {RecipeStep, ToolCapability} from '../../api/editing'
import {TOOL_LABELS} from '../../composables/useEditing'

const props = defineProps<{
  modelValue: RecipeStep[]
  tools: ToolCapability[]
}>()
const emit = defineEmits<{(e: 'update:modelValue', value: RecipeStep[]): void}>()

const steps = computed(() => props.modelValue)
const removableTools = ['watermark_removal', 'text_removal', 'smart_crop', 'background_blur', 'background_remove', 'crop', 'resize', 'sharpen', 'denoise', 'super_resolution']
const singleUseTools = ['super_resolution', 'watermark_removal', 'text_removal', 'smart_crop', 'background_blur', 'background_remove']

function availability(toolId: string): ToolCapability | undefined {
  return props.tools.find((tool) => tool.id === toolId)
}
function toolBlocked(toolId: string): string {
  const tool = availability(toolId)
  if (tool && !tool.available) return tool.reason || '当前不可用'
  return ''
}
function replace(next: RecipeStep[]): void {
  emit('update:modelValue', next.map((step) => ({tool: step.tool, params: {...step.params}})))
}
function setParam(index: number, key: string, value: unknown): void {
  const next = steps.value.map((step) => ({tool: step.tool, params: {...step.params}}))
  if (value === undefined || value === null || value === '') delete next[index].params[key]
  else next[index].params[key] = value
  replace(next)
}
function displayValue(index: number, key: string, fallback: string | number): string | number {
  const value = steps.value[index]?.params?.[key]
  return value === undefined || value === null ? fallback : (value as string | number)
}
const addable = computed(() => removableTools.filter((tool) => {
  const list = steps.value
  if (singleUseTools.includes(tool) && list.some((s) => s.tool === tool)) return false
  if (toolBlocked(tool)) return false
  return true
}))
function stockParams(tool: string): Record<string, unknown> {
  if (tool === 'watermark_removal') return {mode: 'auto', padding: 8, radius: 4}
  if (tool === 'text_removal') return {mode: 'auto', padding: 8, radius: 4, min_confidence: 0.3}
  if (tool === 'smart_crop') return {ratio: '1:1', padding: 0.1}
  if (tool === 'background_blur') return {strength: 12, feather: 4}
  if (tool === 'background_remove') return {}
  if (tool === 'crop') return {x: 0, y: 0, width: 512, height: 512}
  if (tool === 'resize') return {max_side: 1024}
  if (tool === 'sharpen') return {amount: 0.5}
  if (tool === 'denoise') return {strength: 3}
  if (tool === 'super_resolution') return {scale: 2}
  return {}
}
function addStep(tool: string): void {
  const exportIndex = steps.value.length - 1
  const next = steps.value.map((step) => ({tool: step.tool, params: {...step.params}}))
  next.splice(Math.max(1, exportIndex), 0, {tool, params: stockParams(tool)})
  replace(next)
}
function removeStep(index: number): void {
  if (index <= 0 || index >= steps.value.length - 1) return
  replace(steps.value.filter((_, i) => i !== index))
}
function moveStep(index: number, direction: -1 | 1): void {
  const target = index + direction
  if (index <= 0 || index >= steps.value.length - 1) return
  if (target <= 0 || target >= steps.value.length - 1) return
  const next = steps.value.map((step) => ({tool: step.tool, params: {...step.params}}))
  const [moved] = next.splice(index, 1)
  next.splice(target, 0, moved)
  replace(next)
}
</script>

<template>
  <div class="recipe-editor">
    <el-timeline>
      <el-timeline-item v-for="(step, index) in steps" :key="index"
                        :timestamp="'第 ' + (index + 1) + ' 步'" placement="top">
        <div class="step-card">
          <div class="step-head">
            <strong>{{ TOOL_LABELS[step.tool] || '未知步骤' }}</strong>
            <span v-if="toolBlocked(step.tool)" class="step-blocked">{{ toolBlocked(step.tool) }}</span>
            <span class="step-actions">
              <el-button v-if="index > 0 && index < steps.length - 1" link size="small"
                         @click="moveStep(index, -1)">上移</el-button>
              <el-button v-if="index > 0 && index < steps.length - 1" link size="small"
                         @click="moveStep(index, 1)">下移</el-button>
              <el-button v-if="index > 0 && index < steps.length - 1" link type="danger" size="small"
                         @click="removeStep(index)">移除</el-button>
            </span>
          </div>

          <template v-if="step.tool === 'quality_inspect'">
            <p class="step-hint">自动检查尺寸、格式与清晰度，无需填写参数</p>
          </template>

          <template v-else-if="step.tool === 'crop'">
            <div class="param-grid">
              <label>左边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'x', 0))" :min="0"
                @update:model-value="(v: number | undefined) => setParam(index, 'x', v)"/></label>
              <label>上边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'y', 0))" :min="0"
                @update:model-value="(v: number | undefined) => setParam(index, 'y', v)"/></label>
              <label>裁剪宽度（像素）<el-input-number :model-value="Number(displayValue(index, 'width', 512))" :min="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'width', v)"/></label>
              <label>裁剪高度（像素）<el-input-number :model-value="Number(displayValue(index, 'height', 512))" :min="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'height', v)"/></label>
            </div>
          </template>

          <template v-else-if="step.tool === 'resize'">
            <div class="param-grid">
              <label>长边上限（像素）<el-input-number :model-value="Number(displayValue(index, 'max_side', 1024))"
                :min="128" :max="4096" :step="64"
                @update:model-value="(v: number | undefined) => setParam(index, 'max_side', v)"/></label>
            </div>
          </template>

          <template v-else-if="step.tool === 'sharpen'">
            <div class="param-grid">
              <label>锐化强度（0-2）<el-input-number :model-value="Number(displayValue(index, 'amount', 0.5))"
                :min="0" :max="2" :step="0.1"
                @update:model-value="(v: number | undefined) => setParam(index, 'amount', v)"/></label>
            </div>
          </template>

          <template v-else-if="step.tool === 'denoise'">
            <div class="param-grid">
              <label>降噪强度（1-10）<el-input-number :model-value="Number(displayValue(index, 'strength', 3))"
                :min="1" :max="10" :step="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'strength', v)"/></label>
            </div>
          </template>

          <template v-else-if="step.tool === 'watermark_removal'">
            <div class="param-grid">
              <label>检测方式
                <el-select :model-value="displayValue(index, 'mode', 'auto')"
                           @update:model-value="(v: unknown) => setParam(index, 'mode', v)">
                  <el-option label="自动检测文字水印" value="auto"/>
                  <el-option label="手动指定区域" value="region"/>
                </el-select>
              </label>
              <template v-if="displayValue(index, 'mode', 'auto') === 'region'">
                <label>左边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'x', 0))"
                  :min="0" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'x', v)"/></label>
                <label>上边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'y', 0))"
                  :min="0" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'y', v)"/></label>
                <label>区域宽度（像素）<el-input-number :model-value="Number(displayValue(index, 'width', 200))"
                  :min="8" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'width', v)"/></label>
                <label>区域高度（像素）<el-input-number :model-value="Number(displayValue(index, 'height', 80))"
                  :min="8" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'height', v)"/></label>
              </template>
              <label>边距（像素，0-64）<el-input-number :model-value="Number(displayValue(index, 'padding', 8))"
                :min="0" :max="64"
                @update:model-value="(v: number | undefined) => setParam(index, 'padding', v)"/></label>
              <label>修复半径（1-15）<el-input-number :model-value="Number(displayValue(index, 'radius', 4))"
                :min="1" :max="15"
                @update:model-value="(v: number | undefined) => setParam(index, 'radius', v)"/></label>
            </div>
            <p class="step-hint">自动模式只识别并修复水印文字或画面边缘短文字（识别不到会跳过该步）；手动模式按给定像素区域修复，可用于 OCR 找不到的水印或小图标</p>
            <p v-if="toolBlocked('watermark_removal')" class="step-blocked">{{ toolBlocked('watermark_removal') }}</p>
          </template>

          <template v-else-if="step.tool === 'text_removal'">
            <div class="param-grid">
              <label>检测方式
                <el-select :model-value="displayValue(index, 'mode', 'auto')"
                           @update:model-value="(v: unknown) => setParam(index, 'mode', v)">
                  <el-option label="自动删除全部文字" value="auto"/>
                  <el-option label="手动指定区域" value="region"/>
                </el-select>
              </label>
              <template v-if="displayValue(index, 'mode', 'auto') === 'region'">
                <label>左边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'x', 0))"
                  :min="0" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'x', v)"/></label>
                <label>上边起点（像素）<el-input-number :model-value="Number(displayValue(index, 'y', 0))"
                  :min="0" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'y', v)"/></label>
                <label>区域宽度（像素）<el-input-number :model-value="Number(displayValue(index, 'width', 200))"
                  :min="8" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'width', v)"/></label>
                <label>区域高度（像素）<el-input-number :model-value="Number(displayValue(index, 'height', 80))"
                  :min="8" :max="4096"
                  @update:model-value="(v: number | undefined) => setParam(index, 'height', v)"/></label>
              </template>
              <label v-if="displayValue(index, 'mode', 'auto') === 'auto'">最低置信度（0-1）
                <el-input-number :model-value="Number(displayValue(index, 'min_confidence', 0.3))"
                  :min="0" :max="1" :step="0.05"
                  @update:model-value="(v: number | undefined) => setParam(index, 'min_confidence', v)"/></label>
              <label>边距（像素，0-64）<el-input-number :model-value="Number(displayValue(index, 'padding', 8))"
                :min="0" :max="64"
                @update:model-value="(v: number | undefined) => setParam(index, 'padding', v)"/></label>
              <label>修复半径（1-15）<el-input-number :model-value="Number(displayValue(index, 'radius', 4))"
                :min="1" :max="15"
                @update:model-value="(v: number | undefined) => setParam(index, 'radius', v)"/></label>
            </div>
            <p class="step-hint">删除图片上的全部文字/教程字幕/文案（与去水印不同：不做关键词筛选，识别到的文字都会去除；识别不到会跳过该步）；可用最低置信度过滤噪点，或改用手动区域框选；复杂纹理背景可能留痕</p>
            <p v-if="toolBlocked('text_removal')" class="step-blocked">{{ toolBlocked('text_removal') }}</p>
          </template>

          <template v-else-if="step.tool === 'smart_crop'">
            <div class="param-grid">
              <label>目标比例
                <el-select :model-value="displayValue(index, 'ratio', '1:1')"
                           @update:model-value="(v: unknown) => setParam(index, 'ratio', v)">
                  <el-option label="1:1 方形" value="1:1"/>
                  <el-option label="3:4 竖图" value="3:4"/>
                  <el-option label="9:16 手机竖屏" value="9:16"/>
                </el-select>
              </label>
              <label>边距比例（0.05-0.4）<el-input-number :model-value="Number(displayValue(index, 'padding', 0.1))"
                :min="0.05" :max="0.4" :step="0.05"
                @update:model-value="(v: number | undefined) => setParam(index, 'padding', v)"/></label>
            </div>
            <p class="step-hint">根据手部/甲面候选区域自动构图；低置信度、遮挡、足甲或无法完整容纳时会跳过并提示人工裁剪</p>
            <p v-if="toolBlocked('smart_crop')" class="step-blocked">{{ toolBlocked('smart_crop') }}</p>
          </template>

          <template v-else-if="step.tool === 'background_blur'">
            <div class="param-grid">
              <label v-if="'radius' in step.params">背景虚化半径（1-20）
                <el-input-number :model-value="Number(displayValue(index, 'radius', 8))"
                  :min="1" :max="20" :step="1"
                  @update:model-value="(v: number | undefined) => setParam(index, 'radius', v)"/></label>
              <label v-else>背景虚化强度（1-30）<el-input-number :model-value="Number(displayValue(index, 'strength', 12))"
                :min="1" :max="30" :step="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'strength', v)"/></label>
              <label>边缘过渡（0-20）<el-input-number :model-value="Number(displayValue(index, 'feather', 4))"
                :min="0" :max="20" :step="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'feather', v)"/></label>
            </div>
            <p class="step-hint">只保留手部/美甲主体清晰，背景做虚化并校验前景变化率；未检测到主体或整张图都是主体时会跳过该步</p>
            <p v-if="toolBlocked('background_blur')" class="step-blocked">{{ toolBlocked('background_blur') }}</p>
          </template>

          <template v-else-if="step.tool === 'background_remove'">
            <p class="step-hint">去除背景并输出透明图片（保持前景原像素）；导出格式请选择 PNG 或 WebP，不能使用 JPEG</p>
            <p v-if="toolBlocked('background_remove')" class="step-blocked">{{ toolBlocked('background_remove') }}</p>
          </template>

          <template v-else-if="step.tool === 'super_resolution'">
            <div class="param-grid">
              <label>放大倍数
                <el-select :model-value="displayValue(index, 'scale', 2)"
                           @update:model-value="(v: unknown) => setParam(index, 'scale', v)">
                  <el-option label="2 倍" :value="2"/>
                  <el-option label="4 倍（长边 ≤ 960 像素时可用）" :value="4"/>
                </el-select>
              </label>
            </div>
            <p v-if="toolBlocked('super_resolution')" class="step-blocked">{{ toolBlocked('super_resolution') }}</p>
          </template>

          <template v-else-if="step.tool === 'display_export'">
            <p v-if="steps.some((s) => s.tool === 'background_remove') && displayValue(index, 'format', 'webp') === 'jpeg'"
               class="step-blocked">背景去除输出透明图，导出格式请改用 PNG 或 WebP（不能选 JPEG）</p>
            <div class="param-grid">
              <label>输出格式
                <el-select :model-value="displayValue(index, 'format', 'webp')"
                           @update:model-value="(v: unknown) => setParam(index, 'format', v)">
                  <el-option label="WebP（推荐）" value="webp"/>
                  <el-option label="PNG（无损）" value="png"/>
                  <el-option label="JPEG" value="jpeg"/>
                </el-select>
              </label>
              <label>画质（60-100）<el-input-number :model-value="Number(displayValue(index, 'quality', 85))"
                :min="60" :max="100" :step="1"
                @update:model-value="(v: number | undefined) => setParam(index, 'quality', v)"/></label>
              <label>导出长边上限（像素）<el-input-number :model-value="Number(displayValue(index, 'max_side', 1024))"
                :min="128" :max="4096" :step="64"
                @update:model-value="(v: number | undefined) => setParam(index, 'max_side', v)"/></label>
            </div>
          </template>
        </div>
      </el-timeline-item>
    </el-timeline>

    <div class="add-row">
      <span class="muted">添加可选步骤：</span>
      <el-button v-for="tool in addable" :key="tool" size="small" plain @click="addStep(tool)">
        {{ TOOL_LABELS[tool] }}
      </el-button>
      <span v-if="!addable.length" class="muted">没有可添加的步骤</span>
    </div>
  </div>
</template>

<style scoped>
.recipe-editor{min-width:0}
.step-card{background:#fff;border:1px solid #ebe7ee;border-radius:10px;padding:12px}
.step-head{display:flex;align-items:center;gap:8px;margin-bottom:8px}
.step-actions{margin-left:auto;display:flex;gap:2px}
.step-hint{margin:0;color:#817989;font-size:12px}
.step-blocked{color:#b04a4a;font-size:12px}
.param-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.param-grid label{display:flex;flex-direction:column;gap:6px;font-size:12px;color:#625a6b}
.param-grid .el-input-number,.param-grid .el-select{width:100%}
.add-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
</style>
