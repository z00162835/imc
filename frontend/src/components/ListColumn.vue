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
  /** 所属租户。设备列表用它做外层折叠 */
  tenant?: string
  /** 设备所在站点，做内层折叠 */
  site?: string
  /** 这台设备上未完成的风险条数，收起的段头用来合计 */
  risks?: number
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
import {
  facetChoices,
  filterCatalog,
  filterRows,
  groupDevices,
  historyClick,
  initialDeviceFold,
  revealDevice,
  searchDeviceFold,
  toggleMember,
  type DeviceFold,
  type ViewFacet,
} from '../taskList'

const props = defineProps<{ world: World; rows: Row[]; selected: string | null }>()
defineEmits<{ select: [id: number | string] }>()

const route = useRoute()
const router = useRouter()
// 风险和价值有历史和筛选；租户、站点、设备只有查找
const taskList = computed(() => props.world === 'risk' || props.world === 'value')
const catalog = computed(() => props.world === 'tenant' || props.world === 'site' || props.world === 'device')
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

const view = computed(() => {
  if (taskList.value) return filterRows(props.rows, query.value, historyOpen.value || viewingHistory.value, facet.value)
  if (catalog.value) {
    const rows = filterCatalog(props.rows, query.value)
    return { rows, attention: rows.length, history: 0, historyOpen: false }
  }
  return { rows: props.rows, attention: props.rows.length, history: 0, historyOpen: false }
})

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
const activeRows = computed(() => (taskList.value ? view.value.rows.filter((r) => r.section !== '历史') : view.value.rows))
const placeholder = computed(() => {
  if (props.world === 'tenant') return '搜索租户或客户'
  if (props.world === 'site') return '搜索站点、租户或关键性'
  if (props.world === 'device') return '搜索设备、租户或站点'
  return '搜索标题、租户、主体或标签'
})
const deviceGroups = computed(() => (props.world === 'device' ? groupDevices(activeRows.value) : []))
const fold = ref<DeviceFold>({ tenants: [], sites: [] })
const foldReady = ref(false)

function selectedDevice() {
  return props.rows.find((row) => String(row.id) === props.selected)
}

function syncFold(reason: 'load' | 'query' | 'select') {
  if (props.world !== 'device') return
  const row = selectedDevice()
  if (query.value.trim()) {
    // 点设备不打断搜索时的展开；列表刷新或搜索词变了，命中的站点重新展开
    if (reason === 'select') return
    fold.value = searchDeviceFold(view.value.rows)
    foldReady.value = true
    return
  }
  if (!row?.tenant || !row.site) return
  if (reason === 'query' || !foldReady.value) {
    fold.value = initialDeviceFold(row.tenant, row.site)
    foldReady.value = true
    return
  }
  fold.value = revealDevice(fold.value, row.tenant, row.site)
}

watch(query, () => syncFold('query'))
watch(() => props.selected, () => syncFold('select'))
watch(() => props.rows, () => syncFold('load'))

function toggleTenant(name: string) {
  fold.value = { ...fold.value, tenants: toggleMember(fold.value.tenants, name) }
}

