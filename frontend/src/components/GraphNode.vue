<script setup lang="ts">
import { Handle, Position } from '@vue-flow/core'

defineProps<{ data: { label: string; note: string; kind: string; highlight: boolean; emphasis: boolean; dim: boolean } }>()

// 四个方向各一个连接点，边按两端的相对位置选用
const handles = [
  { id: 't', position: Position.Top },
  { id: 'b', position: Position.Bottom },
  { id: 'l', position: Position.Left },
  { id: 'r', position: Position.Right },
]
</script>

<template>
  <div class="node" :class="[`kind-${data.kind}`, { highlight: data.highlight, emphasis: data.emphasis, dim: data.dim }]">
    <Handle v-for="h in handles" :id="h.id" :key="h.id" type="source" :position="h.position" class="handle" />
    <div class="label">{{ data.label }}</div>
    <div v-if="data.note" class="note">{{ data.note }}</div>
  </div>
</template>

<style scoped>
.node {
  width: 132px;
  padding: 7px 8px;
  text-align: center;
  background: #fff;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  transition: opacity 0.15s;
}

.label {
  font-weight: 600;
  font-size: 13px;
}

.note {
  font-size: 11px;
  color: var(--imc-muted);
}

.handle {
  opacity: 0;
  pointer-events: none;
}

.kind-world,
.kind-user,
.kind-tenant {
  background: var(--imc-bg);
  border-style: dashed;
}

.kind-master {
  background: #1c2434;
  border-color: #1c2434;
  color: #fff;
}

.kind-master .note {
  color: #c4c7cc;
}

.highlight {
  border-color: var(--imc-accent);
  box-shadow: 0 0 0 3px var(--imc-accent-soft);
}

.emphasis {
  border-color: var(--imc-accent);
  background: var(--imc-accent-soft);
  color: var(--imc-text);
  box-shadow: 0 0 0 3px rgba(47, 111, 237, 0.35);
}

.emphasis .note {
  color: var(--imc-muted);
}

.dim {
  opacity: 0.35;
}
</style>
