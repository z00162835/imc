<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type AnyWorld, type LogTurn } from '../api'
import { turnLocation } from '../labels'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'

/** 当前用户跨世界的问答记录。只读，不在这里接着问（SPEC 第 8.5 节）。 */
const WORLD_NAME: Record<AnyWorld, string> = {
  kanban: '工作台',
  risk: '风险',
  value: '价值',
  lead: '线索',
  tenant: '租户',
  site: '站点',
  device: '设备',
  agent: 'Agent',
}

const KIND_LABEL: Record<LogTurn['kind'], string> = {
  focus: '看懂',
  answer: '回答',
  clarify: '澄清',
  decline: '不在范围内',
  out_of_scope: '越界',
  unrecognized: '没听懂',
  reset: '恢复默认',
}

const route = useRoute()
const router = useRouter()
const wb = useWorkbench()
const aico = useAico()

const rows = ref<LogTurn[]>([])
const message = ref('正在载入…')
const fault = ref('')
const opening = ref(false)
let seq = 0

const query = ref(typeof route.query.q === 'string' ? route.query.q : '')
const world = ref(typeof route.query.log_world === 'string' ? route.query.log_world : '')

watch(
  () => route.query.q,
  (q) => {
    query.value = typeof q === 'string' ? q : ''
  },
)
watch(
  () => route.query.log_world,
  (value) => {
    world.value = typeof value === 'string' ? value : ''
  },
)

function queryObject() {
  const next: Record<string, string | string[]> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (value !== undefined && value !== null) next[key] = value as string | string[]
  }
  return next
}

function writeQuery() {
  const next = queryObject()
  const q = query.value.trim()
  if (q) next.q = q
  else delete next.q
  if (world.value) next.log_world = world.value
  else delete next.log_world
  router.replace({ query: next })
}

function setWorld(event: Event) {
  world.value = (event.target as HTMLSelectElement).value
  writeQuery()
}

const pickedId = computed(() => {
  const raw = route.query.pick
  return typeof raw === 'string' && raw ? Number(raw) : null
})
const current = computed(() => rows.value.find((t) => t.id === pickedId.value) ?? null)

function pick(t: LogTurn) {
  router.replace({ query: { ...queryObject(), pick: String(t.id) } })
}

function close() {
  const next = queryObject()
  delete next.log
  delete next.q
  delete next.log_world
  delete next.pick
  router.replace({ query: next })
}

async function load() {
  const mine = ++seq
  fault.value = ''
  try {
    const list = await api.journal(query.value.trim(), world.value)
    if (mine !== seq) return
    rows.value = list
    message.value = list.length ? '' : query.value.trim() || world.value ? '没有匹配的条目' : '还没有问答'
  } catch (e) {
    if (mine !== seq) return
    rows.value = []
    message.value = e instanceof ApiError ? e.message : '载入失败'
  }
}

watch(
  () => [route.query.q, route.query.log_world, wb.userId, aico.turns.map((t) => t.id).join(',')],
  load,
  { immediate: true },
)

