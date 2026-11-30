import assert from 'node:assert/strict'
import test from 'node:test'
import {
  arrangeTasks,
  facetChoices,
  filterCatalog,
  filterRows,
  groupDevices,
  historyClick,
  initialDeviceFold,
  revealDevice,
  searchDeviceFold,
  toggleMember,
  type TaskListRow,
} from './src/taskList.ts'

function row(partial: Partial<TaskListRow> & Pick<TaskListRow, 'id' | 'title'>): TaskListRow {
  return { subtitle: '', tags: [], done: false, section: '需要处理', merged: false, ...partial }
}

const tasks: TaskListRow[] = [
  row({ id: 1, title: '管理面暴露在公网', subtitle: '集团总部', tags: [{ text: '安全' }] }),
  row({ id: 2, title: '上联冗余失效', subtitle: '集团总部', tags: [{ text: '可用性' }] }),
  row({ id: 3, title: '固件低于基线', tags: [{ text: '版本' }] }),
  row({ id: 4, title: '使用出厂默认口令', done: true, section: '历史', subtitle: '南京站点 · 已并入模式任务', tags: [{ text: '已并入' }], merged: true }),
  row({ id: 5, title: 'Wi-Fi 6 改造机会', done: true, section: '历史', subtitle: '集团总部', tags: [{ text: '已完成' }] }),
]

test('需要处理在前，历史里已并入的排在最后，默认不显示历史', () => {
  const arranged = arrangeTasks(tasks)
  assert.deepEqual(arranged.map((r) => r.id), [1, 2, 3, 5, 4])
  const shown = filterRows(arranged, '', false)
  assert.deepEqual(shown.rows.map((r) => r.id), [1, 2, 3])
  assert.equal(shown.attention, 3)
  assert.equal(shown.history, 2)
  assert.equal(shown.historyOpen, false)
})

test('价值列表的顺序是需要处理、线索池、历史', () => {
  const leads = [row({ id: 'lead-1', title: 'Wi-Fi 6 改造机会', section: '线索池', subtitle: '广州站点' })]
  const arranged = arrangeTasks(tasks, leads)
  assert.deepEqual(
    arranged.map((r) => r.section),
    ['需要处理', '需要处理', '需要处理', '线索池', '历史', '历史'],
  )
})

test('搜索命中历史时展开历史，并且只显示命中', () => {
  const arranged = arrangeTasks(tasks)
  const hit = filterRows(arranged, '上联', false)
  assert.deepEqual(hit.rows.map((r) => r.id), [2])
  assert.equal(hit.historyOpen, false)

  const inHistory = filterRows(arranged, '已并入', false)
  assert.deepEqual(inHistory.rows.map((r) => r.id), [4])
  assert.equal(inHistory.historyOpen, true)

  assert.deepEqual(filterRows(arranged, '没有这几个字', false).rows, [])
  assert.deepEqual(filterRows(arranged, '  ', false).rows.map((r) => r.id), [1, 2, 3])
})

test('搜索没有命中历史时，展开后不列出历史条目，但历史段仍算打开', () => {
  const opened = filterRows(arrangeTasks(tasks), '管理面', true)
  assert.deepEqual(opened.rows.map((r) => r.id), [1])
  assert.equal(opened.historyOpen, true)
  assert.equal(opened.history, 2)
})

test('筛租户保留原来的先后，搜索租户名，分级能筛到线索', () => {
  const mixed = [
    row({ id: 1, title: '管理面暴露在公网', subtitle: 'BIT公司 · 集团总部 · 1 台设备', tenant: 'BIT公司', category: 'security', level: 'high' }),
    row({ id: 2, title: '管理面暴露在公网', subtitle: 'Joy公司 · 深圳海岸城店 · 1 台设备', tenant: 'Joy公司', category: 'security', level: 'high' }),
    row({ id: 3, title: '固件低于基线', subtitle: 'Joy公司 · 3 个站点 · 3 台设备', tenant: 'Joy公司', category: 'version', level: 'medium' }),
    row({ id: 'lead-1', title: 'Wi-Fi 6 改造机会', section: '线索池', subtitle: 'Joy公司 · 杭州湖滨社区店 · 商机得分 2.8', tenant: 'Joy公司', grade: 'C' }),
    row({ id: 4, title: '上联冗余失效', section: '历史', subtitle: 'BIT公司 · 集团总部 · 已并入模式任务', tenant: 'BIT公司', category: 'availability', level: 'high' }),
  ]
  assert.deepEqual(filterRows(mixed, '', false, { tenant: 'Joy公司' }).rows.map((r) => r.id), [2, 3, 'lead-1'])
  assert.deepEqual(filterRows(mixed, 'Joy', false).rows.map((r) => r.id), [2, 3, 'lead-1'])
  assert.deepEqual(filterRows(mixed, '', false, { grade: 'C' }).rows.map((r) => r.id), ['lead-1'])
  assert.deepEqual(filterRows(mixed, '', false, { category: 'security' }).rows.map((r) => r.id), [1, 2])
  const opened = filterRows(mixed, '', false, { tenant: 'BIT公司' })
  assert.deepEqual(opened.rows.map((r) => r.id), [1, 4])
  assert.equal(opened.historyOpen, true)
  assert.deepEqual(facetChoices(['version', 'security', 'Joy公司', 'BIT公司']).map((o) => o.label), ['安全', '版本', 'BIT公司', 'Joy公司'])
})

