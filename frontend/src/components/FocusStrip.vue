<script setup lang="ts">
import { Aim } from '@element-plus/icons-vue'

// answer 是按当前事实的回答；这一轮之后事实变了，它是重算出来的，并标出「事实已变化」。
// latest 为假：正在按轮查看对话里较早的一轮，不是主体的当前焦点（SPEC 第 9.4 节）
defineProps<{ focus: { text: string; answer: string; changed: boolean; latest: boolean } }>()
defineEmits<{ reset: []; latest: [] }>()
</script>

<template>
  <div class="strip" role="status">
    <el-icon :size="18"><Aim /></el-icon>
    <div class="body">
      <div class="said">
        你问：{{ focus.text }}
        <el-tag v-if="!focus.latest" size="small" type="info" effect="plain" disable-transitions title="这是对话里较早的一轮回答；在这里再问一句，会接着这一轮往下问">
          不是最新一轮
        </el-tag>
        <el-tag v-if="focus.changed" size="small" type="warning" effect="plain" disable-transitions title="这一轮之后事实变了，下面是按当前事实重新给出的回答">
          事实已变化
        </el-tag>
      </div>
      <div>{{ focus.answer }}</div>
    </div>
    <el-button v-if="!focus.latest" size="small" type="primary" plain @click="$emit('latest')">回到最新</el-button>
    <el-button size="small" @click="$emit('reset')">恢复默认</el-button>
  </div>
</template>

<style scoped>
.strip {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: var(--imc-accent-soft);
  border: 1px solid #c6d8fb;
  border-radius: 8px;
  color: #1d3f8f;
  flex-shrink: 0;
}

.body {
  flex: 1;
  min-width: 0;
}

.said {
  font-weight: 600;
}
</style>
