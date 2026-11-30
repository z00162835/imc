import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, type AnyWorld, type Conversation, type SayResult, type Turn } from '../api'
import { linkPath } from '../labels'
import { leaveTurn, router, viewedTurn } from '../router'
import { useWorkbench } from './workbench'

/** AICO 的对话：每个世界有多条对话，其中一条是当前对话（SPEC 第 9.2、9.4 节）。 */
export const useAico = defineStore('aico', () => {
  const wb = useWorkbench()
  const open = ref(false)
  const world = ref<AnyWorld>('kanban')
  const conversations = ref<Conversation[]>([])
  const turns = ref<Turn[]>([])
  const busy = ref(false)
  const steps = ref<{ id: string; label: string }[]>([])

  const current = computed(() => conversations.value.find((c) => c.is_current) ?? null)

  /** 换到一个世界的当前对话。 */
  async function load(w: AnyWorld) {
    world.value = w
    conversations.value = await api.conversations(w)
    const cur = conversations.value.find((c) => c.is_current)
    turns.value = cur ? await api.turns(cur.id) : []
  }

  async function say(text: string): Promise<SayResult | null> {
    const { world: w, subjectId } = wb.context
    busy.value = true
    steps.value = []
    try {
      // 正在按轮查看时，这一句承接的是正在看的那一轮
      const res = await api.sayStream(w, subjectId, text, viewedTurn(), (step) => {
        steps.value = [...steps.value, step]
      })
      if (res.navigate) {
        // 刚生成的报告要把「查看报告」留在回答下面，先不收起浮层
        if (!res.turn.report_id) open.value = false
        await router.push({
          path: linkPath({ world: res.navigate.world, id: res.navigate.id }),
          query: res.navigate.query,
        })
        await load(res.navigate.world)
        await leaveTurn()
        wb.bump()
        return res
      }
      await load(w)
      // 焦点变了：回到主体的当前焦点，让当前界面按新焦点重绘（Kanban 会清掉本地指标高亮，避免盖住 AICO 筛选）
      if (res.turn.kind === 'focus' || res.turn.kind === 'reset') {
        await leaveTurn()
        wb.bump()
      } else if (res.turn.kind === 'clarify') {
        wb.bump()
      }
      return res
    } finally {
      busy.value = false
    }
  }

  async function newConversation() {
    await api.newConversation(world.value)
    await load(world.value)
    await leaveTurn() // 轮号只在当前对话里有效
    wb.bump()
  }

  async function select(id: number) {
    await api.selectConversation(id)
    await load(world.value)
    await leaveTurn()
    wb.bump()
  }

  async function resetFocus() {
    const { world: w, subjectId } = wb.context
    await api.resetFocus(w, subjectId)
    await load(w)
    await leaveTurn()
    wb.bump()
  }

  return { open, world, conversations, turns, current, busy, steps, load, say, newConversation, select, resetFocus }
})
