<script setup lang="ts">
/** 原图 / 成品双视图对比（EDIT1-BR-008）。
 *
 * 真实两张图叠在同一坐标系里（同容器、同尺寸、同缩放），滑杆只改变成品层的裁切位置，
 * 不会造成两图错位；初始缩放固定为 1（不改变图片的初始展示尺寸），缩放由用户主动调整。
 */
import {computed, ref} from 'vue'

const props = defineProps<{
  originalUrl: string
  derivativeUrl?: string
  originalAlt?: string
  derivativeAlt?: string
}>()

const split = ref(50)      // 0-100：左侧原图，右侧成品
const zoom = ref(1)        // 1-3 倍，两图同时缩放
const hasDerivative = computed(() => !!props.derivativeUrl)
const overlayClip = computed(() => `inset(0 0 0 ${split.value}%)`)
const stageStyle = computed(() => ({width: Math.round(zoom.value * 100) + '%'}))
</script>

<template>
  <div class="compare-viewer">
    <div class="compare-frame">
      <div class="compare-stage" :style="stageStyle">
        <img class="compare-layer" :src="originalUrl" :alt="originalAlt || '原图'" draggable="false"/>
        <div v-if="hasDerivative" class="compare-overlay" :style="{clipPath: overlayClip}">
          <img class="compare-layer" :src="derivativeUrl" :alt="derivativeAlt || '成品图'" draggable="false"/>
        </div>
        <div v-if="hasDerivative" class="compare-divider" :style="{left: split + '%'}"
             aria-hidden="true"><span class="compare-divider-handle">⇆</span></div>
        <span class="compare-tag left">原图</span>
        <span v-if="hasDerivative" class="compare-tag right">成品</span>
      </div>
    </div>
    <div v-if="hasDerivative" class="compare-controls">
      <label>对比位置</label>
      <el-slider v-model="split" :min="0" :max="100" :step="1" aria-label="原图与成品对比位置"/>
      <label>缩放（两张图同步）</label>
      <el-slider v-model="zoom" :min="1" :max="3" :step="0.1" aria-label="对比缩放"/>
      <p class="compare-hint">同一张照片、同一坐标系：分界线<b>左侧是原图</b>、<b>右侧是成品</b>，拖动滑杆移动分界线即可对齐看细节差异；缩放会让两张图同步放大。</p>
    </div>
    <div v-else class="compare-empty">该素材还没有成品，选择右侧方案并运行后可在这里对比</div>
  </div>
</template>

<style scoped>
.compare-viewer{display:flex;flex-direction:column;gap:12px;min-width:0}
.compare-frame{position:relative;background:#f3f1f5;border-radius:10px;overflow:auto;max-height:460px;display:flex;justify-content:center;align-items:flex-start}
.compare-stage{position:relative;aspect-ratio:1/1;flex:0 0 auto;min-width:100%;max-width:300%;align-self:flex-start}
.compare-layer{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;user-select:none;pointer-events:none}
.compare-overlay{position:absolute;inset:0}
.compare-divider{position:absolute;top:0;bottom:0;width:2px;margin-left:-1px;background:#fff;box-shadow:0 0 0 1px #80577966;pointer-events:none;z-index:2}
.compare-divider-handle{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:24px;height:24px;border-radius:50%;background:#fff;border:2px solid #805779;color:#805779;font-size:12px;line-height:20px;text-align:center;box-shadow:0 2px 6px #00000026}
.compare-hint{grid-column:1/-1;margin:0;font-size:12px;color:#817989;line-height:1.5}
.compare-tag{position:absolute;top:8px;padding:2px 10px;border-radius:10px;font-size:12px;background:#ffffffdd;color:#514057}
.compare-tag.left{left:8px}.compare-tag.right{right:8px}
.compare-controls{display:grid;grid-template-columns:auto minmax(80px,1fr) auto minmax(80px,1fr);gap:10px;align-items:center}
.compare-controls label{font-size:12px;color:#625a6b}
.compare-empty{color:#9a94a3;font-size:12px;text-align:center;padding:16px}
@media(max-width:700px){.compare-controls{grid-template-columns:1fr}}
</style>
