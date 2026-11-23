<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type Card, type KanbanData } from '../api'
import { leaveTurn, viewedTurn } from '../router'
import { cardTags, linkPath, STATUS_LABEL, WORLD_PATH, whereOf } from '../labels'
import type { Metric } from '../api'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'

// 用户的工作台：左侧指标卡片，右侧按任务状态分三列（SPEC 第 8.2 节）
const wb = useWorkbench()
const aico = useAico()
const router = useRouter()
const data = ref<KanbanData | null>(null)

const route = useRoute()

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

function metricTitle(m: Metric) {
  if (m.item_ids) return '点击高亮对应的任务卡片，再点一次取消'
  if (m.key === 'findings') return '还成立的证据条数；点进租户查看清单'
  return '点击进入'
}

const columns = ['open', 'processing', 'done'] as const
</script>

<template>
  <div v-if="data" class="kanban">
    <aside class="metrics" aria-label="指标">
      <button
        v-for="m in data.metrics"
        :key="m.key"
        type="button"
        class="metric panel"
        :class="metricClass(m.key)"
        :aria-pressed="m.item_ids ? picked === m.key : undefined"
        :title="metricTitle(m)"
        @click="openMetric(m)"
      >
        <span class="muted">{{ m.label }}{{ m.link ? ' ›' : '' }}</span>
        <strong>{{ m.value }}</strong>
      </button>
    </aside>

    <section class="board">
      <div v-if="emphasis" class="filter" role="status">
        <template v-if="pickedMetric">
          <span>已高亮「{{ pickedMetric.label }}」的 {{ emphasis.item_ids.length }} 张任务卡片，其余变淡。</span>
          <el-button size="small" @click="picked = null">取消</el-button>
        </template>
        <template v-else>
          <span>
            AICO 已高亮 {{ emphasis.item_ids.length }} 张任务卡片，其余变淡。
            <template v-if="olderTurn">这是较早一轮「{{ olderTurn.text }}」的筛选，不是最新一轮。</template>
          </span>
          <el-button v-if="olderTurn" size="small" type="primary" plain @click="leaveTurn()">回到最新</el-button>
          <el-button size="small" @click="aico.resetFocus()">恢复默认</el-button>
        </template>
      </div>
      <div class="columns">
        <div v-for="status in columns" :key="status" class="column panel" :aria-label="STATUS_LABEL[status]">
          <h2 class="panel-title">{{ STATUS_LABEL[status] }} · {{ data.columns[status].length }}</h2>
          <p v-if="!data.columns[status].length" class="muted">没有任务</p>
          <button
            v-for="c in data.columns[status]"
            :key="c.id"
            type="button"
            class="card"
            :class="cardClass(c)"
            @click="router.push(linkPath({ world: c.flow, id: c.id }))"
          >
            <span class="tags">
              <el-tag size="small" :type="c.flow === 'risk' ? 'warning' : 'success'">
                {{ c.flow === 'risk' ? '风险' : '价值' }}
              </el-tag>
              <el-tag v-for="t in cardTags(c)" :key="t.text" size="small" :type="t.type" effect="plain">
                {{ t.text }}
              </el-tag>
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
  gap: 8px;
  overflow-y: auto;
}

.metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 12px 14px;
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
  font-size: 24px;
  font-variant-numeric: tabular-nums;
}

.board {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.filter {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: var(--imc-accent-soft);
  border: 1px solid #c6d8fb;
  border-radius: 8px;
  color: #1d3f8f;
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
  background: #eef1f6;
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
  border-radius: 8px;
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
