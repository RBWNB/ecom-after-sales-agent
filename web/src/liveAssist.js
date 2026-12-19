import { ref, watch } from 'vue'
import { portalRequest } from './portalTransport.js'

// 首包可能只含一页历史。以首次连接时的高水位隔开历史回放和实时消息。
export function liveSource(packet, cursor, replayThrough) {
  const event = packet.events.at(-1)
  if (!packet.assist_enabled || packet.handoff.status !== 'ACTIVE' || cursor <= replayThrough
    || cursor !== packet.handoff.last_seq || event?.seq !== cursor
    || event.sender_role !== 'CUSTOMER' || event.event_type !== 'MESSAGE') return null
  return { id: packet.handoff.id, seq: cursor }
}

export function useLiveAssist(source, tab, request = portalRequest, delay = 450) {
  const card = ref(null)
  function dismiss() {
    source.value = null
    card.value = null
  }
  watch(tab, dismiss, { flush:'sync' })
  watch(source, (current, _, cleanup) => {
    card.value = null
    if (!current || tab.value !== 'inbox') return
    const controller = new AbortController()
    let timer = setTimeout(() => load(false), delay)
    cleanup(() => {
      clearTimeout(timer)
      controller.abort()
    })
    async function load(refresh) {
      try {
        const result = await request('/api/handoffs/' + encodeURIComponent(current.id) + '/suggestions', {
          method:'POST', signal:controller.signal, body:{ seq:current.seq, refresh },
        })
        if (controller.signal.aborted) return
        if (result?.seq !== current.seq || !result.suggestion) return dismiss()
        if (refresh && (card.value.action !== result.suggestion.action
          || card.value.order_id !== result.suggestion.order_id)) return dismiss()
        card.value = { ...result.suggestion, ...current, mock:result.mock }
        // 仅存活的卡片复核状态。服务端分类过期即收起，不再推理。
        timer = setTimeout(() => load(true), 3000)
      } catch {
        if (!controller.signal.aborted) dismiss()
      }
    }
  }, { flush:'sync' })
  return { card, dismiss }
}
