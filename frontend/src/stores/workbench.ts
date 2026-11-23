import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, setApiUser, type AnyWorld, type UserInfo } from '../api'

const USER_KEY = 'imc.user'

/** 工作台的全局状态：当前身份、当前世界和主体、以及让各界面重新取数的刷新信号。 */
export const useWorkbench = defineStore('workbench', () => {
  const users = ref<UserInfo[]>([])
  const userId = ref<number | null>(null)
  const ready = ref(false)
  /** 任何会改变后端数据的操作之后加一，界面据此重新取数。 */
  const tick = ref(0)
  const context = ref<{ world: AnyWorld; subjectId: number | string | null; title: string; suggestions: string[] }>({
    world: 'kanban',
    subjectId: null,
    title: '工作台',
    suggestions: [],
  })
  /** AICO 对话接的模型名；没有接模型时为空，对话走确定性路径 */
  const aicoModel = ref<string | null>(null)

  const user = computed(() => users.value.find((u) => u.id === userId.value) ?? null)
  const isManager = computed(() => user.value?.role === 'manager')

  async function init() {
    const boot = await api.bootstrap()
    users.value = boot.users
    aicoModel.value = boot.aico_model
    const saved = Number(localStorage.getItem(USER_KEY))
    userId.value = boot.users.some((u) => u.id === saved) ? saved : boot.default_user_id
    setApiUser(userId.value)
    ready.value = true
  }

  function setUser(id: number) {
    userId.value = id
    setApiUser(id)
    localStorage.setItem(USER_KEY, String(id))
    tick.value++
  }

  function bump() {
    tick.value++
  }

  function setContext(world: AnyWorld, subjectId: number | string | null, title: string, suggestions: string[] = []) {
    context.value = { world, subjectId, title, suggestions }
  }

  return { users, userId, user, isManager, aicoModel, ready, tick, context, init, setUser, bump, setContext }
})
