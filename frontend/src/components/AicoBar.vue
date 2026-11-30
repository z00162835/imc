<script setup lang="ts">
import { ChatDotRound, Plus } from '@element-plus/icons-vue'
import { onClickOutside, useEventListener } from '@vueuse/core'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, ApiError, type Turn } from '../api'
import { waitSeconds } from '../aicoWait'
import { filterSlashSkills, slashInsert, slashPrefix, type SlashSkill } from '../slashSkills'
import { reportLocation, shortTime, turnLocation, WORLD_LABEL } from '../labels'
import { router, viewedTurn } from '../router'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'

const wb = useWorkbench()
const aico = useAico()

const text = ref('')
const placeholder = ref('问 AICO')
const skills = ref<SlashSkill[]>([])
const menuHidden = ref(false)
const active = ref(0)
const input = ref<HTMLInputElement | null>(null)
const pending = ref('')
const composing = ref(false)
const elapsed = ref(0)
let enterEndsCompose = false
let timer = 0
const root = ref<HTMLElement | null>(null)
const turnsBox = ref<HTMLElement | null>(null)
// 接口按先后返回。面板里最新一轮放在标题下面（SPEC 第 9.4 节）。
const shownTurns = computed(() => [...aico.turns].reverse())

const contextLabel = computed(() => {
  const { world, title } = wb.context
  return `${WORLD_LABEL[world]} · ${title}`
})

const ENTER_TITLE = '收起对话，进入这一轮回答下的页面：说明、高亮、相关信息和建议按这一轮给出，内容按当前事实重算'
const viewing = computed(() => viewedTurn())
// 当前主体最近一轮是澄清或拒答、且不是在按轮查看时，选项贴在这条回答下面（SPEC 第 9.9、9.10 节）。
const latestChoice = computed(() => {
  if (viewing.value) return null
  const sid = wb.context.subjectId
  const mine = aico.turns.filter((t) => (sid == null ? t.subject_id == null : String(t.subject_id) === String(sid)))
  const last = mine[mine.length - 1]
  return last && (last.kind === 'clarify' || last.kind === 'decline') ? last : null
})
const choosing = computed(() => latestChoice.value != null)
const matches = computed(() => filterSlashSkills(skills.value, text.value))
const menuVisible = computed(() => slashPrefix(text.value) !== null && !menuHidden.value)

watch(matches, () => {
  active.value = 0
})
watch(text, (value, prev) => {
  if (slashPrefix(value) !== slashPrefix(prev ?? '')) menuHidden.value = false
})

onMounted(() => {
  api.slashSkills().then((rows) => {
    skills.value = rows
  }).catch(() => {
    skills.value = []
  })
})

function pickSkill(id: string) {
  text.value = slashInsert(id)
  nextTick(() => input.value?.focus())
}
const choiceTexts = computed(() => (latestChoice.value?.candidates ?? []).map((c) => c.text))

function chooseOther() {
  text.value = ''
  placeholder.value = latestChoice.value?.kind === 'decline' ? '问业务领域里的事' : '用自己的话说'
  aico.open = true
  nextTick(() => input.value?.focus())
}

const KIND_NOTE: Record<string, string> = {
  out_of_scope: '越界',
  decline: '不在范围内',
  unrecognized: '没听懂',
  reset: '恢复默认',
}

// 接了模型时，标出退到确定性路径的轮（SPEC 第 9.6 节）
function fallback(t: Turn): string {
  if (!wb.aicoModel || !t.via || t.kind === 'reset') return ''
  if (t.via.understand !== 'llm') return '规则匹配'
  return t.kind === 'focus' && t.via.compose !== 'llm' ? '模板回答' : ''
}

function scrollToLatest() {
  nextTick(() => {
    if (turnsBox.value) turnsBox.value.scrollTop = 0
  })
}

function wake() {
  aico.open = true
  nextTick(() => input.value?.focus())
  scrollToLatest()
}

