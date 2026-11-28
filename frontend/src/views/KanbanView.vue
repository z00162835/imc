<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type Card, type KanbanData } from '../api'
import { leaveTurn, viewedTurn } from '../router'
import { cardTags, kanbanTag, linkPath, STATUS_LABEL, WORLD_PATH, whereOf } from '../labels'
import { facetChoices, matchesView, type ViewFacet } from '../taskList'
import type { Metric } from '../api'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'

// 用户的工作台：左侧指标卡片，右侧按任务状态分三列（SPEC 第 8.2 节）
const wb = useWorkbench()
const aico = useAico()
const router = useRouter()
const data = ref<KanbanData | null>(null)

const route = useRoute()
const query = ref(typeof route.query.q === 'string' ? route.query.q : '')

watch(() => route.query.q, (q) => {
  query.value = typeof q === 'string' ? q : ''
})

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

function queryWith() {
  const next: Record<string, string | string[]> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (value !== undefined && value !== null) next[key] = value as string | string[]
  }
  const q = query.value.trim()
  if (q) next.q = q
  else delete next.q
  return next
}

function writeQuery() {
  router.replace({ query: queryWith() })
}

function setFacet(key: string, value: string) {
  const next = queryWith()
  if (value) next[key] = value
  else delete next[key]
  router.replace({ query: next })
}

async function load() {
  // 地址带轮号时是按轮查看：按那一轮的筛选高亮（SPEC 第 9.4 节）
  const turn = viewedTurn()
  try {
    data.value = await api.kanban(turn)
  } catch (e) {
    // 轮号无效（换了对话、演示重置）：去掉轮号，回到当前的筛选
    if (turn !== null && e instanceof ApiError && e.status === 404) {
      await leaveTurn()
      return
    }
    throw e
  }
  wb.setContext('kanban', null, '工作台', data.value.suggestions)
}

watch(() => [wb.tick, wb.userId, route.query.turn], load, { immediate: true })

// 正在看的是不是对话里较早的一轮：最近一轮筛选或恢复默认不是它
const olderTurn = computed(() => {
  const turn = viewedTurn()
  if (turn === null || aico.world !== 'kanban') return null
  const last = [...aico.turns].reverse().find((t) => t.kind === 'focus' || t.kind === 'reset')
  return last && last.id !== turn ? (aico.turns.find((t) => t.id === turn) ?? null) : null
})

// 点指标卡片就地高亮它数到的任务卡片。这是界面上的临时状态，不写进对话；生效时盖过 AICO 的筛选
const picked = ref<string | null>(null)
const pickedMetric = computed(() => data.value?.metrics.find((m) => m.key === picked.value && m.item_ids) ?? null)
const emphasis = computed(() =>
  pickedMetric.value
    ? { item_ids: pickedMetric.value.item_ids!, metric_keys: [pickedMetric.value.key] }
    : (data.value?.emphasis ?? null),
)
// AICO 说话或后端数据刷新后取消本地指标高亮。不能只盯 emphasis 的 JSON：
// 再问一次相同筛选时内容不变，watch 不会触发，本地 picked 会一直盖住 AICO 的高亮。
// 从回答点「查看事态」进来（轮号变了）时同样取消。
watch(
  () => [wb.tick, route.query.turn],
  () => {
    picked.value = null
  },
)
const cardClass = (c: Card) => {
  if (!emphasis.value) return ''
  return emphasis.value.item_ids.includes(c.id) ? 'is-emphasis' : 'is-dim'
}

// 价值任务排在待处理列底部。只改高亮时列不滚动，点亮的卡片会停在可视范围外。
const columnsEl = ref<HTMLElement | null>(null)

function revealEmphasis() {
  const root = columnsEl.value
  if (!root) return
  root.querySelectorAll<HTMLElement>('.column').forEach((column) => {
    const cards = [...column.querySelectorAll<HTMLElement>('.card.is-emphasis')]
    if (!cards.length) return
    const view = column.getBoundingClientRect()
    const first = cards[0].getBoundingClientRect()
    const last = cards[cards.length - 1].getBoundingClientRect()
    if (first.top < view.top) {
      column.scrollTop -= view.top - first.top
      return
    }
    if (last.bottom > view.bottom) {
      const overflow = last.bottom - view.bottom
      const room = first.top - view.top
      column.scrollTop += Math.min(overflow, Math.max(0, room))
    }
  })
}

