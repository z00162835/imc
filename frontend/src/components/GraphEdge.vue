<script setup lang="ts">
import { BaseEdge, type EdgeProps } from '@vue-flow/core'
import { computed } from 'vue'

// 同一对节点之间的多条边用不同的弯曲量分开画（SPEC 第 8.6 节）
const props = defineProps<EdgeProps<{ offset: number; down: boolean; emphasis: boolean; dim: boolean }>>()

const geometry = computed(() => {
  const { sourceX: sx, sourceY: sy, targetX: tx, targetY: ty } = props
  const offset = props.data?.offset ?? 0
  const dx = tx - sx
  const dy = ty - sy
  const length = Math.hypot(dx, dy) || 1
  // 控制点沿连线的垂直方向偏移
  const cx = (sx + tx) / 2 + (-dy / length) * offset
  const cy = (sy + ty) / 2 + (dx / length) * offset
  return {
    path: `M ${sx} ${sy} Q ${cx} ${cy} ${tx} ${ty}`,
    labelX: (sx + 2 * cx + tx) / 4,
    labelY: (sy + 2 * cy + ty) / 4,
  }
})

const style = computed(() => {
  const d = props.data
  const color = d?.down ? '#d64545' : d?.emphasis ? '#2f6fed' : '#9aa6b8'
  return {
    stroke: color,
    strokeWidth: d?.emphasis || d?.down ? 2.5 : 1.5,
    strokeDasharray: d?.down ? '6 4' : undefined,
    opacity: d?.dim ? 0.25 : 1,
  }
})

const labelStyle = computed(() => ({
  fill: props.data?.down ? '#d64545' : props.data?.emphasis ? '#2f6fed' : '#6b7686',
  fontSize: '11px',
  fontWeight: props.data?.emphasis || props.data?.down ? 600 : 400,
  opacity: props.data?.dim ? 0.3 : 1,
}))
</script>

<template>
  <BaseEdge
    :id="id"
    :path="geometry.path"
    :style="style"
    :marker-end="markerEnd"
    :label="label"
    :label-x="geometry.labelX"
    :label-y="geometry.labelY"
    :label-style="labelStyle"
    :label-show-bg="true"
    :label-bg-style="{ fill: '#fbfcfe', opacity: data?.dim ? 0.3 : 0.95 }"
    :label-bg-padding="[4, 2]"
    :label-bg-border-radius="3"
  />
</template>
