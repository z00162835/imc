import { createRouter, createWebHistory } from 'vue-router'
import AgentView from './views/AgentView.vue'
import DimensionView from './views/DimensionView.vue'
import KanbanView from './views/KanbanView.vue'
import TaskFlowView from './views/TaskFlowView.vue'

// 七个入口，每个入口是一个领域语义世界（SPEC 第 8 节）
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/kanban' },
    { path: '/kanban', component: KanbanView },
    { path: '/risks/:taskId?', component: TaskFlowView, props: { flow: 'risk' } },
    { path: '/values/:taskId?', component: TaskFlowView, props: { flow: 'value' } },
    { path: '/tenants/:id?', component: DimensionView, props: { dimension: 'tenant' } },
    { path: '/sites/:id?', component: DimensionView, props: { dimension: 'site' } },
    { path: '/devices/:id?', component: DimensionView, props: { dimension: 'device' } },
    { path: '/agents/:id?', component: AgentView },
    { path: '/:rest(.*)*', redirect: '/kanban' },
  ],
})

/** 地址里的轮号：正在按轮查看哪一轮回答下的事态（SPEC 第 9.2、9.4 节）。没有则是主体的当前焦点。 */
export function viewedTurn(): number | null {
  const raw = router.currentRoute.value.query.turn
  const id = typeof raw === 'string' ? Number(raw) : NaN
  return Number.isInteger(id) && id > 0 ? id : null
}

/** 去掉地址里的轮号，回到主体的当前焦点。不留历史记录。 */
export async function leaveTurn() {
  const { path, query } = router.currentRoute.value
  if (query.turn === undefined) return
  const { turn: _turn, ...rest } = query
  await router.replace({ path, query: rest })
}