watch(
  () => emphasis.value?.item_ids.join(',') ?? '',
  (ids) => {
    if (ids) nextTick(revealEmphasis)
  },
)
const metricClass = (key: string) => (emphasis.value?.metric_keys.includes(key) ? 'is-emphasis' : '')

// 每张指标卡片都可以点：数任务的就地高亮，其余的进入对应的世界（SPEC 第 8.2 节）
function openMetric(m: Metric) {
  if (m.item_ids) {
    picked.value = picked.value === m.key ? null : m.key
  } else if (m.link) {
    const { world, id } = m.link
    router.push(id === null ? WORLD_PATH[world] : linkPath({ world, id }))
  }
}

// 每张卡片数的是什么（SPEC 第 8.2 节）
const METRIC_NOTE: Record<string, string> = {
  open: '全部任务里待处理的（风险和价值都算）',
  processing: '全部任务里处理中的（风险和价值都算）',
  risks: '未完成的风险任务；下面按等级分成高、中、低，互不重叠',
  high_risks: '未完成的风险任务里等级为高的',
  medium_risks: '未完成的风险任务里等级为中的',
  low_risks: '未完成的风险任务里等级为低的',
  value_ops: '已经推送成任务、还没完成的机会',
  leads: '得分不够、没有推送成任务的机会，留在线索池里等经理转化或搁置',
  tenants: '在管的租户；成立的事态清单在租户页里',
  sites: '在管的站点',
  devices: '在管的设备',
}

function metricTitle(m: Metric) {
  const note = METRIC_NOTE[m.key] ?? m.label
  return `${note}。${m.item_ids ? '点击高亮对应的任务卡片，再点一次取消' : '点击进入'}`
}

// 指标按口径分组显示；细分的指标（高、中、低）排成一行，跟在它的上一级后面
const groups = computed(() => {
  const out: { key: string; label: string; rows: { main: Metric; parts: Metric[] }[] }[] = []
  for (const m of data.value?.metrics ?? []) {
    let g = out.find((x) => x.key === m.group)
    if (!g) out.push((g = { key: m.group, label: m.group_label, rows: [] }))
    const row = m.parent ? g.rows.find((r) => r.main.key === m.parent) : null
    if (row) row.parts.push(m)
    else g.rows.push({ main: m, parts: [] })
  }
  return out
})

const columns = ['open', 'processing', 'done'] as const

const allCards = computed(() => columns.flatMap((status) => data.value?.columns[status] ?? []))
const filtering = computed(() => Boolean(query.value.trim() || facet.value.tenant || facet.value.category || facet.value.level || facet.value.grade))
const facetFields = computed(() => [
  { key: 'tenant' as const, label: '租户', options: facetChoices(allCards.value.map((c) => c.tenant_name)) },
  { key: 'category' as const, label: '类别', options: facetChoices(allCards.value.map((c) => c.category)) },
  { key: 'level' as const, label: '等级', options: facetChoices(allCards.value.map((c) => c.level)) },
  { key: 'grade' as const, label: '分级', options: facetChoices(allCards.value.map((c) => c.grade)) },
])

function shownOf(status: (typeof columns)[number]) {
  return (data.value?.columns[status] ?? []).filter((c) => matchesView({
    title: c.title,
    subtitle: whereOf(c),
    tags: [{ text: c.flow === 'risk' ? '风险' : '价值' }, ...cardTags(c)],
    tenant: c.tenant_name,
    category: c.category,
    level: c.level,
    grade: c.grade,
  }, query.value, facet.value))
}
</script>

