<script setup lang="ts">
import { ArrowDown } from '@element-plus/icons-vue'
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ApiError, type Card, type DemoEvent } from '../api'
import { linkPath, whereOf } from '../labels'
import { useAico } from '../stores/aico'
import { useWorkbench } from '../stores/workbench'

const wb = useWorkbench()
const aico = useAico()
const router = useRouter()
const events = ref<DemoEvent[]>([])

async function loadEvents(visible: boolean) {
  if (visible) events.value = await api.demoEvents()
}

async function trigger(id: string) {
  const event = events.value.find((e) => e.id === id)
  try {
    const result = await api.triggerEvent(id)
    wb.bump()
    const cause = `起因：${event?.name ?? id}。点击查看。`
    const notify = (task: Card, title: string, message: string) => {
      const n = ElNotification({
        title,
        message: `${message}${cause}`,
        type: task.flow === 'risk' ? 'warning' : 'success',
        duration: 10000,
        onClick: () => {
          router.push(linkPath({ world: task.flow, id: task.id }))
          n.close()
        },
      })
    }
    const kind = (task: Card) => (task.flow === 'risk' ? '风险任务' : '价值任务')
    // 三种情况：几条任务合成了一条模式任务、推送了新任务、新事态并入了已有任务
    for (const task of result.new_tasks) {
      const absorbed = result.absorbed_tasks.filter((t) => t.merged_into === task.id)
      if (absorbed.length) {
        const names = absorbed.map((t) => t.subject_name).join('、')
        notify(
          task,
          `AICO 把同类事态合成了一条模式${kind(task)}`,
          `${task.title}（${whereOf(task)}）。${names}的点状任务已并入。`,
        )
      } else {
        notify(task, `AICO 推送了一条${kind(task)}`, `${task.title}（${whereOf(task)}）。`)
      }
    }
    for (const task of result.merged_tasks) {
      notify(task, `AICO 把新事态并入了已有的${kind(task)}`, `${task.title}（${whereOf(task)}）。`)
    }
    if (result.leads) ElMessage.info(`发现 ${result.leads} 个 C 级机会，已进入线索池，等经理决定是否转化。`)
    if (!result.new_tasks.length && !result.merged_tasks.length && !result.leads) {
      ElMessage.info('事实已变化，但没有你能看到的新任务。')
    }
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '触发失败')
  }
}

async function resetDemo() {
  try {
    await ElMessageBox.confirm('世界会回到种子状态，全部任务进度和对话都会清空。', '重置演示', {
      confirmButtonText: '重置',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  await api.demoReset()
  await aico.load(wb.context.world)
  wb.bump()
  router.push('/kanban')
  ElMessage.success('已重置到种子状态')
}
</script>

<template>
  <header class="top">
    <div class="title">
      <strong>IMC</strong>
      <span class="muted">设备管理云 · Agentic 原型</span>
    </div>
    <div class="actions">
      <el-dropdown trigger="click" @visible-change="loadEvents" @command="trigger">
        <el-button>
          模拟事件<el-icon class="el-icon--right"><ArrowDown /></el-icon>
        </el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="e in events" :key="e.id" :command="e.id" :disabled="!e.available">
              <el-tag size="small" :type="e.flow === 'risk' ? 'warning' : 'success'" class="flow">
                {{ e.flow === 'risk' ? '风险线' : '价值线' }}
              </el-tag>
              {{ e.name }}
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <el-button @click="resetDemo">重置演示</el-button>
      <el-select
        :model-value="wb.userId ?? undefined"
        class="identity"
        aria-label="当前身份"
        @update:model-value="(id: number) => wb.setUser(id)"
      >
        <el-option v-for="u in wb.users" :key="u.id" :value="u.id" :label="`${u.name} · ${u.org_name}`">
          <span>{{ u.name }}</span>
          <span class="muted option-note">{{ u.org_name }} · {{ u.title }}</span>
        </el-option>
      </el-select>
    </div>
  </header>
</template>

<style scoped>
.top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 52px;
  padding: 0 20px;
  background: #fff;
  border-bottom: 1px solid var(--imc-line);
}

.title {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.identity {
  width: 190px;
}

.flow {
  margin-right: 8px;
}

.option-note {
  margin-left: 10px;
  font-size: 12px;
}
</style>