// Ctrl+D 在任何入口都能唤醒 AICO；拦截浏览器的「添加书签」
useEventListener(window, 'keydown', (e: KeyboardEvent) => {
  if (e.ctrlKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 'd') {
    e.preventDefault()
    wake()
  } else if (e.key === 'Escape' && menuVisible.value) {
    menuHidden.value = true
    e.preventDefault()
  } else if (e.key === 'Escape' && aico.open) {
    close()
  }
})

function close() {
  aico.open = false
  input.value?.blur()
}

// 对话列表的下拉菜单挂在 body 上，点它不算点到外面。
// 浮层打开时点外侧只是收起，不让这一下落到下方的指标/卡片上（误触本地高亮会盖住 AICO 筛选）。
// 浮层收起时必须放行：这个回调对 AICO 条以外的每一次点击都会触发，拦截会让整个页面点不动。
onClickOutside(
  root,
  (e) => {
    if (!aico.open) return
    close()
    e.preventDefault()
    e.stopPropagation()
  },
  { ignore: ['.el-popper'] },
)

// 切换世界或身份时，换成那个世界的当前对话
watch(
  () => [wb.context.world, wb.userId] as const,
  ([world]) => {
    aico.load(world).then(scrollToLatest)
  },
  { immediate: true },
)

const seconds = computed(() => waitSeconds(elapsed.value))

watch(
  () => aico.busy,
  (busy) => {
    window.clearInterval(timer)
    elapsed.value = 0
    if (!busy) return
    const started = Date.now()
    timer = window.setInterval(() => {
      elapsed.value = Date.now() - started
    }, 250)
  },
)
onUnmounted(() => window.clearInterval(timer))

function clearInput() {
  text.value = ''
  if (input.value) input.value.value = ''
}

async function submit(asked?: string) {
  const value = (asked ?? text.value).trim()
  if (!value || aico.busy) return
  if (!asked) clearInput()
  pending.value = value
  placeholder.value = '问 AICO'
  aico.open = true
  try {
    await aico.say(value)
    scrollToLatest()
  } catch (e) {
    if (!asked) text.value = value
    ElMessage.error(e instanceof ApiError ? e.message : '发送失败')
  } finally {
    pending.value = ''
  }
}

function onKey(event: KeyboardEvent) {
  if (menuVisible.value && matches.value.length && !event.isComposing && !composing.value) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      active.value = (active.value + 1) % matches.value.length
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      active.value = (active.value + matches.value.length - 1) % matches.value.length
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      pickSkill(matches.value[active.value].id)
      return
    }
  }
  onEnter(event)
}

function onEnter(event: KeyboardEvent) {
  if (event.key !== 'Enter') return
  // 组字中的 Enter 只确认输入法。确认结束后再提交，避免这句话被写回输入框。
  if (event.isComposing || composing.value || event.keyCode === 229) {
    enterEndsCompose = true
    return
  }
  enterEndsCompose = false
  event.preventDefault()
  submit()
}

function onCompositionEnd(event: CompositionEvent) {
  composing.value = false
  if (!enterEndsCompose) return
  enterEndsCompose = false
  const el = event.target as HTMLInputElement
  text.value = el.value
  nextTick(() => submit())
}

// 从回答进入它的事态页：收起浮层，进入那一轮的主体所在的页面，地址带轮号（SPEC 第 9.4 节）。
// 一条对话可以跨多个主体，所以可能换到另一个主体；这是用户自己的导航
function view(t: Turn) {
  close()
  router.push(turnLocation(t))
}

function openReport(id: number) {
  close()
  router.push(reportLocation(id))
}

async function newConversation() {
  await aico.newConversation()
  input.value?.focus()
}

async function pick(id: number) {
  await aico.select(id)
  scrollToLatest()
}
</script>

