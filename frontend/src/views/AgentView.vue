<script setup lang="ts">
import { api } from '../api'
import type { Row } from '../components/ListColumn.vue'
import ReportDesk from '../components/ReportDesk.vue'
import WorldPane from '../components/WorldPane.vue'

// Agent 集群的语义世界：列表来自成员注册表
async function loadRows(): Promise<Row[]> {
  const agents = await api.agents()
  return agents.map((a) => ({
    id: a.id,
    title: a.name,
    subtitle: a.description,
    tags: [{ text: a.layer_label, type: a.layer === 'master' ? 'primary' : 'info' }],
  }))
}
</script>

<template>
  <WorldPane world="agent" :load-rows="loadRows">
    <template #extra="{ situation }">
      <ReportDesk v-if="String(situation.subject.id) === 'analysis'" />
    </template>
  </WorldPane>
</template>
