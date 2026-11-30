<script setup lang="ts">
import { api } from '../api'
import type { Row } from '../components/ListColumn.vue'
import WorldPane from '../components/WorldPane.vue'
import { CRITICALITY_LABEL } from '../labels'

// 租户、站点、设备：主动管理的入口
const props = defineProps<{ dimension: 'tenant' | 'site' | 'device' }>()

async function loadRows(): Promise<Row[]> {
  const objects = await api.objects(props.dimension)
  // 设备接口带 tenant_name。还没带上时，用站点列表把租户补上
  const tenantBySite = new Map<string, string>()
  if (props.dimension === 'device' && objects.some((o) => !o.tenant_name)) {
    for (const site of await api.objects('site')) tenantBySite.set(site.name, site.parent_name)
  }
  return objects.map((o) => {
    const tags: Row['tags'] = []
    if (o.criticality) {
      tags.push({ text: `${CRITICALITY_LABEL[o.criticality]}站点`, type: o.criticality === 'core' ? 'primary' : 'info' })
    }
    if (o.open_risks) tags.push({ text: `${o.open_risks} 条风险`, type: 'danger' })
    if (o.open_values) tags.push({ text: `${o.open_values} 个机会`, type: 'success' })
    if (o.leads) tags.push({ text: `${o.leads} 条线索`, type: 'warning' })
    const tenant = o.tenant_name || tenantBySite.get(o.parent_name) || ''
    const place = tenant ? `${tenant} · ${o.parent_name}` : o.parent_name
    return {
      id: o.id,
      title: o.name,
      subtitle: props.dimension === 'device' ? '' : o.parent_name,
      section: props.dimension === 'device' ? place : undefined,
      site: props.dimension === 'device' ? o.parent_name : undefined,
      risks: props.dimension === 'device' ? o.open_risks : undefined,
      tenant: props.dimension === 'tenant' ? o.name : tenant || undefined,
      tags,
    }
  })
}
</script>

<template>
  <WorldPane :key="dimension" :world="dimension" :load-rows="loadRows" />
</template>
