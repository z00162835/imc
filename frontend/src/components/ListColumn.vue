<script lang="ts">
export interface Row {
  id: number | string
  title: string
  subtitle: string
  tags: { text: string; type: 'primary' | 'success' | 'info' | 'warning' | 'danger' }[]
  done?: boolean
  /** 列表分段时的段名；相邻的行段名相同就归在一段里 */
  section?: string
  /** 已并入模式任务而关闭的点状任务，历史段里排在最后 */
  merged?: boolean
  tenant?: string
  category?: string | null
  level?: string | null
  grade?: string | null
}
</script>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { World } from '../api'
import { WORLD_LABEL, WORLD_PATH } from '../labels'
import { facetChoices, filterRows, historyClick, type ViewFacet } from '../taskList'

const props = defineProps<{ world: World; rows: Row[]; selected: string | null }>()
defineEmits<{ select: [id: number | string] }>()

const route = useRoute()
const router = useRouter()
// 风险和价值的列表才分段、折叠历史和搜索；其他世界的列表保持原样
const searchable = computed(() => props.world === 'risk' || props.world === 'value')
const query = ref(typeof route.query.q === 'string' ? route.query.q : '')
const historyOpen = ref(route.query.history === '1')

watch(() => route.query.q, (q) => {
  query.value = typeof q === 'string' ? q : ''
})
watch(() => route.query.history, (h) => {
  historyOpen.value = h === '1'
})

const viewingHistory = computed(() => props.rows.some((r) => String(r.id) === props.selected && r.section === '历史'))
function queryValue(key: string) {
  const value = route.query[key]
  return typeof value === 'string' ? value : ''
}

const facet = computed<ViewFacet>(() => ({
  tenant: queryValue('tenant'),
  category: queryValue('category'),
  level: queryValue('level'),
  grade: queryValue('grade'),
}))

const view = computed(() =>
  searchable.value
    ? filterRows(props.rows, query.value, historyOpen.value || viewingHistory.value, facet.value)
    : { rows: props.rows, attention: props.rows.length, history: 0, historyOpen: false },
)

const filtering = computed(() => Boolean(query.value.trim() || facet.value.tenant || facet.value.category || facet.value.level || facet.value.grade))

function choices(key: 'tenant' | 'category' | 'level' | 'grade') {
  return facetChoices(props.rows.map((r) => r[key]))
}

const facetFields = computed(() => {
  if (props.world === 'risk') return [
    { key: 'tenant' as const, label: '租户', options: choices('tenant') },
    { key: 'category' as const, label: '类别', options: choices('category') },
    { key: 'level' as const, label: '等级', options: choices('level') },
  ]
  if (props.world === 'value') return [
    { key: 'tenant' as const, label: '租户', options: choices('tenant') },
    { key: 'grade' as const, label: '分级', options: choices('grade') },
  ]
  return []
})
const activeRows = computed(() => (searchable.value ? view.value.rows.filter((r) => r.section !== '历史') : view.value.rows))
const historyRows = computed(() => (view.value.historyOpen ? view.value.rows.filter((r) => r.section === '历史') : []))
const historyBlock = ref<HTMLElement | null>(null)
let openedAt = 0

function queryWith(history: boolean) {
  const next: Record<string, string | string[]> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (value !== undefined && value !== null) next[key] = value as string | string[]
  }
  const q = query.value.trim()
  if (q) next.q = q
  else delete next.q
  if (history) next.history = '1'
  else delete next.history
  return next
}

function writeQuery() {
  router.replace({ query: queryWith(historyOpen.value) })
}

function setFacet(key: string, value: string) {
  const next = queryWith(historyOpen.value)
  if (value) next[key] = value
  else delete next[key]
  router.replace({ query: next })
}

function go(id: number | string, history: boolean) {
  router.push({ path: `${WORLD_PATH[props.world]}/${id}`, query: queryWith(history) })
}

function toggleHistory(event: MouseEvent) {
  const action = historyClick(view.value.historyOpen, event.detail, openedAt, performance.now())
  if (action === 'ignore') return
  if (action === 'open') {
    openedAt = performance.now()
    historyOpen.value = true
    const first = view.value.rows.find((r) => r.section === '历史')
    if (first && String(first.id) !== props.selected) go(first.id, true)
    else router.replace({ query: queryWith(true) })
    nextTick(() => historyBlock.value?.scrollIntoView({ block: 'nearest' }))
    return
  }
  historyOpen.value = false
  // 正在看历史里的一条时先回到还要处理的第一条，选中项才不会跟着折叠消失
  const back = props.rows.find((r) => r.section !== '历史')
  if (viewingHistory.value && back) go(back.id, false)
  else router.replace({ query: queryWith(false) })
}

function sectionCount(name: string) {
  return name === '历史' ? view.value.history : view.value.rows.filter((r) => r.section === name).length
}
</script>

<template>
  <aside class="list panel" :aria-label="`${WORLD_LABEL[world]}列表`">
    <h2 class="panel-title">{{ WORLD_LABEL[world] }} · {{ view.attention }}</h2>
    <input
      v-if="searchable"
      v-model="query"
      class="search"
      type="search"
      aria-label="搜索列表"
      placeholder="搜索标题、租户、主体或标签"
      @input="writeQuery"
    />
    <div v-if="searchable" class="facets">
      <label v-for="f in facetFields" :key="f.key" class="facet">
        {{ f.label }}
        <select :aria-label="f.label" :value="facet[f.key] ?? ''" @change="setFacet(f.key, ($event.target as HTMLSelectElement).value)">
          <option value="">全部</option>
          <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
      </label>
    </div>
    <p v-if="searchable && filtering && !view.rows.length" class="muted empty">没有匹配的条目</p>
    <template v-for="(r, i) in activeRows" :key="r.id">
      <h3 v-if="r.section && r.section !== activeRows[i - 1]?.section" class="section muted">
        {{ r.section }} · {{ sectionCount(r.section) }}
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
    <div v-if="searchable && view.history" ref="historyBlock" class="history">
      <h3 class="section muted">
        <button type="button" class="fold" :aria-expanded="view.historyOpen" @click="toggleHistory">
          历史 · {{ view.history }} · {{ view.historyOpen ? '收起' : '展开' }}
        </button>
      </h3>
      <p v-if="view.historyOpen && !historyRows.length" class="muted empty">没有匹配的历史</p>
      <button
        v-for="r in historyRows"
        :key="r.id"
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
    </div>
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

.history .section {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--imc-line);
}

.search {
  width: 100%;
  box-sizing: border-box;
  margin: 0 0 8px;
  padding: 6px 8px;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  font: inherit;
  color: inherit;
}

.search:focus {
  outline: 2px solid var(--imc-accent-soft);
  border-color: var(--imc-accent);
}

.facets {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0 0 8px;
}

.facet {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  color: var(--imc-muted);
}

.facet select {
  flex: 1;
  min-width: 0;
  font: inherit;
  color: inherit;
  background: #fff;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  padding: 3px 4px;
}

.fold {
  display: block;
  width: 100%;
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  color: inherit;
  background: none;
  border: 0;
  padding: 0;
  text-align: left;
  cursor: pointer;
  user-select: none;
}

.empty {
  margin: 4px 8px 8px;
  font-size: 12px;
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
  border-radius: var(--imc-radius);
  padding: 8px;
  cursor: pointer;
}

.row:hover {
  background: var(--imc-accent-soft);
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
