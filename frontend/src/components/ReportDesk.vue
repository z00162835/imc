<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, type ObjectRow, type ReportSchedule, type ReportSection, type ReportTemplate } from '../api'
import { useWorkbench } from '../stores/workbench'

const FIELDS: Record<string, { id: string; label: string }[]> = {
  tenant: [
    ['name', '名称'],
    ['customer', '客户'],
    ['site_count', '站点数'],
    ['device_count', '设备数'],
    ['core_site_count', '核心站点数'],
    ['below_baseline', '固件低于基线'],
    ['exposed_mgmt', '管理面暴露'],
    ['default_credentials', '出厂默认口令'],
    ['open_risks', '未完成风险'],
    ['open_values', '未完成价值'],
    ['leads', '线索'],
  ].map(([id, label]) => ({ id, label })),
  site: [
    ['name', '名称'],
    ['tenant', '所属租户'],
    ['criticality', '关键性'],
    ['device_count', '设备数'],
    ['below_baseline', '固件低于基线'],
    ['exposed_mgmt', '管理面暴露'],
    ['default_credentials', '出厂默认口令'],
    ['open_risks', '未完成风险'],
    ['open_values', '未完成价值'],
    ['leads', '线索'],
  ].map(([id, label]) => ({ id, label })),
  device: [
    ['name', '名称'],
    ['site', '所属站点'],
    ['tenant', '所属租户'],
    ['kind', '类型'],
    ['role', '角色'],
    ['firmware', '固件'],
    ['baseline_firmware', '基线固件'],
    ['mgmt_public_access', '管理面暴露在公网'],
    ['default_credential', '使用出厂默认口令'],
    ['open_risks', '未完成风险'],
    ['open_values', '未完成价值'],
  ].map(([id, label]) => ({ id, label })),
}

const KIND = [
  { id: 'tenant', label: '租户' },
  { id: 'site', label: '站点' },
  { id: 'device', label: '设备' },
] as const

const route = useRoute()
const router = useRouter()
const wb = useWorkbench()

const tenants = ref<ObjectRow[]>([])
const subjects = ref<ObjectRow[]>([])
const schedules = ref<ReportSchedule[]>([])
const template = ref<ReportTemplate | null>(null)
const preview = ref('')
const preset = ref('')
const message = ref('')
const subjectType = ref<'tenant' | 'site' | 'device'>('tenant')
const subjectId = ref<number | null>(null)
const tenantId = ref<number | null>(null)
const cadence = ref<'daily' | 'weekly'>('daily')
const hour = ref(8)
const weekday = ref(1)
let previewUrl = ''

const filterType = computed(() => (typeof route.query.report_type === 'string' ? route.query.report_type : ''))
const openId = computed(() => (typeof route.query.report === 'string' ? Number(route.query.report) : 0))

function setFilter(type: string) {
  const query = { ...route.query }
  if (type) query.report_type = type
  else delete query.report_type
  delete query.report_subject
  delete query.report
  router.replace({ query })
}

async function loadPreset() {
  const body = await api.defaultReportTemplate()
  preset.value = KIND.map((kind) => `${kind.label}：${body[kind.id].map((section) => section.title).join('、')}`).join('。')
}

async function loadDesk() {
  tenants.value = await api.objects('tenant')
  if (tenantId.value === null && tenants.value.length) tenantId.value = tenants.value[0].id
  subjects.value = await api.objects(subjectType.value)
  if (!subjects.value.some((row) => row.id === subjectId.value) && subjects.value.length) subjectId.value = subjects.value[0].id
  schedules.value = await api.reportSchedules()
  if (tenantId.value !== null) template.value = await api.reportTemplate(tenantId.value)
}

watch(() => [wb.tick, wb.userId, tenantId.value, subjectType.value], loadDesk, { immediate: true })
loadPreset().catch(() => {
  preset.value = ''
})

watch(openId, async (id) => {
  if (previewUrl) URL.revokeObjectURL(previewUrl)
  preview.value = ''
  previewUrl = ''
  if (!id) return
  const blob = await api.reportFile(id)
  previewUrl = URL.createObjectURL(blob)
  preview.value = previewUrl
})

onUnmounted(() => {
  if (previewUrl) URL.revokeObjectURL(previewUrl)
})

function toggle(section: ReportSection, field: string) {
  section.fields = section.fields.includes(field) ? section.fields.filter((item) => item !== field) : [...section.fields, field]
}

async function saveTemplate() {
  if (!template.value || tenantId.value === null) return
  message.value = ''
  try {
    template.value = await api.saveReportTemplate(tenantId.value, template.value)
    message.value = '模板已保存，只影响之后生成的报告。'
  } catch (error) {
    message.value = error instanceof Error ? error.message : '没有保存'
  }
}

