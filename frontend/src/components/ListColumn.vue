<script lang="ts">
export interface Row {
  id: number | string
  title: string
  subtitle: string
  tags: { text: string; type: 'primary' | 'success' | 'info' | 'warning' | 'danger' }[]
  done?: boolean
  /** 列表分段时的段名；相邻的行段名相同就归在一段里 */
  section?: string
}
</script>

<script setup lang="ts">
import type { World } from '../api'
import { WORLD_LABEL } from '../labels'

defineProps<{ world: World; rows: Row[]; selected: string | null }>()
defineEmits<{ select: [id: number | string] }>()
</script>

<template>
  <aside class="list panel" :aria-label="`${WORLD_LABEL[world]}列表`">
    <h2 class="panel-title">{{ WORLD_LABEL[world] }} · {{ rows.length }}</h2>
    <template v-for="(r, i) in rows" :key="r.id">
      <h3 v-if="r.section && r.section !== rows[i - 1]?.section" class="section muted">
        {{ r.section }} · {{ rows.filter((x) => x.section === r.section).length }}
      </h3>
      <button
        type="button"
        class="row"
        :class="{ active: String(r.id) === selected, done: r.done }"
        @click="$emit('select', r.id)"
      >
        <span class="title">{{ r.title }}</span>
        <span class="subtitle muted">{{ r.subtitle }}</span>
        <span v-if="r.tags.length" class="tags">
          <el-tag v-for="t in r.tags" :key="t.text" size="small" :type="t.type" effect="plain">{{ t.text }}</el-tag>
        </span>
      </button>
    </template>
  </aside>
</template>

<style scoped>
.list {
  padding: 12px 8px;
  overflow-y: auto;
  min-height: 0;
}

.panel-title {
  padding: 0 8px;
}

.section {
  font-size: 12px;
  font-weight: 600;
  margin: 10px 0 2px;
  padding: 8px 8px 0;
  border-top: 1px solid var(--imc-line);
}

.section:first-of-type {
  margin-top: 0;
  padding-top: 0;
  border-top: 0;
}

.row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
  text-align: left;
  font: inherit;
  color: inherit;
  background: transparent;
  border: 0;
  border-radius: 6px;
  padding: 8px;
  cursor: pointer;
}

.row:hover {
  background: #f2f5fa;
}

.row.active {
  background: var(--imc-accent-soft);
  box-shadow: inset 3px 0 0 var(--imc-accent);
}

.row.done .title {
  color: var(--imc-muted);
}

.title {
  font-weight: 600;
}

.subtitle {
  font-size: 12px;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 3px;
}
</style>
