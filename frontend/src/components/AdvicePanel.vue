<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, ApiError, type Link, type Situation } from '../api'
import { linkPath, shortTime, STEP_LABEL, WORLD_LABEL } from '../labels'
import { useWorkbench } from '../stores/workbench'

const props = defineProps<{ situation: Situation }>()
const emit = defineEmits<{ changed: [to?: Link] }>()

const wb = useWorkbench()
const router = useRouter()
const note = ref('')
const busy = ref(false)

const task = computed(() => props.situation.task)
const can = (op: string) => task.value?.allowed_ops.includes(op) ?? false

// 分批审核：还没处理完的站点，默认勾上建议顺序里的下一批
const pending = computed(() => task.value?.batches.filter((b) => b.pending) ?? [])
const chosen = ref<number[]>([])

watch(
  () => task.value?.id,
  () => {
    note.value = ''
  },
)
watch(
  () => pending.value.map((b) => `${b.site_id}:${b.suggested}`).join(','),
  () => {
    chosen.value = pending.value.filter((b) => b.suggested).map((b) => b.site_id)
  },
  { immediate: true },
)

function go(link: Link | null) {
  if (link) router.push(linkPath(link))
}

async function run(action: () => Promise<unknown>, done: string) {
  busy.value = true
  try {
    await action()
    note.value = ''
    ElMessage.success(done)
    emit('changed')
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '操作失败')
  } finally {
    busy.value = false
  }
}

const start = () => run(() => api.start(task.value!.id), '已接手')
function approve() {
  if (!chosen.value.length) {
    ElMessage.warning('请至少选一个站点')
    return
  }
  const rest = pending.value.length - chosen.value.length
  run(
    () => api.approve(task.value!.id, note.value, chosen.value),
    rest ? `这一批已执行并复评，还有 ${rest} 个站点待审核` : '审核通过，Agent 已执行并复评',
  )
}
const decide = (decision: 'adopt' | 'dismiss') =>
  run(() => api.decide(task.value!.id, decision, note.value), decision === 'adopt' ? '已采纳' : '已记为不采纳')

// 线索池：转化和搁置由经理决定
const lead = computed(() => props.situation.lead)
async function convert() {
  busy.value = true
  try {
    const sit = await api.convertLead(lead.value!.id)
    ElMessage.success('已转化为价值任务，等工程师接手')
    emit('changed', { world: 'value', id: sit.subject.id })
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '操作失败')
  } finally {
    busy.value = false
  }
}
const shelve = () => run(() => api.shelveLead(lead.value!.id), '已搁置，以后不再提示')

function reject() {
  if (!note.value.trim()) {
    ElMessage.warning('审核不通过必须写明原因')
    return
  }
  run(() => api.reject(task.value!.id, note.value), '已退回待处理')
}
</script>

