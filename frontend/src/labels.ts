import type { AnyWorld, Link } from './api'

export const WORLD_LABEL: Record<AnyWorld, string> = {
  kanban: 'Kanban',
  risk: '风险',
  value: '价值',
  lead: '线索',
  tenant: '租户',
  site: '站点',
  device: '设备',
  agent: 'Agent',
}

export const WORLD_PATH: Record<AnyWorld, string> = {
  kanban: '/kanban',
  risk: '/risks',
  value: '/values',
  lead: '/values',
  tenant: '/tenants',
  site: '/sites',
  device: '/devices',
  agent: '/agents',
}

export const CATEGORY_LABEL: Record<string, string> = { security: '安全', availability: '可用性', version: '版本' }
export const LEVEL_LABEL: Record<string, string> = { high: '高', medium: '中', low: '低' }
export const SCOPE_LABEL: Record<string, string> = { point: '点状', pattern: '模式' }
export const CRITICALITY_LABEL: Record<string, string> = { core: '核心', important: '重要', general: '一般' }
export const STATUS_LABEL: Record<string, string> = { open: '待处理', processing: '处理中', done: '已完成' }
export const RESOLUTION_LABEL: Record<string, string> = {
  verified: '已验证',
  adopted: '已采纳',
  dismissed: '不采纳',
  merged: '已并入',
}
export const STEP_LABEL: Record<string, string> = {
  build: '构建',
  sync: '同步',
  observe: '发现',
  evaluate: '评估',
  propose: '提出动作',
  push: '推送',
  merge: '并入',
  start: '接手',
  approve: '审核通过',
  reject: '审核不通过',
  decide: '决定',
  convert: '转化线索',
  shelve: '搁置线索',
  feedback: '记录意见',
  execute: '执行',
  update: '更新事实',
  verify: '复评',
}

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

export const statusTag = (status: string): TagType =>
  status === 'done' ? 'success' : status === 'processing' ? 'primary' : 'info'
export const levelTag = (level: string | null): TagType =>
  level === 'high' ? 'danger' : level === 'medium' ? 'warning' : 'info'
export const categoryTag = (category: string | null): TagType => (category === 'security' ? 'danger' : 'info')

/** 线索在「价值」入口里，路径是 /values/lead-<id> */
export const leadKey = (id: number | string) => `lead-${id}`
export const linkPath = (link: Link) =>
  `${WORLD_PATH[link.world]}/${link.world === 'lead' ? leadKey(link.id) : link.id}`

/** 一份已生成的报告：分析 Agent 页面，地址带报告 id（SPEC 第 9.11 节） */
export const reportLocation = (id: number) => ({
  path: `${WORLD_PATH.agent}/analysis`,
  query: { report: String(id) },
})

/** 一轮回答对应的事态页：那一轮的主体所在的页面，地址带轮号（SPEC 第 9.4 节） */
export const turnLocation = (t: { id: number; world: AnyWorld; subject_id: string | null }) => ({
  path:
    t.world === 'kanban' || t.subject_id === null
      ? WORLD_PATH.kanban
      : linkPath({ world: t.world, id: t.subject_id } as Link),
  query: { turn: String(t.id) },
})

export function shortTime(iso: string | null): string {
  if (!iso) return ''
  // 后端的时间是不带时区的 UTC
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/** 任务卡片上的「租户 · 主体 · 规模」。模式任务的主体就是租户，不重复写。 */
export function whereOf(card: {
  flow: string
  scope: string
  subject_name: string
  tenant_name: string
  site_count: number
  member_count: number
  score?: number | null
  resolution: string | null
}): string {
  const place = card.scope === 'point' ? `${card.tenant_name} · ${card.subject_name}` : card.tenant_name
  if (card.resolution === 'merged') return `${place} · 已并入模式任务`
  const parts = [place]
  if (card.scope === 'pattern') parts.push(`${card.site_count} 个站点`)
  if (card.flow === 'risk') parts.push(`${card.member_count} 台设备`)
  if (card.flow === 'value' && card.score != null) parts.push(`商机得分 ${card.score}`)
  return parts.join(' · ')
}

/** 看板卡片上的一个标签：退回或已并入优先，否则是等级或分级。 */
export function kanbanTag(card: {
  level: string | null
  grade: string | null
  score?: number | null
  rejected: boolean
  resolution: string | null
}): { text: string; type: TagType } | null {
  if (card.rejected) return { text: '已退回', type: 'warning' }
  if (card.resolution === 'merged') return { text: '已并入', type: 'info' }
  if (card.level) return { text: `等级${LEVEL_LABEL[card.level]}`, type: levelTag(card.level) }
  if (card.grade) return { text: card.score != null ? `${card.grade} 级 · ${card.score}` : `${card.grade} 级`, type: 'success' }
  return null
}

/** 任务列表上的标签：范围、类别、等级或分级。 */
export function cardTags(card: {
  scope: string
  category: string | null
  level: string | null
  grade: string | null
  score?: number | null
  rejected: boolean
  resolution: string | null
}): { text: string; type: TagType }[] {
  const tags: { text: string; type: TagType }[] = []
  if (card.rejected) tags.push({ text: '已退回', type: 'warning' })
  if (card.resolution === 'merged') tags.push({ text: '已并入', type: 'info' })
  if (card.scope === 'pattern') tags.push({ text: '模式', type: 'primary' })
  if (card.category) tags.push({ text: CATEGORY_LABEL[card.category], type: categoryTag(card.category) })
  if (card.level) tags.push({ text: `等级${LEVEL_LABEL[card.level]}`, type: levelTag(card.level) })
  if (card.grade) tags.push({ text: card.score != null ? `${card.grade} 级 · ${card.score}` : `${card.grade} 级`, type: 'success' })
  return tags
}