function when(iso: string) {
  // 后端的时间是不带时区的 UTC
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

async function openPage(t: LogTurn) {
  if (opening.value || t.kind !== 'focus') return
  opening.value = true
  fault.value = ''
  try {
    await api.selectConversation(t.conversation_id)
    await router.push(turnLocation(t))
  } catch (e) {
    fault.value = e instanceof ApiError ? e.message : '打不开这一页'
    opening.value = false
  }
}
</script>

<template>
  <section class="log" aria-label="对话记录">
    <div class="index panel">
      <div class="head">
        <h2>对话记录</h2>
        <button type="button" class="back" @click="close">返回 AICO</button>
      </div>
      <input v-model="query" class="search" type="search" placeholder="搜索问题、回答或主体" @input="writeQuery" />
      <select :value="world" class="scope" aria-label="只看一个世界" @change="setWorld">
        <option value="">全部世界</option>
        <option v-for="(name, key) in WORLD_NAME" :key="key" :value="key">{{ name }}</option>
      </select>
      <p v-if="message" class="muted empty">{{ message }}</p>
      <div v-else class="rows">
        <template v-for="(t, index) in rows" :key="t.id">
          <p v-if="index === 0 || t.conversation_id !== rows[index - 1].conversation_id" class="conv">
            {{ t.conversation_title }}
          </p>
          <button type="button" class="row" :class="{ on: t.id === pickedId }" @click="pick(t)">
            <span class="meta">{{ when(t.created_at) }} · {{ WORLD_NAME[t.world] }} · {{ t.subject_title }}</span>
            <span class="line">{{ t.text }}</span>
            <span class="line reply">{{ t.reply }}</span>
          </button>
        </template>
      </div>
    </div>

    <div class="detail panel">
      <p v-if="fault" class="muted empty">{{ fault }}</p>
      <p v-else-if="pickedId !== null && !current" class="muted empty">这一轮不在当前结果里</p>
      <p v-else-if="!current" class="muted empty">选一轮查看当时的问题和回答</p>
      <template v-else>
        <p class="meta">
          {{ when(current.created_at) }} · {{ WORLD_NAME[current.world] }} · {{ current.subject_title }}
          <span class="kind">{{ KIND_LABEL[current.kind] }}</span>
        </p>
        <h3>{{ current.text }}</h3>
        <p class="answer">{{ current.reply }}</p>
        <p v-if="current.principle" class="extra">
          {{ current.principle }}
          <span class="tag">一般原理</span>
        </p>
        <p v-if="current.concept" class="extra">
          {{ current.concept }}
          <span class="tag">含外部解释</span>
          <a
            v-for="source in current.sources || []"
            :key="source.url"
            class="source"
            :href="source.url"
            target="_blank"
            rel="noreferrer"
          >{{ source.title }}</a>
        </p>
        <details v-if="current.steps && current.steps.length" class="trace">
          <summary>处理过程 · {{ current.steps.length }} 步</summary>
          <p v-for="(step, index) in current.steps" :key="step.id + index" class="muted">{{ step.label }}</p>
        </details>
        <button v-if="current.kind === 'focus'" type="button" class="open" :disabled="opening" @click="openPage(current)">
          打开当时的页面
        </button>
        <p v-if="current.kind === 'focus'" class="muted hint">打开后，这条对话成为该世界的当前对话。</p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.log {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: 12px;
  height: 100%;
  min-height: 0;
}

.index,
.detail {
  min-height: 0;
  overflow: auto;
  padding: 14px 16px 16px;
}

.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

h2 {
  margin: 0;
  font-size: 16px;
}

.back,
.open {
  font: inherit;
  font-size: 13px;
  color: var(--imc-accent);
  background: var(--imc-accent-soft);
  border: 1px solid var(--imc-accent-line);
  border-radius: var(--imc-radius);
  padding: 4px 10px;
  cursor: pointer;
}

.open:disabled {
  opacity: 0.6;
  cursor: default;
}

.search,
.scope {
  box-sizing: border-box;
  width: 100%;
  margin-top: 10px;
  font: inherit;
  font-size: 13px;
  color: var(--imc-text);
  background: var(--imc-panel);
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  padding: 6px 8px;
}

.rows {
  margin-top: 10px;
}

.conv {
  margin: 12px 0 4px;
  font-size: 12px;
  color: var(--imc-muted);
}

.row {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  width: 100%;
  margin: 0 0 6px;
  padding: 8px;
  text-align: left;
  font: inherit;
  color: inherit;
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--imc-radius);
  cursor: pointer;
}

.row.on,
.row:hover {
  background: var(--imc-accent-soft);
  border-color: var(--imc-accent-line);
}

.meta {
  font-size: 12px;
  color: var(--imc-muted);
}

.line {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
}

.line.reply {
  color: var(--imc-muted);
}

.empty {
  margin: 16px 0 0;
}

h3 {
  margin: 10px 0 0;
  font-size: 16px;
  font-weight: 600;
}

.answer,
.extra {
  margin: 10px 0 0;
  line-height: 1.6;
  white-space: pre-wrap;
}

.kind,
.tag {
  margin-left: 6px;
  font-size: 12px;
  color: var(--imc-accent);
}

.source {
  display: inline-block;
  margin-left: 8px;
  font-size: 12px;
}

.trace {
  margin-top: 12px;
  font-size: 13px;
}

.trace p {
  margin: 4px 0 0;
}

.open {
  margin-top: 16px;
}

.hint {
  margin: 6px 0 0;
  font-size: 12px;
}
</style>