<template>
  <div ref="root" class="aico" :class="{ open: aico.open }">
    <div class="bar">
      <span class="mark">AICO</span>
      <el-icon class="icon" :size="16"><ChatDotRound /></el-icon>
      <input
        ref="input"
        v-model="text"
        class="input"
        aria-label="与 AICO 对话"
        :placeholder="placeholder"
        @focus="aico.open = true"
        @keydown="onKey"
        @compositionstart="composing = true"
        @compositionend="onCompositionEnd"
      />
      <span class="context muted" :title="contextLabel">{{ contextLabel }}</span>
      <span v-if="aico.busy" class="muted live-now">正在{{ aico.steps.at(-1)?.label || '回答' }} · 已用 {{ seconds }} 秒</span>
      <kbd>Ctrl+D</kbd>
    </div>
    <div v-if="menuVisible" class="slash" role="listbox" aria-label="技能">
      <button
        v-for="(skill, index) in matches"
        :key="skill.id"
        type="button"
        role="option"
        :aria-selected="index === active"
        :class="{ on: index === active }"
        @mousedown.prevent="pickSkill(skill.id)"
      >
        <span class="slash-id">/{{ skill.id }}</span>
        <span class="muted">{{ skill.description }}</span>
      </button>
      <p v-if="!matches.length" class="muted slash-empty">没有这个技能</p>
    </div>
    <div v-if="!aico.open && choosing && choiceTexts.length" class="peek" aria-label="建议问题">
      <button v-for="q in choiceTexts" :key="q" type="button" class="chip" :disabled="aico.busy" @click="submit(q)">
        {{ q }}
      </button>
      <button type="button" class="chip" :disabled="aico.busy" @click="chooseOther">其他</button>
    </div>
    <div v-else-if="!aico.open && wb.context.suggestions.length" class="peek" aria-label="建议问题">
      <button v-for="q in wb.context.suggestions" :key="q" type="button" class="chip" :disabled="aico.busy" @click="submit(q)">
        {{ q }}
      </button>
    </div>

    <!-- 浮层：遮罩盖住下方工作区，不把 Kanban/三块往下推（SPEC 第 9.4 节） -->
    <div
      v-if="aico.open"
      class="scrim"
      aria-hidden="true"
      @pointerdown.prevent.stop="close()"
    />
    <div v-if="aico.open" class="panel-pop">
      <div class="head">
        <div class="current">
          <span class="mark">AICO</span>
          <strong>{{ aico.current?.title ?? '还没有对话' }}</strong>
          <span class="muted model" :title="wb.aicoModel ? '模型负责理解问法和组织语言，事实和数字由后端给' : '没有配置模型：按规则匹配问法，用模板文字回答'">
            · {{ wb.aicoModel ? `模型 ${wb.aicoModel}` : '未接模型' }}
          </span>
        </div>
        <div class="tools">
          <el-dropdown trigger="click" :disabled="!aico.conversations.length" @command="pick">
            <el-button size="small">对话列表（{{ aico.conversations.length }}）</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="c in aico.conversations" :key="c.id" :command="c.id">
                  <div class="conv">
                    <span class="conv-title">
                      <el-tag v-if="c.is_current" size="small" type="primary">当前</el-tag>
                      {{ c.title }}
                    </span>
                    <span class="muted conv-meta">{{ c.turn_count }} 轮 · {{ shortTime(c.last_turn_at) || '未开始' }}</span>
                  </div>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-button size="small" :icon="Plus" @click="newConversation">新对话</el-button>
          <el-button size="small" @click="close">收起</el-button>
        </div>
      </div>

      <div ref="turnsBox" class="turns">
        <p v-if="!aico.turns.length" class="muted empty">
          有看不明白的地方可以直接问：这是什么问题、为什么是这个等级、怎么处理、不处理会怎样，或者问一个术语。AICO
          会回答，并把说明、高亮和建议换成和问题有关的内容；它不会更换主体，也不会改变任务和世界事实。
        </p>
        <div v-if="aico.busy" class="live" aria-live="polite">
          <div v-if="pending" class="bubble said">{{ pending }}</div>
          <p v-for="(step, index) in aico.steps" :key="step.id + index" class="muted step" :class="{ current: index === aico.steps.length - 1 }">
            {{ index === aico.steps.length - 1 ? `正在${step.label}` : step.label }}
          </p>
          <p v-if="!aico.steps.length" class="muted step current">正在回答</p>
          <p class="muted clock">已用 {{ seconds }} 秒</p>
        </div>
        <div v-for="t in shownTurns" :key="t.id" class="turn">
          <div class="who muted">
            {{ t.subject_title }}
            <el-tag v-if="KIND_NOTE[t.kind]" size="small" type="info">{{ KIND_NOTE[t.kind] }}</el-tag>
            <el-tag v-if="fallback(t)" size="small" type="info" effect="plain">{{ fallback(t) }}</el-tag>
          </div>
          <div class="bubble said">{{ t.text }}</div>
          <details v-if="t.steps && t.steps.length" class="trace">
            <summary>处理过程 · {{ t.steps.length }} 步</summary>
            <p v-for="(step, index) in t.steps" :key="step.id + index" class="muted">{{ step.label }}</p>
          </details>
          <div class="bubble reply">
            <span class="who-name">AICO</span>{{ t.reply }}
          </div>
          <div v-if="t.report_id" class="enter">
            <button type="button" class="enter-btn" @click="openReport(t.report_id)">查看报告 ›</button>
          </div>
          <div v-if="t.principle" class="bubble reply concept">
            <span class="who-name">AICO</span>{{ t.principle }}
            <el-tag size="small" type="info" effect="plain">一般原理</el-tag>
          </div>
          <div v-if="latestChoice && t.id === latestChoice.id" class="choices">
            <button
              v-for="c in t.candidates || []"
              :key="c.text"
              type="button"
              class="chip"
              :disabled="aico.busy"
              @click="submit(c.text)"
            >
              {{ c.text }}
            </button>
            <button type="button" class="chip" :disabled="aico.busy" @click="chooseOther">其他</button>
          </div>
          <div v-if="t.concept" class="bubble reply concept">
            <span class="who-name">AICO</span>{{ t.concept }}
            <el-tag size="small" type="info" effect="plain">含外部解释</el-tag>
            <a v-for="source in t.sources || []" :key="source.url" class="source" :href="source.url" target="_blank" rel="noreferrer">{{ source.title }}</a>
          </div>
          <div v-if="t.kind === 'focus'" class="enter">
            <span v-if="viewing === t.id" class="muted">正在查看这一轮的事态</span>
            <button type="button" class="enter-btn" :title="ENTER_TITLE" @click="view(t)">
              {{ t.world === 'kanban' ? '查看高亮 ›' : '查看事态 ›' }}
            </button>
          </div>
        </div>
      </div>

      <div v-if="!choosing && wb.context.suggestions.length" class="suggest" aria-label="建议问题">
        <span class="muted">可以问：</span>
        <button v-for="q in wb.context.suggestions" :key="q" type="button" class="chip" :disabled="aico.busy" @click="submit(q)">
          {{ q }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.aico {
  position: relative;
  margin: 0 20px 10px;
  z-index: 20;
}

.bar {
  position: relative;
  z-index: 22;
  display: flex;
  align-items: center;
  gap: 10px;
  background: var(--imc-accent-soft);
  border: 1px solid var(--imc-accent-line);
  border-radius: var(--imc-radius);
  padding: 0 12px;
  height: 44px;
}

.aico.open .bar {
  border-color: var(--imc-accent);
  box-shadow: 0 0 0 3px var(--imc-accent-soft);
}

.mark {
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  background: var(--imc-accent);
  border-radius: 4px;
  padding: 2px 6px;
}

.icon {
  color: var(--imc-accent);
}

.context {
  flex-shrink: 1;
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}

.peek {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.slash {
  position: absolute;
  z-index: 23;
  left: 0;
  right: 0;
  top: 50px;
  background: var(--imc-panel);
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  box-shadow: 0 16px 40px rgba(28, 29, 31, 0.16);
  padding: 6px;
}

.slash button {
  display: flex;
  gap: 10px;
  align-items: baseline;
  width: 100%;
  text-align: left;
  border: 0;
  background: transparent;
  padding: 8px;
  cursor: pointer;
  font: inherit;
  color: inherit;
}

.slash button.on,
.slash button:hover {
  background: var(--imc-accent-soft);
}

.slash-id {
  flex-shrink: 0;
  font-weight: 650;
  color: var(--imc-accent);
}

.slash-empty {
  margin: 4px 8px;
}

.input {
  flex: 1;
  min-width: 120px;
  border: 0;
  outline: 0;
  font: inherit;
  color: inherit;
  background: transparent;
}

kbd {
  font: 12px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
  color: var(--imc-muted);
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  padding: 3px 6px;
}

.scrim {
  position: fixed;
  inset: 0;
  z-index: 15;
  background: rgba(15, 23, 42, 0.28);
}

.panel-pop {
  position: absolute;
  left: 0;
  right: 0;
  top: calc(100% + 6px);
  z-index: 21;
  background: var(--imc-panel);
  border: 1px solid var(--imc-accent-line);
  border-radius: var(--imc-radius);
  box-shadow: 0 16px 40px rgba(28, 29, 31, 0.16);
}

.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--imc-line);
}