async function generate() {
  if (subjectId.value === null) return
  message.value = ''
  const row = await api.composeReport(subjectType.value, subjectId.value)
  wb.bump()
  router.replace({ query: { ...route.query, report: String(row.id) } })
}

async function addSchedule() {
  if (subjectId.value === null) return
  message.value = ''
  try {
    await api.createReportSchedule({
      subject_type: subjectType.value,
      subject_id: subjectId.value,
      cadence: cadence.value,
      hour: Number(hour.value),
      weekday: cadence.value === 'weekly' ? weekday.value : null,
    })
    schedules.value = await api.reportSchedules()
    message.value = '定时任务已设置。'
  } catch (error) {
    message.value = error instanceof Error ? error.message : '没有设置'
  }
}

async function toggleSchedule(row: ReportSchedule) {
  if (row.enabled) await api.pauseReportSchedule(row.id)
  else await api.resumeReportSchedule(row.id)
  schedules.value = await api.reportSchedules()
}

async function downloadOpen() {
  if (!openId.value || !previewUrl) return
  const link = document.createElement('a')
  link.href = previewUrl
  link.download = `报告-${openId.value}.pdf`
  link.click()
}
</script>

<template>
  <section class="desk panel" aria-label="报告">
    <h2 class="panel-title">报告</h2>
    <p v-if="preset" class="muted">默认模板。{{ preset }}。</p>
    <div class="row">
      <button type="button" :class="{ on: !filterType }" @click="setFilter('')">全部</button>
      <button v-for="kind in KIND" :key="kind.id" type="button" :class="{ on: filterType === kind.id }" @click="setFilter(kind.id)">
        {{ kind.label }}
      </button>
    </div>
    <p v-if="message" class="muted">{{ message }}</p>
    <div v-if="preview" class="preview">
      <iframe :src="preview" title="报告"></iframe>
      <button type="button" @click="downloadOpen">下载</button>
    </div>

    <h3>立即生成</h3>
    <div class="row">
      <select v-model="subjectType">
        <option v-for="kind in KIND" :key="kind.id" :value="kind.id">{{ kind.label }}</option>
      </select>
      <select v-model="subjectId">
        <option v-for="row in subjects" :key="row.id" :value="row.id">{{ row.name }}</option>
      </select>
      <button type="button" @click="generate">生成 PDF</button>
    </div>

    <h3>定时</h3>
    <div class="row">
      <select v-model="cadence">
        <option value="daily">每天</option>
        <option value="weekly">每周</option>
      </select>
      <select v-if="cadence === 'weekly'" v-model="weekday">
        <option v-for="day in 7" :key="day" :value="day">周{{ '一二三四五六日'[day - 1] }}</option>
      </select>
      <input v-model.number="hour" type="number" min="0" max="23" aria-label="几点" />
      <span class="muted">点</span>
      <button type="button" @click="addSchedule">设置</button>
    </div>
    <p v-if="!schedules.length" class="muted">还没有定时任务。</p>
    <p v-for="row in schedules" :key="row.id" class="schedule">
      {{ row.subject_type }} {{ row.subject_id }} · {{ row.cadence === 'daily' ? '每天' : '每周' }} {{ row.hour }} 点 ·
      {{ row.enabled ? '启用' : '暂停' }} · 下次 {{ row.next_run_at }}
      <button type="button" @click="toggleSchedule(row)">{{ row.enabled ? '暂停' : '恢复' }}</button>
    </p>

    <h3>租户模板</h3>
    <select v-model="tenantId">
      <option v-for="row in tenants" :key="row.id" :value="row.id">{{ row.name }}</option>
    </select>
    <template v-if="template">
      <div v-for="kind in KIND" :key="kind.id" class="kind">
        <h4>{{ kind.label }}</h4>
        <div v-for="(section, index) in template[kind.id]" :key="kind.id + index" class="section">
          <input v-model="section.title" :aria-label="kind.label + '章节标题'" />
          <label v-for="field in FIELDS[kind.id]" :key="field.id">
            <input type="checkbox" :checked="section.fields.includes(field.id)" @change="toggle(section, field.id)" />
            {{ field.label }}
          </label>
        </div>
      </div>
      <button type="button" @click="saveTemplate">保存模板</button>
    </template>
  </section>
</template>

<style scoped>
.desk {
  padding: 14px 16px 16px;
}
h3,
h4 {
  margin: 14px 0 6px;
  font-size: 13px;
}
.row,
.section,
.kind label {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.section {
  margin-bottom: 8px;
}
button,
select,
input {
  font: inherit;
}
button.on {
  color: var(--imc-accent);
}
.preview iframe {
  width: 100%;
  height: 420px;
  border: 1px solid var(--imc-line, #ddd);
  border-radius: var(--imc-radius);
}
.schedule {
  margin: 4px 0;
}
input[type='number'] {
  width: 4em;
}
</style>
