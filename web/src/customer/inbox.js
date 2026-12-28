import { computed, shallowRef, ref } from 'vue'
import { portalRequest } from '../portalTransport.js'

const path = '/api/customer/inbox'
const key = p => p.source_type + ':' + p.source_id

// 每次进入只冻结一次全店快照。后续轮询只能确认当前会话实际显示过的回复。
export function createInbox(request = portalRequest, visible = () => !document.hidden, onIncoming = () => {}) {
  const items = shallowRef(null)
  const error = ref('')
  const unread = computed(() => items.value?.some(row => row.unread) ?? false)
  let visit, version=0, stopped=false
  const snapshot = shop => items.value?.find(row => row.shop_id===shop)?.read_snapshot ?? []

  // 保留各消息源的最高序号，已读回执和重复轮询都不会再次响铃。
  const latest = new Map()
  let silent = true
  function silenceNext() { silent = true }
  function remember(p) {
    if (!Number.isSafeInteger(p.sequence) || p.sequence <= (latest.get(key(p)) ?? 0)) return false
    latest.set(key(p),p.sequence)
    return true
  }
  // 实时回复与收件箱共享提醒去重，提醒不代表用户已读。
  function liveReply(thread,sequence) {
    if (stopped || !thread) return
    if (remember({source_type:'AI',source_id:thread,sequence}) && visible()) onIncoming('AI')
  }
  function apply(data) {
    if (!Array.isArray(data?.items)) throw new Error('invalid inbox')
    let incoming
    for (const row of data.items) {
      for (const p of row.read_snapshot ?? []) {
        if (remember(p)) incoming ??= p.source_type
      }
    }
    if (incoming && !silent && visible()) onIncoming(incoming)
    silent = !visible()
    items.value = data.items
    error.value = ''
  }

  async function confirm(current) {
    if (!current?.ready || current!==visit || current.loading || current.writing || stopped || !visible()) return
    const positions = []
    for (const p of snapshot(current.shop)) {
      const initial = current.initial.get(key(p)) ?? 0
      const shown = current.seen.has(p.thread_id + '/' + (p.event_id || 'ai:' + p.sequence))
      const sequence = shown ? p.sequence : Math.min(initial,p.sequence)
      if (sequence>0) positions.push({source_type:p.source_type,source_id:p.source_id,sequence})
    }
    if (!positions.length) return
    current.writing = true
    const ticket = ++version
    try {
      for (let i=0;i<positions.length;i+=500) {
        if (current!==visit || !visible() || stopped) return
        const data = await request(path+'/read',{method:'POST',body:{
          shop_id:current.shop,read_snapshot:positions.slice(i,i+500),
        }})
        if (current!==visit || stopped) return
        apply(data)
      }
      current.initial.clear()
    } catch (e) {
      if (ticket===version) error.value='已读状态暂未同步，请稍后重试。'
      if (e.status===409) current.initial.clear()
    } finally {
      current.writing = false
      if (current.again && current===visit) {
        current.again = false
        void refresh()
      }
    }
  }

  async function refresh() {
    if (stopped || !visible()) return
    const current = visit
    if (current?.writing || current?.loading) {
      current.again=true
      return
    }
    const ticket = ++version
    if (current) current.loading=true
    try {
      const data = await request(path)
      if (ticket!==version) return
      apply(data)
      if (current?.entering) {
        current.initial = new Map(snapshot(current.shop).map(p=>[key(p),p.sequence]))
      }
    } catch {
      if (ticket===version) error.value='未读状态暂时无法同步，请稍后重试。'
    } finally {
      if (current && current===visit) {
        current.entering=false
        current.loading=false
        await confirm(current)
        if (current.again && current===visit && !current.writing) {
          current.again=false
          void refresh()
        }
      }
    }
  }

  function enter(shop) {
    ++version
    // 后台打开时不把稍后恢复前台的整店状态当成进入瞬间的快照。
    visit = shop ? {shop,initial:new Map(snapshot(shop).map(p=>[key(p),p.sequence])),
      seen:new Set(),entering:visible(),ready:false} : null
    return refresh()
  }
  function loaded(shop) {
    if (shop!==visit?.shop) return
    visit.ready=true
    return confirm(visit)
  }
  function displayed(thread, ids) {
    if (!visit || !visible() || !thread) return
    const fresh = ids.map(id=>thread+'/'+id).filter(id=>!visit.seen.has(id))
    if (!fresh.length) return
    fresh.forEach(id=>visit.seen.add(id))
    return refresh()
  }
  function dispose() {
    stopped=true
    visit=null
    ++version
  }
  return { liveReply, silenceNext, items, unread, error, enter, loaded, displayed, refresh, dispose }
}
