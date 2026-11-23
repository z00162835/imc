<script setup lang="ts">
import type { Situation } from '../api'
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  CATEGORY_LABEL,
  categoryTag,
  LEVEL_LABEL,
  levelTag,
  linkPath,
  RESOLUTION_LABEL,
  SCOPE_LABEL,
  STATUS_LABEL,
  statusTag,
} from '../labels'
import GraphView from './GraphView.vue'

const props = defineProps<{ situation: Situation }>()

const router = useRouter()
const emphasized = (key: string) => props.situation.emphasis?.fact_keys.includes(key) ?? false

// 任务的成员在下面按批次列出，这里的事实表里不再重复
const facts = computed(() =>
  props.situation.task ? props.situation.subject.facts.filter((f) => !f.key.startsWith('member:')) : props.situation.subject.facts,
)
// 说明随问题改写时，可以切回原文
const rewritten = computed(() => !!props.situation.default && props.situation.default.summary !== props.situation.subject.summary)
const original = ref(false)
watch(
  () => [props.situation.subject.id, props.situation.focus?.turn_id],
  () => {
    original.value = false
  },
)
const batches = computed(() => props.situation.task?.batches ?? [])
const staged = computed(() => new Set(batches.value.map((b) => b.stage)).size > 1)
</script>

<template>
  <section class="subject panel" aria-label="主体信息">
    <h2 class="panel-title">主体信息</h2>
    <div class="head">
      <h1>{{ situation.subject.title }}</h1>
      <div v-if="situation.lead" class="tags">
        <el-tag type="warning">线索</el-tag>
        <el-tag type="info" effect="plain">{{ situation.lead.grade }} 级 · {{ situation.lead.score }}</el-tag>
      </div>
      <div v-if="situation.task" class="tags">
        <el-tag :type="statusTag(situation.task.status)">{{ STATUS_LABEL[situation.task.status] }}</el-tag>
        <el-tag v-if="situation.task.resolution" type="success" effect="plain">
          {{ RESOLUTION_LABEL[situation.task.resolution] }}
        </el-tag>
        <el-tag v-if="situation.task.status === 'open' && situation.task.reject_count" type="warning">已退回</el-tag>
        <el-tag v-if="situation.task.category" :type="categoryTag(situation.task.category)" effect="plain">
          {{ CATEGORY_LABEL[situation.task.category] }}风险
        </el-tag>
        <el-tag v-if="situation.task.level" :type="levelTag(situation.task.level)" effect="plain">
          等级{{ LEVEL_LABEL[situation.task.level] }}
        </el-tag>
        <el-tag v-if="situation.task.flow === 'value'" type="success" effect="plain">
          价值机会{{ situation.task.grade ? ` · ${situation.task.grade} 级` : '' }}
        </el-tag>
        <el-tag effect="plain" :type="situation.task.scope === 'pattern' ? 'primary' : 'info'">
          {{ SCOPE_LABEL[situation.task.scope] }}任务
        </el-tag>
      </div>
    </div>
    <p class="summary">
      {{ rewritten && original ? situation.default!.summary : situation.subject.summary }}
      <template v-if="rewritten">
        <el-tag size="small" type="primary" effect="plain">{{ original ? '原文' : '按你的问题改写' }}</el-tag>
        <button type="button" class="toggle" @click="original = !original">{{ original ? '看改写后的' : '看原文' }}</button>
      </template>
    </p>
    <p v-if="situation.lead" class="muted origin">
      由 {{ situation.lead.found_by }} 发现，{{ situation.lead.evaluated_by }} 评估；{{ situation.lead.grade }} 级，没有自动推送任务。
    </p>
    <p v-if="situation.task" class="muted origin">
      由 {{ situation.task.found_by }} 发现，{{ situation.task.evaluated_by }} 评估，AICO 推送。
    </p>

    <dl class="facts">
      <div v-for="f in facts" :key="f.key" class="fact" :class="{ 'is-emphasis': emphasized(f.key) }">
        <dt>{{ f.label }}</dt>
        <dd>{{ f.value }}</dd>
      </div>
    </dl>

    <div v-if="batches.length" class="batches" aria-label="成员">
      <h3>成员 · 按站点分批</h3>
      <div v-for="b in batches" :key="b.site_id" class="batch" :class="{ finished: !b.pending }">
        <div class="batch-head">
          <strong>{{ b.site_name }}</strong>
          <span class="muted">{{ b.criticality_label }}站点{{ staged ? ` · 第 ${b.stage} 阶段` : '' }}</span>
          <el-tag v-if="!b.pending" size="small" type="success" effect="plain">
            {{ situation.task?.flow === 'risk' ? '已验证' : '已决定' }}
          </el-tag>
          <el-tag v-else-if="b.suggested && batches.length > 1" size="small" type="primary" effect="plain">建议下一批</el-tag>
        </div>
        <div
          v-for="m in b.members"
          :key="m.id"
          class="member"
          :class="{ 'is-emphasis': emphasized(`member:${m.id}`), settled: m.status !== 'active' }"
        >
          <button type="button" class="member-name" @click="router.push(linkPath(m.link))">{{ m.name }}</button>
          <span class="member-summary">{{ m.summary }}</span>
          <span class="muted member-rating">{{ m.rating }} · {{ m.status_label }}</span>
        </div>
      </div>
    </div>

    <GraphView
      v-if="situation.subject.graph"
      :graph="situation.subject.graph"
      :emphasis="situation.emphasis"
      :mode="situation.world === 'agent' ? 'cluster' : 'topology'"
    />
  </section>
</template>

<style scoped>
.subject {
  padding: 14px 16px 16px;
  flex-shrink: 0;
}

.head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

h1 {
  font-size: 20px;
  margin: 0;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.summary {
  margin: 8px 0 0;
}

.toggle {
  font: inherit;
  font-size: 12px;
  color: var(--imc-accent);
  background: none;
  border: 0;
  padding: 0 4px;
  cursor: pointer;
}

.origin {
  margin: 2px 0 0;
  font-size: 12px;
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 6px 12px;
  margin: 12px 0 14px;
}

.fact {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 5px 10px;
  border-radius: 6px;
  background: #f6f8fb;
}

.batches {
  margin: 0 0 14px;
}

.batches h3 {
  font-size: 13px;
  margin: 0 0 6px;
}

.batch {
  border: 1px solid var(--imc-line);
  border-radius: 6px;
  padding: 6px 10px;
  margin-bottom: 6px;
}

.batch.finished {
  background: #f6f8fb;
}

.batch-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.member {
  display: grid;
  grid-template-columns: 110px minmax(0, 1fr);
  gap: 0 10px;
  padding: 4px 6px;
  margin-top: 4px;
  border-radius: 4px;
}

.member.settled .member-summary {
  color: var(--imc-muted);
}

.member-name {
  font: inherit;
  font-weight: 600;
  text-align: left;
  color: var(--imc-accent);
  background: none;
  border: 0;
  padding: 0;
  cursor: pointer;
}

.member-rating {
  grid-column: 2;
  font-size: 12px;
}

dt {
  color: var(--imc-muted);
  white-space: nowrap;
}

dd {
  margin: 0;
  font-weight: 600;
  text-align: right;
}
</style>