.current {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.tools {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.turns {
  max-height: 280px;
  overflow-y: auto;
  padding: 10px 14px 14px;
}

.live {
  margin: 0 0 8px;
}

.step {
  margin: 2px 0;
  font-size: 13px;
}

.step.current::before {
  content: '';
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 6px;
  border-radius: 50%;
  background: var(--imc-accent);
  animation: imc-pulse 1s ease-in-out infinite;
}

@keyframes imc-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.3;
    transform: scale(0.65);
  }
}

.clock,
.live-now {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.clock {
  margin: 4px 0 0;
}

.live-now {
  color: var(--imc-accent);
}

.trace {
  margin: 0 0 6px 8px;
  font-size: 13px;
}

.trace summary {
  cursor: pointer;
  color: var(--imc-muted, #6b7280);
}

.empty,
.waiting {
  margin: 6px 0;
}

.model {
  font-size: 12px;
  white-space: nowrap;
}

.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0 0 8px 8px;
}

.suggest {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 8px 14px 10px;
  border-top: 1px solid var(--imc-line);
}

.chip {
  font: inherit;
  font-size: 13px;
  color: var(--imc-accent);
  background: var(--imc-accent-soft);
  border: 1px solid var(--imc-accent-line);
  border-radius: var(--imc-radius);
  padding: 2px 10px;
  cursor: pointer;
}

.chip:disabled {
  opacity: 0.5;
  cursor: default;
}

.turn {
  padding: 8px 0;
  border-bottom: 1px dashed var(--imc-line);
}

.turn:last-child {
  border-bottom: 0;
}

.who {
  font-size: 12px;
  display: flex;
  gap: 8px;
  align-items: center;
}

.bubble {
  margin-top: 6px;
  padding: 6px 10px;
  border-radius: var(--imc-radius);
}

.said {
  font-weight: 600;
  background: var(--imc-bg);
}

.reply {
  background: var(--imc-accent-soft);
  white-space: pre-wrap;
}

.who-name {
  display: block;
  font-size: 12px;
  font-weight: 600;
  color: var(--imc-accent);
  margin-bottom: 2px;
}

.enter {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
  font-size: 12px;
}

.enter-btn {
  font: inherit;
  font-size: 13px;
  color: var(--imc-accent);
  background: none;
  border: 0;
  padding: 0;
  cursor: pointer;
}

.enter-btn:hover {
  text-decoration: underline;
}

.conv {
  display: flex;
  flex-direction: column;
  min-width: 220px;
  line-height: 1.4;
  padding: 2px 0;
}

.conv-meta {
  font-size: 12px;
}
</style>
