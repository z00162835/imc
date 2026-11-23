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

async function load() {
  const mine = ++seq
  try {
    const list = await props.loadRows()
    if (mine !== seq) return
    rows.value = list
    const id = routeId()
    if (!list.length) {
      situation.value = null
      message.value = '这个世界里现在没有条目。'
      wb.setContext(props.world, null, '（无）')
      return
    }
    // 没有指定主体，或指定的主体不在列表里：选中第一项
    if (!id || !list.some((r) => String(r.id) === id)) {
      router.replace(`${WORLD_PATH[props.world]}/${list[0].id}`)
      return
    }
    // 「价值」入口里的线索：主体是线索，不是任务
    const lead = /^lead-(\d+)$/.exec(id)
    const world: World = lead ? 'lead' : props.world
    // 地址带轮号时是按轮查看：那一轮回答下的事态（SPEC 第 9.4 节）
    const turn = viewedTurn()
    let sit: Situation
    try {
      sit = await api.situation(world, lead ? lead[1] : id, turn)
    } catch (e) {
      // 轮号无效（换了对话、演示重置、不是这个主体的轮）：去掉轮号，回到当前焦点
      if (turn !== null && e instanceof ApiError && e.status === 404) {
        if (mine === seq) await leaveTurn()
        return
      }
      throw e
    }
    if (mine !== seq) return
    situation.value = sit
    message.value = ''
    wb.setContext(world, sit.subject.id, sit.subject.title, sit.suggestions)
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
  router.push(`${WORLD_PATH[props.world]}/${id}`)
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
