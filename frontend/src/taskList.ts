/** 风险和价值列表的分段、历史折叠和搜索（SPEC 第 8.3 节、AC-27）。 */

export interface TaskListRow {
  id: number | string
  title: string
  subtitle: string
  tags: { text: string }[]
  done?: boolean
  section?: string
  merged?: boolean
  /** 所属租户，筛选和搜索都认它 */
  tenant?: string
  category?: string | null
  level?: string | null
  grade?: string | null
}

/** 列表和 Kanban 共用的筛选。空字符串表示这一项不限制。 */
export interface ViewFacet {
  tenant?: string
  category?: string
  level?: string
  grade?: string
}

const FACET_LABEL: Record<string, string> = {
  security: '安全',
  availability: '可用性',
  version: '版本',
  high: '高',
  medium: '中',
  low: '低',
}
const FACET_ORDER = ['security', 'availability', 'version', 'high', 'medium', 'low', 'A', 'B', 'C']

/** 筛选项按固定顺序去重。租户名不在表里，按中文排序排在已知项之后。 */
export function facetChoices(values: Iterable<string | null | undefined>): { value: string; label: string }[] {
  return [...new Set([...values].filter((v): v is string => Boolean(v)))].sort((a, b) => {
    const ia = FACET_ORDER.indexOf(a)
    const ib = FACET_ORDER.indexOf(b)
    if (ia >= 0 || ib >= 0) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)
    return a.localeCompare(b, 'zh-CN')
  }).map((value) => ({ value, label: FACET_LABEL[value] ?? value }))
}

/** 搜索匹配标题、租户、副标题和标签；筛选项各自精确匹配。都不改变原有顺序。 */
function searchableText(row: Pick<TaskListRow, 'title' | 'subtitle' | 'tags' | 'tenant'>, extra = ''): string {
  return [row.title, row.subtitle, row.tenant ?? '', extra, ...row.tags.map((t) => t.text)].join(' ').toLowerCase()
}
export function matchesView(
  row: Pick<TaskListRow, 'title' | 'subtitle' | 'tags' | 'tenant' | 'category' | 'level' | 'grade'>,
  query: string,
  facet: ViewFacet = {},
): boolean {
  const q = query.trim().toLowerCase()
  if (q && !searchableText(row).includes(q)) return false
  if (facet.tenant && row.tenant !== facet.tenant) return false
  if (facet.category && row.category !== facet.category) return false
  if (facet.level && row.level !== facet.level) return false
  if (facet.grade && row.grade !== facet.grade) return false
  return true
}

/** 需要处理在前，线索池居中，历史在最后；历史里已并入的点状任务排在这段末尾。各段内部保持原来的顺序。 */
export function arrangeTasks<T extends TaskListRow>(tasks: T[], leads: T[] = []): T[] {
  const active = tasks.filter((r) => r.section !== '历史')
  const history = tasks.filter((r) => r.section === '历史')
  const historyOrdered = [...history.filter((r) => !r.merged), ...history.filter((r) => r.merged)]
  return [...active, ...leads, ...historyOrdered]
}

export interface DeviceFold {
  tenants: string[]
  sites: string[]
}

export function deviceSiteKey(tenant: string, site: string): string {
  return `${tenant}\u0000${site}`
}

/** 设备列表：按行的出现顺序收成租户、站点两级。台数和风险条数是这一级里面的合计。 */
export function groupDevices<T extends { tenant?: string; site?: string; risks?: number }>(rows: T[]) {
  const tenants: { tenant: string; sites: { site: string; key: string; rows: T[]; risks: number }[] }[] = []
  for (const row of rows) {
    const tenant = row.tenant ?? ''
    const site = row.site ?? ''
    let group = tenants.find((item) => item.tenant === tenant)
    if (!group) {
      group = { tenant, sites: [] }
      tenants.push(group)
    }
    const key = deviceSiteKey(tenant, site)
    let block = group.sites.find((item) => item.key === key)
    if (!block) {
      block = { site, key, rows: [], risks: 0 }
      group.sites.push(block)
    }
    block.rows.push(row)
    block.risks += row.risks ?? 0
  }
  return tenants.map((group) => ({
    ...group,
    count: group.sites.reduce((sum, site) => sum + site.rows.length, 0),
    risks: group.sites.reduce((sum, site) => sum + site.risks, 0),
  }))
}

/** 默认只展开当前设备所在的租户和站点。 */
export function initialDeviceFold(tenant: string, site: string): DeviceFold {
  if (!tenant) return { tenants: [], sites: [] }
  return { tenants: [tenant], sites: [deviceSiteKey(tenant, site)] }
}

/** 点段头：已展开则收起，已收起则展开。 */
export function toggleMember(open: string[], key: string): string[] {
  return open.includes(key) ? open.filter((item) => item !== key) : [...open, key]
}

/** 打开另一台设备时展开它所在的站点，已经展开的站点保持展开。 */
export function revealDevice(fold: DeviceFold, tenant: string, site: string): DeviceFold {
  const key = deviceSiteKey(tenant, site)
  return {
    tenants: fold.tenants.includes(tenant) ? fold.tenants : [...fold.tenants, tenant],
    sites: fold.sites.includes(key) ? fold.sites : [...fold.sites, key],
  }
}

/** 搜索时，结果里的每个站点都展开。 */
export function searchDeviceFold<T extends { tenant?: string; site?: string }>(rows: T[]): DeviceFold {
  const tenants: string[] = []
  const sites: string[] = []
  for (const row of rows) {
    const tenant = row.tenant ?? ''
    const key = deviceSiteKey(tenant, row.site ?? '')
    if (tenant && !tenants.includes(tenant)) tenants.push(tenant)
    if (!sites.includes(key)) sites.push(key)
  }
  return { tenants, sites }
}

/** 租户、站点、设备列表：匹配名称、副标题、租户、段头和标签，保持原顺序。空词不过滤。 */
export function filterCatalog<T extends TaskListRow>(rows: T[], query: string): T[] {
  const q = query.trim().toLowerCase()
  if (!q) return rows
  return rows.filter((row) => searchableText(row, row.section ?? '').includes(q))
}

export function filterRows<T extends TaskListRow>(rows: T[], query: string, historyOpen: boolean, facet: ViewFacet = {}) {
  const attention = rows.filter((r) => r.section === '需要处理').length
  const history = rows.filter((r) => r.section === '历史').length
  const hit = (r: TaskListRow) => matchesView(r, query, facet)
  const matched = rows.filter(hit)
  // 搜索词本身命中了历史时才自动展开；没有搜索词时按用户是否展开历史
  const narrowed = query.trim() !== '' || Boolean(facet.tenant || facet.category || facet.level || facet.grade)
  const open = historyOpen || (narrowed && matched.some((r) => r.section === '历史'))
  return {
    rows: matched.filter((r) => r.section !== '历史' || open),
    attention,
    history,
    historyOpen: open && history > 0,
  }
}

export type HistoryAction = 'open' | 'close' | 'ignore'

/** 点历史标题。连点的第二下，或刚展开的半秒内再点一次，都不收起。 */
export function historyClick(open: boolean, clickDetail: number, openedAt = 0, now = 0): HistoryAction {
  if (clickDetail > 1) return 'ignore'
  if (open && openedAt > 0 && now - openedAt < 500) return 'ignore'
  return open ? 'close' : 'open'
}
