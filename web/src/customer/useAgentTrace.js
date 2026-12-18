import { computed } from 'vue'
import { attachTraces } from './agentTrace.js'

// 实时、断流后读取快照、重新进入会话共用同一组公开事件。历史恢复不触发工具。
export function useAgentTrace(flow, orderId) {
  return computed(() => {
    const events = flow.events.value
    const activeId = flow.streaming.value || flow.recovering.value ? flow.liveTurnId.value
      : flow.remoteRunning.value ? events.findLast(e => e.type === 'agent_started')?.turn_id : ''
    const receipts = new Map(events.filter(e => e.type === 'assistant_message' && e.turn_id
      && e.order_receipt?.order_id === orderId()).map(e => [e.turn_id, e.order_receipt]))
    const rows = flow.messages.value.map(m => ({
      id:m.id, turnId:m.turn_id, sequence:m.sequence, who:m.role === 'operator' ? 'staff' : m.role,
      snapshot:m.role === 'assistant' ? receipts.get(m.turn_id) : undefined,
      text:m.text, citations:m.citations, timestamp:m.timestamp,
    }))
    attachTraces(rows, events, activeId, flow.preview.value)
    if (flow.recovering.value || (!flow.streaming.value && flow.remoteRunning.value)) {
      const live = rows.findLast(row => row.turnId === activeId && row.trace?.status === 'running')
      if (live) live.trace.syncing = true
    }
    return rows
  })
}
