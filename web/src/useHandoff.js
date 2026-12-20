import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { liveSource } from './liveAssist.js'
import { portalRequest } from './portalTransport.js'

/** 单连接保留已确认的序号；丢失回执时沿用原消息编号重发。 */
export function useHandoff(profile, threadId, onError, onHistory, orderId) {
  const customer = profile?.role === 'CUSTOMER'
  const operator = profile?.role === 'AGENT'
  const active = ref(null)
  const queue = ref([])
  const queueOnline = ref(false)
  const events = ref([])
  const pending = ref(null)
  const connected = ref(false)
  const context = ref([])
  const assistSource = ref(null)
  let socket, queueSocket, retry, queueRetry, scan, queuedHistory
  let generation = 0
  let stopped = false
  let requestKey
  let cursor = 0
  const live = computed(() => ['WAITING', 'ACTIVE'].includes(active.value?.status))

  function closeRoom() {
    assistSource.value = null
    generation++
    clearTimeout(retry)
    socket?.close()
    socket = null
    connected.value = false
    events.value = []
    context.value = []
    pending.value = null
    cursor = 0
    active.value = null
  }

  function url(params) {
    const target = new URL('/api/handoffs/ws', location.href)
    target.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    target.search = new URLSearchParams(params)
    return target
  }

  function historyChanged() {
    clearTimeout(queuedHistory)
    queuedHistory = setTimeout(() => onHistory?.(), 100)
  }

  function connectRoom(room) {
    if (active.value?.id !== room.id) closeRoom()
    active.value = room
    if (socket || !live.value || stopped) return
    const revision = generation
    const ws = new WebSocket(url({ id: room.id, after: cursor }))
    let replayThrough = cursor
    socket = ws
    ws.onmessage = ({ data }) => {
      if (revision !== generation || socket !== ws) return
      const packet = JSON.parse(data)
      if (packet.ack === pending.value?.client_id && packet.ack) pending.value = null
      if (!packet.handoff) return
      const first = !connected.value
      if (first) replayThrough = packet.handoff.last_seq
      const before = cursor
      connected.value = true
      active.value = packet.handoff
      for (const event of packet.events) {
        if (event.seq <= cursor) continue
        if (event.seq !== cursor + 1) { ws.close(); return }
        events.value.push(event)
        cursor = event.seq
        if (event.client_id && event.client_id === pending.value?.client_id) pending.value = null
      }
      if (operator && cursor > before) assistSource.value = liveSource(packet, cursor, replayThrough)
      if (!live.value) assistSource.value = null
      if (first && live.value && pending.value) ws.send(JSON.stringify(pending.value))
      if (packet.events.length && customer) historyChanged()
      if (!live.value) ws.close()
    }
    ws.onclose = () => {
      if (revision !== generation || socket !== ws) return
      assistSource.value = null
      connected.value = false
      socket = null
      if (live.value && !stopped) retry = setTimeout(async () => {
        try {
          // HTTP 路径也处理过期登录；已撤销参与资格时立即清空对应窗口。
          const page = await portalRequest('/api/handoffs/' + room.id + '/events?after_seq=' + cursor)
          if (revision === generation) connectRoom(page.handoff)
        } catch (error) {
          if (revision !== generation || stopped) return
          if ([401, 403, 404].includes(error.status)) closeRoom()
          else connectRoom(room)
        }
      }, 800)
    }
  }

  async function sync() {
    if (!customer || !threadId.value) return
    const thread = threadId.value
    const revision = generation
    const room = await portalRequest('/api/handoffs/current?thread_id=' + encodeURIComponent(thread))
    if (thread !== threadId.value || revision !== generation || stopped) return
    if (room.id) connectRoom(room)
    else if (live.value) { closeRoom(); historyChanged() }
  }

  async function request() {
    const thread = threadId.value
    if (!thread) return
    requestKey ||= crypto.randomUUID()
    const room = await portalRequest('/api/handoffs', {
      method: 'POST', headers:orderId ? {'X-After-Sales-Order':orderId} : {}, body: { thread_id: thread, request_id: requestKey },
    })
    if (thread !== threadId.value) return
    requestKey = null
    connectRoom(room)
    historyChanged()
  }

  function connectQueue() {
    if (!operator || stopped) return
    const ws = new WebSocket(url({}))
    queueSocket = ws
    ws.onmessage = ({ data }) => {
      if (queueSocket !== ws) return
      const rows = JSON.parse(data).queue
      if (rows) { queue.value = rows; queueOnline.value = true }
    }
    ws.onclose = () => {
      queueOnline.value = false
      if (!stopped) queueRetry = setTimeout(() => {
        portalRequest('/api/handoffs/queue').then(rows => { queue.value = rows; connectQueue() })
          .catch(error => {
            if ([401, 403].includes(error.status)) queue.value = []
            else connectQueue()
          })
      }, 800)
    }
  }

  async function action(id, name) {
    const room = await portalRequest('/api/handoffs/' + id + '/' + name, { method: 'POST' })
    if (name === 'claim') {
      connectRoom(room)
      const details = await portalRequest('/api/handoffs/' + id + '/context')
      if (active.value?.id === id) context.value = details
    } else {
      assistSource.value = null
      active.value = room
      if (customer) historyChanged()
    }
  }

  function send(text) {
    if (!connected.value || socket?.readyState !== WebSocket.OPEN || !live.value || pending.value || !text.trim()) return false
    pending.value = { client_id: crypto.randomUUID(), content: text.trim() }
    socket.send(JSON.stringify(pending.value))
    return true
  }

  if (customer) {
    watch(threadId, () => {
      closeRoom()
      requestKey = null
      sync().catch(error => onError(error.message))
    }, { immediate: true, flush: 'sync' })
    scan = setInterval(() => sync().catch(() => {}), 4000)
  }
  if (operator) connectQueue()
  onBeforeUnmount(() => {
    stopped = true
    clearInterval(scan)
    clearTimeout(queueRetry)
    clearTimeout(queuedHistory)
    queueSocket?.close()
    closeRoom()
  })
  return { active, live, assistSource, queue, queueOnline, events, context, connected, pending, sync, request, action, send }
}