<template>
  <aside class="advice panel" aria-label="建议和解释">
    <h2 class="panel-title">建议和解释</h2>
    <p class="summary">{{ situation.advice.summary }}</p>
    <p class="explanation">{{ situation.advice.explanation }}</p>
    <ol v-if="situation.advice.steps.length" class="steps">
      <li v-for="(s, i) in situation.advice.steps" :key="i">
        <button v-if="s.link" type="button" class="step-card" :aria-label="`打开${WORLD_LABEL[s.link.world]}：${s.text}`" @click="go(s.link)">
          <span class="step-body">
            <span class="step-where">{{ WORLD_LABEL[s.link.world] }}</span>
            <span class="step-text">{{ s.text }}</span>
          </span>
          <span class="step-go" aria-hidden="true">›</span>
        </button>
        <span v-else class="step-plain">{{ s.text }}</span>
      </li>
    </ol>

    <!-- 有焦点时上面只讲和问题有关的内容；完整的处置说明收在这里 -->
    <details v-if="situation.default" class="full">
      <summary>查看完整的处置说明</summary>
      <p class="summary">{{ situation.default.advice.summary }}</p>
      <p class="explanation">{{ situation.default.advice.explanation }}</p>
      <ol v-if="situation.default.advice.steps.length" class="steps">
        <li v-for="(s, i) in situation.default.advice.steps" :key="i">
          <button v-if="s.link" type="button" class="step-card" :aria-label="`打开${WORLD_LABEL[s.link.world]}：${s.text}`" @click="go(s.link)">
            <span class="step-body">
              <span class="step-where">{{ WORLD_LABEL[s.link.world] }}</span>
              <span class="step-text">{{ s.text }}</span>
            </span>
            <span class="step-go" aria-hidden="true">›</span>
          </button>
          <span v-else class="step-plain">{{ s.text }}</span>
        </li>
      </ol>
    </details>

    <template v-if="lead">
      <div v-if="lead.allowed_ops.length" class="ops">
        <h3>你的操作</h3>
        <div class="buttons">
          <el-button type="primary" :loading="busy" @click="convert">转化为任务</el-button>
          <el-button plain :loading="busy" @click="shelve">搁置</el-button>
        </div>
      </div>
      <p v-else class="muted readonly">线索由经理决定是否转化；{{ wb.user?.name }}可以查看，不能转化或搁置。</p>
    </template>

    <template v-if="task">
      <div v-if="task.allowed_ops.length" class="ops">
        <h3>你的操作</h3>
        <el-button v-if="can('start')" type="primary" :loading="busy" @click="start">接手</el-button>
        <template v-if="can('approve') || can('decide')">
          <div v-if="can('approve') && pending.length > 1" class="pick">
            <p class="muted">这次批准哪些站点（Agent 只对选中的站点执行）：</p>
            <el-checkbox-group v-model="chosen">
              <el-checkbox v-for="b in pending" :key="b.site_id" :value="b.site_id">
                {{ b.site_name }}（{{ b.criticality_label }}，{{ b.members.length }} 台）
              </el-checkbox>
            </el-checkbox-group>
          </div>
          <el-input
            v-model="note"
            type="textarea"
            :rows="2"
            :placeholder="can('approve') ? '备注；审核不通过时必须在这里写明原因' : '备注；不采纳时请写明原因'"
            aria-label="备注或原因"
          />
          <div class="buttons">
            <template v-if="can('approve')">
              <el-button type="primary" :loading="busy" @click="approve">审核通过</el-button>
              <el-button type="danger" plain :loading="busy" @click="reject">审核不通过</el-button>
            </template>
            <template v-else>
              <el-button type="primary" :loading="busy" @click="decide('adopt')">采纳</el-button>
              <el-button plain :loading="busy" @click="decide('dismiss')">不采纳</el-button>
            </template>
          </div>
        </template>
      </div>
      <button v-if="task.merged_into" type="button" class="step-card merged" :aria-label="`打开${WORLD_LABEL[task.merged_into.world]}：查看并入的模式任务`" @click="go(task.merged_into)">
        <span class="step-body">
          <span class="step-where">{{ WORLD_LABEL[task.merged_into.world] }}</span>
          <span class="step-text">查看并入的模式任务</span>
        </span>
        <span class="step-go" aria-hidden="true">›</span>
      </button>

      <h3>事件时间线</h3>
      <el-timeline class="timeline">
        <el-timeline-item
          v-for="e in task.timeline"
          :key="e.id"
          :timestamp="`${e.actor_name} · ${STEP_LABEL[e.step] ?? e.step} · ${shortTime(e.created_at)}`"
          :type="e.actor_type === 'user' ? 'primary' : undefined"
          placement="top"
        >
          {{ e.summary }}
        </el-timeline-item>
      </el-timeline>
    </template>
  </aside>
</template>

<style scoped>
.advice {
  padding: 14px 16px 16px;
  overflow-y: auto;
  min-height: 0;
}

.summary {
  font-weight: 600;
  margin: 0 0 6px;
}

.explanation {
  margin: 0 0 10px;
}

.steps {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.step-plain {
  display: block;
  padding: 2px 0;
}

.step-card {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 44px;
  padding: 10px 12px;
  text-align: left;
  font: inherit;
  color: inherit;
  background: var(--imc-panel);
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  cursor: pointer;
}

.step-card:hover {
  background: var(--imc-accent-soft);
  border-color: var(--imc-accent-line);
}

.step-card:focus-visible {
  outline: 2px solid var(--imc-accent);
  outline-offset: 2px;
}

.step-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.step-where {
  font-size: 12px;
  font-weight: 500;
  color: var(--imc-accent);
}

.step-text {
  line-height: 1.45;
}

.step-go {
  margin-left: auto;
  color: var(--imc-muted);
  font-size: 18px;
  line-height: 1;
}

.full {
  margin-top: 10px;
  padding: 8px 10px;
  border: 1px dashed var(--imc-line);
  border-radius: var(--imc-radius);
}

.full summary {
  cursor: pointer;
  color: var(--imc-accent);
}

.full[open] summary {
  margin-bottom: 8px;
}

h3 {
  font-size: 13px;
  margin: 16px 0 8px;
  padding-top: 12px;
  border-top: 1px solid var(--imc-line);
}

.ops {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}

.ops h3 {
  width: 100%;
  margin-bottom: 0;
}

.buttons {
  display: flex;
  gap: 8px;
}

.pick p {
  margin: 0 0 2px;
}

.merged {
  margin-top: 12px;
}

.readonly {
  margin: 12px 0 0;
}

.timeline {
  padding-left: 2px;
}
</style>