test('租户、站点和设备按名称、位置和标签查找，顺序不变', () => {
  const catalog: TaskListRow[] = [
    row({ id: 1, title: 'BIT公司', subtitle: 'BIT公司', section: undefined, tenant: 'BIT公司' }),
    row({ id: 2, title: '集团总部', subtitle: 'BIT公司', tags: [{ text: '核心站点' }], tenant: 'BIT公司' }),
    row({ id: 3, title: 'JOY-SZ-FW', subtitle: '', section: 'Joy公司 · 深圳海岸城店', tenant: 'Joy公司' }),
    row({ id: 4, title: 'FW-EDGE-01', subtitle: '', section: 'BIT公司 · 集团总部', tenant: 'BIT公司' }),
  ]
  assert.deepEqual(filterCatalog(catalog, '  ').map((r) => r.id), [1, 2, 3, 4])
  assert.deepEqual(filterCatalog(catalog, 'joy-sz').map((r) => r.id), [3])
  assert.deepEqual(filterCatalog(catalog, '海岸城').map((r) => r.id), [3])
  assert.deepEqual(filterCatalog(catalog, '核心').map((r) => r.id), [2])
  assert.deepEqual(filterCatalog(catalog, '没有这台'), [])
})

test('设备按租户和站点折叠，打开另一台时原来的站点仍展开', () => {
  const devices = [
    { id: 1, title: 'FW-EDGE-01', tenant: 'BIT公司', site: '集团总部', risks: 0 },
    { id: 2, title: 'SW-CORE-01', tenant: 'BIT公司', site: '集团总部', risks: 1 },
    { id: 3, title: 'FW-EDGE-11', tenant: 'BIT公司', site: '深圳研发中心', risks: 0 },
    { id: 4, title: 'JOY-SZ-FW', tenant: 'Joy公司', site: '深圳海岸城店', risks: 1 },
  ]
  const groups = groupDevices(devices)
  assert.deepEqual(groups.map((g) => g.tenant), ['BIT公司', 'Joy公司'])
  assert.deepEqual(groups[0].sites.map((s) => [s.site, s.rows.map((r) => r.id), s.risks]), [
    ['集团总部', [1, 2], 1],
    ['深圳研发中心', [3], 0],
  ])
  assert.equal(groups[0].count, 3)
  assert.equal(groups[1].risks, 1)

  const home = initialDeviceFold('BIT公司', '集团总部')
  assert.deepEqual(home.tenants, ['BIT公司'])
  assert.equal(home.sites.length, 1)
  const closed = { ...home, sites: toggleMember(home.sites, home.sites[0]) }
  assert.deepEqual(closed.sites, [])
  const opened = revealDevice(closed, 'Joy公司', '深圳海岸城店')
  assert.deepEqual(opened.tenants, ['BIT公司', 'Joy公司'])
  assert.equal(opened.sites.length, 1)
  const kept = revealDevice(revealDevice(home, 'Joy公司', '深圳海岸城店'), 'BIT公司', '深圳研发中心')
  assert.equal(kept.sites.length, 3)
  const hits = searchDeviceFold(devices.filter((d) => d.site === '深圳海岸城店'))
  assert.deepEqual(hits.tenants, ['Joy公司'])
  assert.equal(hits.sites.length, 1)
})

test('连点历史标题的第二下不改变展开状态', () => {
  assert.equal(historyClick(false, 1), 'open')
  assert.equal(historyClick(true, 1, 0, 1000), 'close')
  assert.equal(historyClick(true, 1, 1000, 1200), 'ignore')
  assert.equal(historyClick(false, 2), 'ignore')
  assert.equal(historyClick(true, 2, 0, 5000), 'ignore')
})