<template>
  <div v-if="data" class="kanban">
    <aside class="metrics" aria-label="指标">
      <section v-for="g in groups" :key="g.key" class="group" :aria-label="g.label">
        <h2 class="group-title muted">{{ g.label }}</h2>
        <template v-for="row in g.rows" :key="row.main.key">
          <button
            type="button"
            class="metric panel"
            :class="metricClass(row.main.key)"
            :aria-pressed="row.main.item_ids ? picked === row.main.key : undefined"
            :title="metricTitle(row.main)"
            @click="openMetric(row.main)"
          >
            <span class="muted">{{ row.main.label }}{{ row.main.link ? ' ›' : '' }}</span>
            <strong>{{ row.main.value }}</strong>
          </button>
          <div v-if="row.parts.length" class="parts">
            <button
              v-for="m in row.parts"
              :key="m.key"
              type="button"
              class="metric part panel"
              :class="metricClass(m.key)"
              :aria-pressed="picked === m.key"
              :title="metricTitle(m)"
              @click="openMetric(m)"
            >
              <span class="muted">{{ m.label }}</span>
              <strong>{{ m.value }}</strong>
            </button>
          </div>
        </template>
      </section>
    </aside>

    <section class="board">
      <div class="viewbar">
        <input
          v-model="query"
          class="search"
          type="search"
          aria-label="搜索任务"
          placeholder="搜索标题、租户、主体或标签"
          @input="writeQuery"
        />
        <label v-for="f in facetFields" :key="f.key" class="facet">
          {{ f.label }}
          <select :aria-label="f.label" :value="facet[f.key] ?? ''" @change="setFacet(f.key, ($event.target as HTMLSelectElement).value)">
            <option value="">全部</option>
            <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
          </select>
        </label>
      </div>
      <div v-if="emphasis" class="filter" role="status">
        <el-tag effect="plain">已高亮 {{ emphasis.item_ids.length }} 张</el-tag>
        <span v-if="olderTurn" class="muted">较早一轮</span>
        <span class="filter-actions">
          <el-button v-if="pickedMetric" size="small" @click="picked = null">取消</el-button>
          <template v-else>
            <el-button v-if="olderTurn" size="small" type="primary" plain @click="leaveTurn()">回到最新</el-button>
            <el-button size="small" @click="aico.resetFocus()">恢复默认</el-button>
          </template>
        </span>
      </div>
      <div ref="columnsEl" class="columns">
        <div v-for="status in columns" :key="status" class="column panel" :aria-label="STATUS_LABEL[status]">
          <h2 class="panel-title">{{ STATUS_LABEL[status] }} · {{ shownOf(status).length }}</h2>
          <p v-if="!shownOf(status).length" class="muted">{{ filtering ? '没有匹配的任务' : '没有任务' }}</p>
          <button
            v-for="c in shownOf(status)"
            :key="c.id"
            type="button"
            class="card"
            :class="cardClass(c)"
            @click="router.push(linkPath({ world: c.flow, id: c.id }))"
          >
            <span v-if="kanbanTag(c)" class="tags">
              <el-tag size="small" :type="kanbanTag(c)!.type" effect="plain">{{ kanbanTag(c)!.text }}</el-tag>
            </span>
            <span class="title">{{ c.title }}</span>
            <span class="muted where">{{ whereOf(c) }}</span>
          </button>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.kanban {
  display: grid;
  grid-template-columns: 190px minmax(0, 1fr);
  gap: 12px;
  height: 100%;
  min-height: 0;
}

.metrics {
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
}

.group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.group-title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
}

.parts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.metric.part {
  padding: 6px 8px;
}

.metric.part strong {
  font-size: 16px;
}

.metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 8px 14px;
}

.metric {
  font: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.metric:hover {
  border-color: var(--imc-accent);
}

.metric strong {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}

.board {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.viewbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.search {
  flex: 1 1 220px;
  min-width: 180px;
  padding: 6px 8px;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  font: inherit;
  color: inherit;
  background: #fff;
}

.facet {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--imc-muted);
}

.facet select {
  font: inherit;
  color: inherit;
  background: #fff;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  padding: 4px 6px;
}

.filter {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  background: var(--imc-accent-soft);
  border: 1px solid var(--imc-accent-line);
  border-radius: var(--imc-radius);
  color: var(--imc-accent);
}

.filter-actions {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.columns {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  flex: 1;
  min-height: 0;
}

.column {
  padding: 12px;
  overflow-y: auto;
  background: var(--imc-bg);
}

.card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
  text-align: left;
  font: inherit;
  color: inherit;
  background: #fff;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  padding: 10px 12px;
  margin-bottom: 8px;
  cursor: pointer;
}

.card:hover {
  border-color: var(--imc-accent);
}

.card.is-emphasis {
  background: #fff;
  border-color: var(--imc-accent);
  box-shadow: 0 0 0 3px var(--imc-accent-soft);
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.title {
  font-weight: 600;
}

.where {
  font-size: 12px;
}
</style>
