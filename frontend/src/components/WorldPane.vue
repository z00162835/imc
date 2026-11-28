<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type Link, type Situation, type World } from '../api'
import { linkPath, WORLD_PATH } from '../labels'
import { leaveTurn, viewedTurn } from '../router'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'
import AdvicePanel from './AdvicePanel.vue'
import FocusStrip from './FocusStrip.vue'
import ListColumn, { type Row } from './ListColumn.vue'
import RelatedPanel from './RelatedPanel.vue'
import SubjectPanel from './SubjectPanel.vue'

/** 一个领域语义世界的界面：列表栏、主体信息、相关信息、建议和解释（SPEC 第 8.1 节）。 */
const props = defineProps<{ world: World; loadRows: () => Promise<Row[]> }>()

const wb = useWorkbench()
const aico = useAico()
const route = useRoute()
const router = useRouter()

const rows = ref<Row[]>([])
const situation = ref<Situation | null>(null)
const message = ref('')
let seq = 0

const routeId = () => {
  const raw = route.params.taskId ?? route.params.id
  return typeof raw === 'string' && raw ? raw : null
}

function sameSubject(id: string | null, sit: Situation | null) {
  if (!id || !sit) return false
  const lead = /^lead-(\d+)$/.exec(id)
  if (lead) return sit.subject.type === 'lead' && String(sit.subject.id) === lead[1]
  return sit.world === props.world && String(sit.subject.id) === id
}

async function load() {
  const mine = ++seq
  const id = routeId()
  // 换了主体就先拿掉上一份事态，避免点历史条目时右边还停在原来的任务上
  if (!sameSubject(id, situation.value)) {
    situation.value = null
    message.value = ''
  }
  const lead = id ? /^lead-(\d+)$/.exec(id) : null
  const world: World = lead ? 'lead' : props.world
  const turn = viewedTurn()
  const pending = id
    ? api.situation(world, lead ? lead[1] : id, turn).then(
        (sit) => ({ ok: true as const, sit }),
        (error: unknown) => ({ ok: false as const, error }),
      )
    : null
  try {
    const list = await props.loadRows()
    if (mine !== seq) return
    rows.value = list
    if (!list.length) {
      situation.value = null
      message.value = '这个世界里现在没有条目。'
      wb.setContext(props.world, null, '（无）')
      return
    }
    // 没有指定主体，或指定的主体不在列表里：选中第一项。保留搜索和历史的地址参数
    if (!id || !list.some((r) => String(r.id) === id)) {
      router.replace({ path: `${WORLD_PATH[props.world]}/${list[0].id}`, query: { ...route.query } })
      return
    }
    const result = await pending
    if (mine !== seq || !result) return
    if (!result.ok) {
      // 轮号无效（换了对话、演示重置、不是这个主体的轮）：去掉轮号，回到当前焦点
      if (turn !== null && result.error instanceof ApiError && result.error.status === 404) {
        await leaveTurn()
        return
      }
      throw result.error
    }
    situation.value = result.sit
    message.value = ''
    wb.setContext(world, result.sit.subject.id, result.sit.subject.title, result.sit.suggestions)
  } catch (e) {
    if (mine !== seq) return
    situation.value = null
    message.value = e instanceof ApiError ? e.message : '载入失败'
  }
}

watch(() => [props.world, route.params.taskId, route.params.id, route.query.turn, wb.tick, wb.userId], load, {
  immediate: true,
})

function select(id: number | string) {
  router.push({ path: `${WORLD_PATH[props.world]}/${id}`, query: route.query })
}

/** 操作之后：刷新；操作产生了新的主体（线索转化成任务）时跳过去 */
function changed(to?: Link) {
  wb.bump()
  if (to) router.push(linkPath(to))
}
</script>

<template>
  <div class="pane">
    <ListColumn :world="world" :rows="rows" :selected="routeId()" @select="select" />

    <template v-if="situation">
      <section class="main">
        <FocusStrip
          v-if="situation.focus"
          :focus="situation.focus"
          @reset="aico.resetFocus()"
          @latest="leaveTurn()"
        />
        <SubjectPanel :situation="situation" />
        <RelatedPanel :situation="situation" />
      </section>
      <AdvicePanel :situation="situation" @changed="changed" />
    </template>
    <div v-else class="empty panel muted">{{ message || '正在载入…' }}</div>
  </div>
</template>

<style scoped>
.pane {
  display: grid;
  grid-template-columns: 250px minmax(0, 1fr) 360px;
  gap: 12px;
  height: 100%;
  min-height: 0;
}

.main {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  overflow-y: auto;
}

.empty {
  grid-column: 2 / 4;
  display: grid;
  place-items: center;
}
</style>
