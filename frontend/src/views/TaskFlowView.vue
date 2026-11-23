<script setup lang="ts">
import { api } from '../api'
import type { Row } from '../components/ListColumn.vue'
import WorldPane from '../components/WorldPane.vue'
import { cardTags, leadKey, STATUS_LABEL, statusTag, whereOf } from '../labels'

// 风险、价值：按主业务流进入的任务处理入口
const props = defineProps<{ flow: 'risk' | 'value' }>()

async function loadRows(): Promise<Row[]> {
  // 价值入口的列表分两段：任务，和还没有转化成任务的线索池
  const [cards, leads] = await Promise.all([api.tasks(props.flow), props.flow === 'value' ? api.leads() : []])
  const sectioned = props.flow === 'value'
  const rows: Row[] = cards.map((c) => {
    const tags: Row['tags'] = [{ text: STATUS_LABEL[c.status], type: statusTag(c.status) }, ...cardTags(c)]
    return { id: c.id, title: c.title, subtitle: whereOf(c), tags, done: c.status === 'done', section: sectioned ? '任务' : undefined }
  })
  for (const l of leads) {
    rows.push({
      id: leadKey(l.id),
      title: l.title,
      subtitle: `${l.site_name} · 商机得分 ${l.score}`,
      tags: [
        { text: '线索', type: 'warning' },
        { text: `${l.grade} 级`, type: 'info' },
      ],
      section: '线索池',
    })
  }
  return rows
}
</script>

<template>
  <WorldPane :key="flow" :world="flow" :load-rows="loadRows" />
</template>
