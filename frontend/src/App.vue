<script setup lang="ts">
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { onMounted, ref } from 'vue'
import AicoBar from './components/AicoBar.vue'
import SideRail from './components/SideRail.vue'
import TopBar from './components/TopBar.vue'
import { useWorkbench } from './stores/workbench'

const wb = useWorkbench()
const error = ref('')

onMounted(async () => {
  try {
    await wb.init()
  } catch {
    error.value = '连不上后端。请先在 backend 目录启动服务（见 README）。'
  }
})
</script>

<template>
  <el-config-provider :locale="zhCn">
    <div v-if="wb.ready" class="app">
      <SideRail />
      <div class="work">
        <TopBar />
        <AicoBar />
        <main class="view">
          <router-view />
        </main>
      </div>
    </div>
    <div v-else class="boot">{{ error || '正在载入…' }}</div>
  </el-config-provider>
</template>

<style scoped>
.app {
  display: grid;
  grid-template-columns: 84px minmax(0, 1fr);
  height: 100%;
}

.work {
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
  min-width: 0;
  height: 100vh;
}

.view {
  min-height: 0;
  padding: 4px 20px 20px;
}

.boot {
  display: grid;
  place-items: center;
  height: 100%;
  color: var(--imc-muted);
}
</style>
