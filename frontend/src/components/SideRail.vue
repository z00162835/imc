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
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  padding: 10px 6px;
}

.brand {
  color: #fff;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-align: center;
  padding: 8px 0 14px;
}

.entry {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 9px 0;
  border-radius: 8px;
  color: #9aa6b8;
  font-size: 12px;
  text-decoration: none;
}

.entry:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.06);
}

.entry.active {
  color: #fff;
  background: var(--imc-accent);
}
</style>
