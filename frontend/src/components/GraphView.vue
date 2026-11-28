<script setup lang="ts">
import {
  ConnectionMode,
  MarkerType,
  VueFlow,
  type Edge,
  type EdgeTypesObject,
  type Node,
  type NodeTypesObject,
} from '@vue-flow/core'
import { computed, markRaw } from 'vue'
import type { Emphasis, Graph } from '../api'
import GraphEdge from './GraphEdge.vue'
import GraphNode from './GraphNode.vue'

const props = defineProps<{ graph: Graph; emphasis: Emphasis | null; mode: 'topology' | 'cluster' }>()

const nodeTypes = { imc: markRaw(GraphNode) } as unknown as NodeTypesObject
const edgeTypes = { imc: markRaw(GraphEdge) } as unknown as EdgeTypesObject

const NOTE: Record<string, string> = {
  firewall: '防火墙',
  switch: '交换机',
  ac: '无线控制器',
  ap: 'AP',
  master: 'master agent',
  business: '业务线',
  perception: '感知和处置',
  world: '对象 · 关系 · 事实',
  user: '审核',
  tenant: '租户',
  site: '站点',
}
// 设备的角色；站点节点的 role 是它的关键性
const ROLE: Record<string, string> = {
  edge: '出口',
  core: '核心',
  access: '接入',
  controller: '',
  important: '重要',
  general: '一般',
}

/** 把节点分到行里：站点拓扑按上下游层级，集群图按成员所在的层。 */
const rows = computed<string[][]>(() => {
  const { nodes, edges } = props.graph
  if (props.mode === 'cluster') {
    const builders = new Set(edges.filter((e) => e.target === 'world').map((e) => e.source))
    const pick = (test: (n: (typeof nodes)[number]) => boolean) => nodes.filter(test).map((n) => n.id)
    return [
      pick((n) => n.kind === 'user'),
      pick((n) => n.kind === 'master'),
      pick((n) => n.kind === 'business'),
      pick((n) => n.kind === 'perception' && !builders.has(n.id)),
      [...pick((n) => builders.has(n.id)), ...pick((n) => n.kind === 'world')],
    ].filter((r) => r.length)
  }
  // 层级 = 从出口设备到它的最长路径
  const level = new Map(nodes.map((n) => [n.id, 0]))
  for (let pass = 0; pass < nodes.length; pass++) {
    for (const e of edges) {
      const next = (level.get(e.source) ?? 0) + 1
      if (next > (level.get(e.target) ?? 0)) level.set(e.target, next)
    }
  }
  const out: string[][] = []
  for (const n of nodes) (out[level.get(n.id) ?? 0] ??= []).push(n.id)
  return out.filter(Boolean)
})

const positions = computed(() => {
  const map = new Map<string, { x: number; y: number }>()
  const rowGap = props.mode === 'cluster' ? 110 : 130
  rows.value.forEach((row, y) => {
    const gap = row.length <= 2 ? 340 : 190
    row.forEach((id, i) => map.set(id, { x: (i - (row.length - 1) / 2) * gap, y: y * rowGap }))
  })
  return map
})

const nodes = computed<Node[]>(() => {
  const focused = props.emphasis !== null && (props.emphasis.node_ids.length > 0 || props.emphasis.edge_ids.length > 0)
  return props.graph.nodes.map((n) => {
    const emphasis = props.emphasis?.node_ids.includes(n.id) ?? false
    const note = [ROLE[n.role ?? ''], NOTE[n.kind]].filter(Boolean).join('')
    return {
      id: n.id,
      type: 'imc',
      position: positions.value.get(n.id) ?? { x: 0, y: 0 },
      data: { label: n.label, note, kind: n.kind, highlight: n.highlight, emphasis, dim: focused && !emphasis && !n.highlight },
    }
  })
})

const edges = computed<Edge[]>(() => {
  const focused = props.emphasis !== null && (props.emphasis.node_ids.length > 0 || props.emphasis.edge_ids.length > 0)
  // 同一对节点之间的边（不分方向）归为一组，组内错开
  const pair = (a: string, b: string) => (a < b ? `${a}|${b}` : `${b}|${a}`)
  const groups = new Map<string, string[]>()
  for (const e of props.graph.edges) {
    const key = pair(e.source, e.target)
    groups.set(key, [...(groups.get(key) ?? []), e.id])
  }
  return props.graph.edges.map((e) => {
    const group = groups.get(pair(e.source, e.target)) ?? [e.id]
    const spread = (group.indexOf(e.id) - (group.length - 1) / 2) * 300
    const s = positions.value.get(e.source) ?? { x: 0, y: 0 }
    const t = positions.value.get(e.target) ?? { x: 0, y: 0 }
    let sourceHandle = 'b'
    let targetHandle = 't'
    if (s.y > t.y) [sourceHandle, targetHandle] = ['t', 'b']
    else if (s.y === t.y) [sourceHandle, targetHandle] = s.x < t.x ? ['r', 'l'] : ['l', 'r']
    const emphasis = props.emphasis?.edge_ids.includes(e.id) ?? false
    return {
      id: e.id,
      type: 'imc',
      source: e.source,
      target: e.target,
      sourceHandle,
      targetHandle,
      label: e.status === 'down' ? `${e.label} · 故障` : e.label,
      markerEnd: props.mode === 'cluster' ? MarkerType.ArrowClosed : undefined,
      // 偏移按固定的方向计，方向相反的两条边才会弯向两侧
      data: { offset: e.source < e.target ? spread : -spread, down: e.status === 'down', emphasis, dim: focused && !emphasis },
    }
  })
})

// 节点集合变了就重建画布，让它重新适配视图
const flowKey = computed(() => props.graph.nodes.map((n) => n.id).join(','))
</script>

<template>
  <div class="graph" :class="mode">
    <VueFlow
      :key="flowKey"
      :nodes="nodes"
      :edges="edges"
      :node-types="nodeTypes"
      :edge-types="edgeTypes"
      :connection-mode="ConnectionMode.Loose"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :elements-selectable="false"
      :zoom-on-scroll="false"
      :prevent-scrolling="false"
      :min-zoom="0.4"
      :max-zoom="1.4"
      fit-view-on-init
    />
  </div>
</template>

<style scoped>
.graph {
  height: 360px;
  border: 1px solid var(--imc-line);
  border-radius: var(--imc-radius);
  background: var(--imc-bg);
}

.graph.cluster {
  height: 470px;
}
</style>
