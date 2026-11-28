<script setup lang="ts">
import { Connection, Grid, Location, Monitor, OfficeBuilding, TrendCharts, Warning } from '@element-plus/icons-vue'
import type { Component } from 'vue'
import { useRoute } from 'vue-router'
import type { AnyWorld } from '../api'
import { WORLD_LABEL, WORLD_PATH } from '../labels'

const route = useRoute()

const entries: { world: AnyWorld; icon: Component }[] = [
  { world: 'kanban', icon: Grid },
  { world: 'risk', icon: Warning },
  { world: 'value', icon: TrendCharts },
  { world: 'tenant', icon: OfficeBuilding },
  { world: 'site', icon: Location },
  { world: 'device', icon: Monitor },
  { world: 'agent', icon: Connection },
]
</script>

<template>
  <nav class="rail" aria-label="入口">
    <div class="brand">IMC</div>
    <router-link
      v-for="e in entries"
      :key="e.world"
      :to="WORLD_PATH[e.world]"
      class="entry"
      :class="{ active: route.path.startsWith(WORLD_PATH[e.world]) }"
    >
      <el-icon :size="20"><component :is="e.icon" /></el-icon>
      <span>{{ WORLD_LABEL[e.world] }}</span>
    </router-link>
  </nav>
</template>

<style scoped>
.rail {
  background: var(--imc-rail);
  border-right: 1px solid var(--imc-line);
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  padding: 8px 6px;
}

.brand {
  color: var(--imc-accent);
  font-weight: 700;
  text-align: center;
  padding: 10px 0 14px;
  margin: 0 4px 6px;
  font-size: 15px;
}

.entry {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 9px 0;
  border-radius: var(--imc-radius);
  color: var(--imc-muted);
  font-size: 12px;
  text-decoration: none;
}

.entry:hover {
  color: var(--imc-accent);
  background: var(--imc-accent-soft);
}

.entry.active {
  color: var(--imc-accent);
  background: var(--imc-accent-soft);
  font-weight: 600;
}
</style>