function toggleSite(key: string) {
  fold.value = { ...fold.value, sites: toggleMember(fold.value.sites, key) }
}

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
    <div class="list-head">
      <h2 class="panel-title">{{ WORLD_LABEL[world] }} · {{ view.attention }}</h2>
      <input
        v-if="taskList || catalog"
        v-model="query"
        class="search"
        type="search"
        aria-label="搜索列表"
        autocomplete="off"
        :placeholder="placeholder"
        @input="writeQuery"
      />
      <div v-if="facetFields.length" class="facets">
        <label v-for="f in facetFields" :key="f.key" class="facet">
          {{ f.label }}
          <select :aria-label="f.label" :value="facet[f.key] ?? ''" @change="setFacet(f.key, ($event.target as HTMLSelectElement).value)">
            <option value="">全部</option>
            <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
          </select>
        </label>
      </div>
    </div>
    <div class="list-body">
    <p v-if="(taskList || catalog) && filtering && !view.rows.length" class="muted empty">没有匹配的条目</p>
    <template v-if="world === 'device'">
      <section v-for="t in deviceGroups" :key="t.tenant" class="branch">
        <button type="button" class="fold branch-head" :aria-expanded="fold.tenants.includes(t.tenant)" @click="toggleTenant(t.tenant)">
          <span class="chev" aria-hidden="true">{{ fold.tenants.includes(t.tenant) ? '▾' : '▸' }}</span>
          <span class="branch-name">{{ t.tenant }} · {{ t.count }}</span>
          <span v-if="!fold.tenants.includes(t.tenant) && t.risks" class="risk-mark">{{ t.risks }} 条风险</span>
        </button>
        <template v-if="fold.tenants.includes(t.tenant)">
          <div v-for="s in t.sites" :key="s.key" class="site-block">
            <button type="button" class="fold branch-head site-head" :aria-expanded="fold.sites.includes(s.key)" @click="toggleSite(s.key)">
              <span class="chev" aria-hidden="true">{{ fold.sites.includes(s.key) ? '▾' : '▸' }}</span>
              <span class="branch-name">{{ s.site }} · {{ s.rows.length }}</span>
              <span v-if="!fold.sites.includes(s.key) && s.risks" class="risk-mark">{{ s.risks }} 条风险</span>
            </button>
            <template v-if="fold.sites.includes(s.key)">
              <button
                v-for="r in s.rows"
                :key="r.id"
                type="button"
                class="row nested"
                :class="{ active: String(r.id) === selected, done: r.done }"
                @click="$emit('select', r.id)"
              >
                <span class="title">{{ r.title }}</span>
                <span v-if="r.tags.length" class="tags">
                  <el-tag v-for="tag in r.tags" :key="tag.text" size="small" :type="tag.type" effect="plain">{{ tag.text }}</el-tag>
                </span>
              </button>
            </template>
          </div>
        </template>
      </section>
    </template>
    <template v-else>
    <template v-for="(r, i) in activeRows" :key="r.id">
      <h3 v-if="r.section && r.section !== activeRows[i - 1]?.section" class="section">
        {{ r.section }} · {{ sectionCount(r.section) }}
      </h3>
      <button
        type="button"
        class="row"
        :class="{ active: String(r.id) === selected, done: r.done }"
        @click="$emit('select', r.id)"
      >
        <span class="title">{{ r.title }}</span>
        <span v-if="r.subtitle" class="subtitle muted">{{ r.subtitle }}</span>
        <span v-if="r.tags.length" class="tags">
          <el-tag v-for="t in r.tags" :key="t.text" size="small" :type="t.type" effect="plain">{{ t.text }}</el-tag>
        </span>
      </button>
    </template>
    </template>
    <div v-if="taskList && view.history" ref="historyBlock" class="history">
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
        <span v-if="r.subtitle" class="subtitle muted">{{ r.subtitle }}</span>
        <span v-if="r.tags.length" class="tags">
          <el-tag v-for="t in r.tags" :key="t.text" size="small" :type="t.type" effect="plain">{{ t.text }}</el-tag>
        </span>
      </button>
    </div>
    </div>
  </aside>
</template>

<style scoped>
.list {
  display: flex;
  flex-direction: column;
  padding: 12px 8px;
  overflow: hidden;
  min-height: 0;
}

.list-head {
  flex: none;
}

.list-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.panel-title {
  padding: 0 8px;
}

.section {
  position: sticky;
  top: 0;
  z-index: 1;
  font-size: 12px;
  font-weight: 600;
  margin: 10px 0 2px;
  padding: 8px 8px 4px;
  border-top: 1px solid var(--imc-line);
  background: var(--imc-panel);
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

.branch-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px;
  border-radius: var(--imc-radius);
}

.branch-head:hover {
  background: var(--imc-accent-soft);
}

.site-head {
  padding-left: 22px;
}

.branch-name {
  min-width: 0;
}

.chev {
  width: 12px;
  flex: none;
  color: var(--imc-muted);
}

.risk-mark {
  margin-left: auto;
  flex: none;
  font-size: 12px;
  font-weight: 500;
  color: var(--imc-danger);
}

.row.nested {
  padding-left: 40px;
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
