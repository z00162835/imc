<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { RelatedItem, Situation } from '../api'
import { linkPath } from '../labels'

const props = defineProps<{ situation: Situation }>()
const route = useRoute()
const router = useRouter()

const focusedIds = computed(() => props.situation.emphasis?.item_ids ?? [])
const state = (item: RelatedItem) => {
  if (!focusedIds.value.length) return ''
  return focusedIds.value.includes(item.id) ? 'is-emphasis' : ''
}

function open(item: RelatedItem) {
  if (item.report_id) {
    router.replace({ query: { ...route.query, report: String(item.report_id) } })
    return
  }
  if (item.link) router.push(linkPath(item.link))
}
</script>

<template>
  <section class="related panel" aria-label="相关信息">
    <h2 class="panel-title">相关信息</h2>
    <div class="groups">
      <div v-for="g in situation.related" :key="g.group" class="group">
        <h3>{{ g.group }} <span class="muted">{{ g.items.length }}</span></h3>
        <p v-if="!g.items.length" class="muted none">{{ g.group === '报告' ? '还没有' : '无' }}</p>
        <component
          :is="item.link || item.report_id ? 'button' : 'div'"
          v-for="item in g.items"
          :key="item.id"
          class="item"
          :class="[state(item), { link: item.link || item.report_id }]"
          :type="item.link || item.report_id ? 'button' : undefined"
          @click="open(item)"
        >
          <span class="label">{{ item.label }}</span>
          <span class="detail muted">{{ item.detail }}</span>
        </component>
      </div>
    </div>
  </section>
</template>

<style scoped>
.related {
  padding: 14px 16px 16px;
  flex-shrink: 0;
}

.groups {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 14px 18px;
}

h3 {
  font-size: 13px;
  margin: 0 0 6px;
}

.none {
  margin: 0;
}

.item {
  display: flex;
  flex-direction: column;
  width: 100%;
  text-align: left;
  font: inherit;
  color: inherit;
  background: transparent;
  border: 0;
  border-radius: var(--imc-radius);
  padding: 5px 8px;
}

.item.link {
  cursor: pointer;
}

.item.link:hover {
  background: var(--imc-accent-soft);
}

.item.link .label {
  color: var(--imc-accent);
}

.item.is-emphasis {
  background: var(--imc-accent-soft);
}

.label {
  font-weight: 600;
}

.detail {
  font-size: 12px;
}
</style>
