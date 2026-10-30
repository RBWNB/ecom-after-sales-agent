import { computed, ref } from 'vue'
import { createFaqRequestTracker, createFaqTransport, FaqApiError } from './faqTransport.js'

export function useFaqMaintenance({ fetchImpl = globalThis.fetch, makeId } = {}) {
  const transport = createFaqTransport(fetchImpl)
  const requests = createFaqRequestTracker(makeId)
  const items = ref([])
  const selected = ref(null)
  const selectedId = ref('')
  const mode = ref('detail')
  const total = ref(0)
  const nextOffset = ref(null)
  const includeDeleted = ref(true)
  const syncEnabled = ref(false)
  const loading = ref(false)
  const detailLoading = ref(false)
  const busy = ref(false)
  const error = ref('')
  const detailError = ref('')
  const mutationError = ref('')
  const notice = ref('')
  const unavailable = ref(false)
  const known = new Map()
  let listGeneration = 0
  let selectionGeneration = 0
  let disposed = false
  let active = true

  function remember(item) {
    const old = known.get(item.faq_id)
    const oldRevision = Number(old?.desired_revision || 0)
    const revision = Number(item.desired_revision || 0)
    const olderTime = old?.updated_at && item.updated_at && Date.parse(item.updated_at) < Date.parse(old.updated_at)
    const value = old && (revision < oldRevision || (revision === oldRevision && olderTime)) ? old : item
    known.set(item.faq_id, value)
    return value
  }

  function update(item) {
    const value = remember(item)
    const index = items.value.findIndex(entry => entry.faq_id === value.faq_id)
    if (index >= 0) items.value[index] = value
    if (selectedId.value === value.faq_id) selected.value = value
    return value
  }

  async function select(id, { quiet = false } = {}) {
    if (disposed) return false
    const generation = ++selectionGeneration
    selectedId.value = id
    mode.value = 'detail'
    selected.value = known.get(id) || null
    detailError.value = ''
    mutationError.value = ''
    if (!quiet) detailLoading.value = true
    try {
      const item = await transport.detail(id)
      if (disposed || generation !== selectionGeneration || !active) return false
      selected.value = remember(item)
      unavailable.value = false
      return true
    } catch (failure) {
      if (disposed || generation !== selectionGeneration || !active) return false
      detailError.value = failure.message
      if (failure.status === 503) unavailable.value = true
      return false
    } finally {
      if (!disposed && generation === selectionGeneration) detailLoading.value = false
    }
  }

  async function refresh({ append = false, quiet = false } = {}) {
    if (disposed || !active || (append && nextOffset.value === null)) return false
    const generation = ++listGeneration
    loading.value = true
    if (!quiet) error.value = ''
    try {
      const page = await transport.list({ offset: append ? nextOffset.value : 0, includeDeleted: includeDeleted.value })
      if (disposed || generation !== listGeneration || !active) return false
      const incoming = page.items.map(remember)
      if (append) {
        const map = new Map(items.value.map(item => [item.faq_id, item]))
        for (const item of incoming) map.set(item.faq_id, item)
        items.value = [...map.values()]
      } else items.value = incoming
      total.value = page.total
      nextOffset.value = page.next_offset
      syncEnabled.value = page.sync_enabled
      unavailable.value = false
      error.value = ''
      if (mode.value !== 'create') {
        const id = selectedId.value || items.value[0]?.faq_id
        if (id) await select(id, { quiet })
      }
      return true
    } catch (failure) {
      if (disposed || generation !== listGeneration || !active) return false
      error.value = failure.message
      if (failure.status === 503) unavailable.value = true
      return false
    } finally {
      if (!disposed && generation === listGeneration) loading.value = false
    }
  }

  function startCreate() {
    if (disposed || busy.value || unavailable.value) return false
    ++selectionGeneration
    selectedId.value = ''
    selected.value = null
    mode.value = 'create'
    detailLoading.value = false
    detailError.value = mutationError.value = notice.value = ''
    return true
  }

  async function create(draft) {
    if (disposed || busy.value || unavailable.value) return false
    if (!draft?.confirmed) { mutationError.value = '请先核对内容并确认演示用途。'; return false }
    busy.value = true
    mutationError.value = ''
    notice.value = ''
    const generation = selectionGeneration
    try {
      const item = remember(await transport.create(requests.request(draft)))
      if (disposed) return false
      requests.clear()
      if (!items.value.some(entry => entry.faq_id === item.faq_id)) items.value.unshift(item)
      // A hidden cached form is still this same create attempt. A completed
      // save must not leave it looking unsaved and invite a new operation.
      if (generation === selectionGeneration || (mode.value === 'create' && !selectedId.value)) {
        selectedId.value = item.faq_id
        selected.value = item
        mode.value = 'detail'
      }
      notice.value = '内容已保存；完成索引后才会用于回答。'
      await refresh({ quiet: true })
      return true
    } catch (failure) {
      if (disposed) return false
      mutationError.value = !failure.status || failure.status >= 500
        ? '保存结果尚未确认。请保留当前内容重试，系统会沿用本次请求。'
        : failure.message
      if (failure.status === 503) {
        unavailable.value = true
        mutationError.value = failure.message
      }
      return false
    } finally { if (!disposed) busy.value = false }
  }

  async function mutate(action) {
    if (disposed || busy.value || unavailable.value || !selected.value) return false
    const id = selectedId.value
    if (action === 'remove' && selected.value.deleted) return false
    busy.value = true
    mutationError.value = ''
    notice.value = ''
    try {
      const item = await transport[action](id)
      if (disposed) return false
      update(item)
      notice.value = action === 'remove' ? '此内容已失效，不再供新的政策检索使用；索引清理状态会继续更新。'
        : '已请求核对原记录的同步状态。'
      return true
    } catch (failure) {
      if (disposed) return false
      mutationError.value = !failure.status || failure.status >= 500
        ? `${action === 'remove' ? '删除' : '同步'}结果尚未确认，请刷新记录状态后重试。`
        : failure.message
      if (failure instanceof FaqApiError && failure.status === 503) {
        unavailable.value = true
        mutationError.value = failure.message
      }
      return false
    } finally { if (!disposed) busy.value = false }
  }

  function setActive(value) {
    active = value
    if (!active) {
      ++listGeneration
      ++selectionGeneration
      loading.value = detailLoading.value = false
    }
  }

  return {
    items, selected, selectedId, mode, total, nextOffset, includeDeleted, syncEnabled,
    loading, detailLoading, busy, error, detailError, mutationError, notice, unavailable,
    hasPending: computed(() => items.value.some(item => ['PENDING', 'RUNNING', 'RETRY_WAIT'].includes(item.sync_state))),
    select, refresh, startCreate, create, remove: () => mutate('remove'), retry: () => mutate('retry'), setActive,
    dispose() { disposed = true; ++listGeneration; ++selectionGeneration },
  }
}
