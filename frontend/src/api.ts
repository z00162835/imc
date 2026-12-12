// 后端接口（SPEC 第 11 节）的类型和调用。界面没有自己的数据，全部来自这里。

/** lead 是线索池里的一条线索：在「价值」入口里，但主体不是任务 */
export type World = 'risk' | 'value' | 'lead' | 'tenant' | 'site' | 'device' | 'agent'
export type AnyWorld = World | 'kanban'

export interface UserInfo {
  id: number
  name: string
  title: string
  /** engineer | manager：经理另外负责线索池 */
  role: 'engineer' | 'manager'
  org_name: string
}

export interface Card {
  id: number
  flow: 'risk' | 'value'
  /** point：主体是站点；pattern：主体是租户 */
  scope: 'point' | 'pattern'
  category: string | null
  level: string | null
  /** 价值任务的分级 */
  grade: string | null
  /** 风险任务是成员里最高的风险分，价值任务是商机得分 */
  score: number | null
  title: string
  subject_type: 'site' | 'tenant'
  subject_name: string
  /** 任务所属租户。点状任务的主体是站点，租户名另外给出 */
  tenant_name: string
  site_count: number
  member_count: number
  pending_sites: number
  status: 'open' | 'processing' | 'done'
  resolution: string | null
  merged_into: number | null
  rejected: boolean
}

/** 一个模拟事件的结果：新推送的任务、并入了新事态的已有任务、并入模式任务后关闭的点状任务、只列为线索的机会数 */
export interface EventResult {
  new_tasks: Card[]
  merged_tasks: Card[]
  absorbed_tasks: Card[]
  leads: number
}

export interface Metric {
  key: string
  label: string
  value: number
  /** 指标按口径分组：任务进度、风险、价值、在管范围；同组相邻 */
  group: 'progress' | 'risk' | 'value' | 'scope'
  group_label: string
  /** 不为空时是另一张指标的细分（高、中、低是未完成风险的细分） */
  parent: string | null
  /** 数任务的指标：它数到的任务卡片，点击后就地高亮 */
  item_ids: number[] | null
  /** 不在看板上的指标：点击后进入的世界；id 为空是进入该入口的第一项 */
  link: { world: World; id: number | string | null } | null
}

export interface KanbanData {
  metrics: Metric[]
  columns: Record<'open' | 'processing' | 'done', Card[]>
  emphasis: { item_ids: number[]; metric_keys: string[] } | null
  /** 可以直接点的建议问题 */
  suggestions: string[]
}

export interface ObjectRow {
  id: number
  type: string
  name: string
  parent_name: string
  /** 设备所属租户；站点的上级已经是租户，租户没有这一项 */
  tenant_name?: string
  /** 站点的关键性：core | important | general；其他对象为空 */
  criticality: string | null
  open_risks: number
  open_values: number
  leads: number
}

/** 线索池里的一项：没有推送成任务的机会 */
export interface LeadRow {
  id: number
  title: string
  site_id: number
  site_name: string
  tenant_name: string
  score: number
  grade: string
}

/** 线索事态里的线索块：allowed_ops 只有经理有 */
export interface LeadBlock {
  id: number
  site_id: number
  site_name: string
  score: number
  grade: string
  found_by: string
  evaluated_by: string
  allowed_ops: string[]
}

export interface AgentRow {
  id: string
  name: string
  layer: string
  layer_label: string
  description: string
  tools: string[]
}

export interface Link {
  world: World
  id: number | string
}

export interface Fact {
  key: string
  label: string
  value: string
}

export interface GraphNode {
  id: string
  label: string
  kind: string
  role?: string
  highlight: boolean
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  label: string
  status: string
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface TimelineEvent {
  id: number
  actor_type: 'agent' | 'user'
  actor_name: string
  step: string
  summary: string
  created_at: string
}

/** 任务里的一个成员事态 */
export interface Member {
  id: number
  name: string
  link: Link
  summary: string
  rating: string
  status: 'active' | 'resolved' | 'decided'
  status_label: string
  level: string | null
  score: number | null
}

/** 一个站点的成员是一批；批次是否完成由成员是否还成立算出 */
export interface Batch {
  site_id: number
  site_name: string
  criticality: string
  criticality_label: string
  stage: number
  pending: boolean
  /** 建议顺序里的下一批 */
  suggested: boolean
  members: Member[]
}

export interface TaskBlock {
  id: number
  flow: 'risk' | 'value'
  scope: 'point' | 'pattern'
  category: string | null
  level: string | null
  score: number | null
  grade: string | null
  merged_into: Link | null
  batches: Batch[]
  title: string
  goal: string
  status: 'open' | 'processing' | 'done'
  resolution: string | null
  found_by: string
  evaluated_by: string
  reject_count: number
  last_reject_reason: string | null
  note: string | null
  proposed_action: { label: string; disruptive: boolean } | null
  timeline: TimelineEvent[]
  allowed_ops: string[]
}

export interface Emphasis {
  fact_keys: string[]
  node_ids: string[]
  edge_ids: string[]
  item_ids: string[]
}

export interface RelatedItem {
  id: string
  label: string
  detail: string
  link: Link | null
  /** 分析 Agent 的一份已生成报告 */
  report_id?: number
}

export interface Situation {
  world: World
  subject: { type: string; id: number | string; title: string; summary: string; facts: Fact[]; graph: Graph | null }
  task: TaskBlock | null
  lead: LeadBlock | null
  focus: {
    conversation_id: number
    turn_id: number
    text: string
    /** 当时那一轮的回答 */
    reply: string
    /** 按当前事实的回答：材料没变时是当时的回答，变了就是重算出来的 */
    answer: string
    /** 留下的一般原理。事实变化后仍是当时的那一句 */
    principle?: string
    /** 留下的概念句。事实变化后仍是当时的那一句 */
    concept?: string
    sources?: { title: string; url: string }[]
    /** 这一轮之后事实变了 */
    changed: boolean
    /** 这一轮是不是主体的当前焦点；按轮查看旧的一轮时为假 */
    latest: boolean
    intent: string
  } | null
  emphasis: Emphasis | null
  related: { group: string; items: RelatedItem[] }[]
  advice: Advice
  /** 有焦点时，主体默认的说明和建议；界面上可以切回原文、展开完整的处置说明 */
  default: { summary: string; advice: Advice } | null
  /** 可以直接点的建议问题；问过的类型不再出现 */
  suggestions: string[]
}

export interface Advice {
  summary: string
  explanation: string
  steps: { text: string; link: Link | null }[]
}

export interface Conversation {
  id: number
  world: AnyWorld
  title: string
  /** opening：开场那句；default：按当前焦点重算；model：模型总结且仍对得上材料 */
  title_from?: 'opening' | 'default' | 'model'
  is_current: boolean
  turn_count: number
  created_at: string
  last_turn_at: string | null
}

export interface Turn {
  id: number
  conversation_id: number
  world: AnyWorld
  subject_type: string
  subject_id: string | null
  subject_title: string
  text: string
  reply: string
  /** 默认技能写下的一般原理。没有时为空 */
  principle?: string
  /** 模型根据外网摘录写成的概念句。没有或被丢掉时为空 */
  concept?: string
  /** 概念句留下时的摘录标题和链接，不含摘录正文 */
  sources?: { title: string; url: string }[]
  kind: 'focus' | 'answer' | 'out_of_scope' | 'decline' | 'clarify' | 'unrecognized' | 'reset'
  /** 澄清轮和拒答轮的候选原文。其他轮为空数组 */
  candidates?: { text: string; intent: string }[]
  /** 这一轮做过的步骤，固定说法 */
  steps?: { id: string; label: string }[]
  /** 这一轮的理解和措辞各走的哪条路径：llm、rule（规则匹配）、template（模板文字） */
  via: { understand: 'llm' | 'rule'; compose: 'llm' | 'template' } | null
  /** 这一轮生成的报告。没有时为空 */
  report_id?: number | null
  created_at: string
}

/** 跨世界对话记录里的一轮，比对话轮多对话标题 */
export interface LogTurn extends Turn {
  conversation_title: string
}

export interface SayResult {
  conversation: Conversation
  turn: Turn
  situation?: Situation
  emphasis?: KanbanData['emphasis']
  /** 唯一命中已有对象时，打开那个世界的页面 */
  navigate?: {
    world: World
    id: number | string
    conversation_id?: number
    query?: Record<string, string>
  } | null
}

export interface DemoEvent {
  id: string
  name: string
  flow: 'risk' | 'value'
  available: boolean
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}

let userId: number | null = null

export function setApiUser(id: number | null) {
  userId = id
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (userId !== null) headers['X-User-Id'] = String(userId)
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') detail = data.detail
    } catch {
      // 响应体不是 JSON 时保留状态文本
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

const get = <T>(path: string) => request<T>('GET', path)
const post = <T>(path: string, body: unknown = {}) => request<T>('POST', path, body)

async function fileBlob(path: string): Promise<Blob> {
  const headers: Record<string, string> = {}
  if (userId !== null) headers['X-User-Id'] = String(userId)
  const res = await fetch(`/api${path}`, { headers })
  if (!res.ok) throw new ApiError(res.status, '下载失败')
  return res.blob()
}

export const api = {
  bootstrap: () => get<{ users: UserInfo[]; default_user_id: number; aico_model: string | null }>('/bootstrap'),
  // turnId：按轮查看，按那一轮的筛选高亮
  kanban: (turnId: number | null = null) => get<KanbanData>(turnId === null ? '/kanban' : `/kanban?turn_id=${turnId}`),
  tasks: (flow: 'risk' | 'value') => get<Card[]>(`/tasks?flow=${flow}`),
  leads: () => get<LeadRow[]>('/leads'),
  convertLead: (id: number) => post<Situation>(`/leads/${id}/convert`),
  shelveLead: (id: number) => post<{ ok: boolean }>(`/leads/${id}/shelve`),
  objects: (type: 'tenant' | 'site' | 'device') => get<ObjectRow[]>(`/objects?type=${type}`),
  agents: () => get<AgentRow[]>('/agents'),
  // turnId：按轮查看，返回那一轮回答下的事态
  situation: (
    world: World,
    id: number | string,
    turnId: number | null = null,
    report: { type?: string; subject?: string } = {},
  ) => {
    const params = new URLSearchParams({ world, id: String(id) })
    if (turnId !== null) params.set('turn_id', String(turnId))
    if (report.type) params.set('report_type', report.type)
    if (report.subject) params.set('report_subject', report.subject)
    return get<Situation>(`/situations?${params}`)
  },

  slashSkills: () => get<{ id: string; description: string }[]>('/aico/skills'),
  conversations: (world: AnyWorld) => get<Conversation[]>(`/aico/conversations?world=${world}`),
  newConversation: (world: AnyWorld) => post<Conversation>('/aico/conversations', { world }),
  selectConversation: (id: number) => post<Conversation>(`/aico/conversations/${id}/select`),
  turns: (id: number) => get<Turn[]>(`/aico/conversations/${id}/turns`),
  journal: (q = '', world = '') => {
    const params = new URLSearchParams()
    if (q) params.set('q', q)
    if (world) params.set('world', world)
    const qs = params.toString()
    return get<LogTurn[]>(`/aico/log${qs ? `?${qs}` : ''}`)
  },
  // turnId：在按轮查看的页面上追问，承接正在看的那一轮
  say: (world: AnyWorld, subjectId: number | string | null, text: string, turnId: number | null = null) =>
    post<SayResult>('/aico', { world, subject_id: subjectId, text, turn_id: turnId }),
  sayStream: async (
    world: AnyWorld,
    subjectId: number | string | null,
    text: string,
    turnId: number | null,
    onStep: (step: { id: string; label: string }) => void,
  ): Promise<SayResult> => {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' }
    if (userId !== null) headers['X-User-Id'] = String(userId)
    const res = await fetch('/api/aico/stream', {
      method: 'POST',
      headers,
      body: JSON.stringify({ world, subject_id: subjectId, text, turn_id: turnId }),
    })
    if (!res.ok || !res.body) {
      let detail = res.statusText
      try {
        const data = await res.json()
        if (typeof data.detail === 'string') detail = data.detail
      } catch {
        // 流还没开始就失败时，响应体可能不是 JSON
      }
      throw new ApiError(res.status, detail)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    let result: SayResult | null = null
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      const lines = buf.split('\n')
      buf = lines.pop() ?? ''
      for (const line of lines) {
        if (!line.trim()) continue
        const item = JSON.parse(line) as {
          event: string
          step?: { id: string; label: string }
          result?: SayResult
          status?: number
          message?: string
        }
        if (item.event === 'step' && item.step) onStep(item.step)
        else if (item.event === 'done' && item.result) result = item.result
        else if (item.event === 'error') throw new ApiError(item.status ?? 500, item.message || '回答失败')
      }
    }
    if (!result) throw new ApiError(500, '没有收到回答')
    return result
  },
  resetFocus: (world: AnyWorld, subjectId: number | string | null) =>
    post<{ situation?: Situation; emphasis?: null }>('/aico/reset', { world, subject_id: subjectId }),

  start: (id: number) => post<Situation>(`/tasks/${id}/start`),
  approve: (id: number, note: string, siteIds: number[] | null) =>
    post<Situation>(`/tasks/${id}/approve`, siteIds ? { note, site_ids: siteIds } : { note }),
  reject: (id: number, reason: string) => post<Situation>(`/tasks/${id}/reject`, { reason }),
  decide: (id: number, decision: 'adopt' | 'dismiss', note: string) =>
    post<Situation>(`/tasks/${id}/decide`, { decision, note }),

  demoEvents: () => get<DemoEvent[]>('/demo/events'),
  triggerEvent: (id: string) => post<EventResult>(`/demo/events/${id}`),
  demoReset: () => post<{ ok: boolean }>('/demo/reset'),

  defaultReportTemplate: () => get<ReportTemplate>('/agents/analysis/template'),
  reportTemplate: (tenantId: number) => get<ReportTemplate>(`/agents/analysis/templates/${tenantId}`),
  saveReportTemplate: (tenantId: number, body: ReportTemplate) =>
    request<ReportTemplate>('PUT', `/agents/analysis/templates/${tenantId}`, body),
  reports: (subjectType = '', subjectId = '') => {
    const params = new URLSearchParams()
    if (subjectType) params.set('subject_type', subjectType)
    if (subjectId) params.set('subject_id', subjectId)
    const qs = params.toString()
    return get<ReportRow[]>(`/agents/analysis/reports${qs ? `?${qs}` : ''}`)
  },
  composeReport: (subjectType: string, subjectId: number) =>
    post<ReportRow>('/agents/analysis/reports', { subject_type: subjectType, subject_id: subjectId }),
  reportFile: (id: number) => fileBlob(`/agents/analysis/reports/${id}/file`),
  reportSchedules: () => get<ReportSchedule[]>('/agents/analysis/schedules'),
  createReportSchedule: (body: {
    subject_type: string
    subject_id: number
    cadence: string
    hour: number
    weekday?: number | null
  }) => post<ReportSchedule>('/agents/analysis/schedules', body),
  pauseReportSchedule: (id: number) => post<ReportSchedule>(`/agents/analysis/schedules/${id}/pause`),
  resumeReportSchedule: (id: number) => post<ReportSchedule>(`/agents/analysis/schedules/${id}/resume`),
}

export interface ReportSection {
  title: string
  fields: string[]
}

export interface ReportTemplate {
  tenant: ReportSection[]
  site: ReportSection[]
  device: ReportSection[]
}

export interface ReportRow {
  id: number
  subject_type: string
  subject_id: number
  subject_name: string
  tenant_name: string
  trigger: string
  trigger_label: string
  filename: string
  created_at: string
}

export interface ReportSchedule {
  id: number
  subject_type: string
  subject_id: number
  cadence: string
  hour: number
  weekday: number | null
  enabled: boolean
  next_run_at: string
  last_run_at: string | null
  last_report_id: number | null
}
