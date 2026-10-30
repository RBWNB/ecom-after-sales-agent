const draftFields = ['title', 'category', 'questions', 'answer', 'tags', 'source_name', 'source_location', 'version']
const sourceFields = [
  'faq_id', ...draftFields, 'content_version', 'content_hash', 'synthetic', 'review_status',
  'active', 'deleted', 'desired_revision', 'synced_revision', 'index_fingerprint', 'sync_state',
  'safe_error_code', 'attempts', 'effective', 'sync_enabled', 'created_at', 'updated_at', 'deleted_at',
]

const errorMessages = {
  FAQ_MAINTENANCE_UNAVAILABLE: 'FAQ 维护暂不可用，请确认业务服务已启用数据库模式。',
  SYNC_CONFIRMATION_PENDING: '同步结果尚待核对，可刷新状态或使用原记录重试。',
  INDEX_CONFIGURATION_ERROR: '索引配置暂不可用，请检查配置后重试。',
  INDEX_RECEIPT_MISMATCH: '同步结果未能确认，请刷新状态后重试。',
  INDEX_SYNC_REJECTED: '本次同步未获确认，请刷新状态后重试。',
}

export class FaqApiError extends Error {
  constructor(status = 0, code = '') {
    const fallback = status === 400 ? '请核对必填内容并明确确认演示用途。'
      : status === 404 ? '该 FAQ 不存在，请刷新列表。'
        : status === 409 ? '记录或请求内容已变化，请刷新后重试。'
          : status === 503 ? errorMessages.FAQ_MAINTENANCE_UNAVAILABLE
            : '暂时无法读取服务结果，请稍后刷新。'
    super(errorMessages[code] || fallback)
    this.name = 'FaqApiError'
    this.status = status
    this.code = Object.hasOwn(errorMessages, code) ? code : ''
  }
}

export function normalizedFaqDraft(draft) {
  return {
    ...Object.fromEntries(draftFields.map(key => [key, String(draft?.[key] ?? '').replace(/\r\n?/g, '\n').trim()])),
    confirmed: draft?.confirmed === true,
  }
}

export function emptyFaqDraft() {
  return {
    title: '', category: '', questions: '', answer: '', tags: '',
    source_name: '维护者录入（演示）', source_location: 'FAQ 维护页', version: 'demo-policy-v0.1', confirmed: false,
  }
}

export function createFaqRequestTracker(makeId = () => globalThis.crypto.randomUUID()) {
  let previous = ''
  let id = ''
  return {
    request(draft) {
      const payload = normalizedFaqDraft(draft)
      const fingerprint = JSON.stringify(payload)
      if (!id || fingerprint !== previous) {
        id = makeId()
        previous = fingerprint
      }
      return { request_id: id, ...payload }
    },
    clear() { previous = ''; id = '' },
  }
}

export function publicFaq(value) {
  if (!value || typeof value !== 'object' || typeof value.faq_id !== 'string' || !value.faq_id) {
    throw new FaqApiError()
  }
  return Object.fromEntries(sourceFields.filter(key => value[key] !== undefined
    && (value[key] === null || ['string', 'number', 'boolean'].includes(typeof value[key])))
    .map(key => [key, value[key]]))
}

export function faqSyncLabel(item) {
  if (!item) return '状态待核对'
  if (item.deleted) {
    if (item.sync_state === 'READY') return '已删除，清理完成'
    if (item.safe_error_code === 'SYNC_CONFIRMATION_PENDING') return '已失效，清理结果待核对'
    if (item.sync_state === 'FAILED') return '已失效，清理待重试'
    return '已失效，清理中'
  }
  if (item.safe_error_code === 'SYNC_CONFIRMATION_PENDING') return '同步结果待核对'
  if (item.effective === true && item.sync_state === 'READY') return '已生效'
  if (item.sync_state === 'RUNNING') return '同步中'
  if (item.sync_state === 'RETRY_WAIT') return '等待重试'
  if (item.sync_state === 'FAILED') return '同步失败'
  if (item.sync_state === 'READY') return '状态待核对'
  return '已保存，待索引'
}

export function faqSyncReason(item) {
  return errorMessages[item?.safe_error_code] || ''
}

export function canRetryFaq(item) {
  return Boolean(item && (item.sync_state === 'FAILED' || item.sync_state === 'RETRY_WAIT'))
}

async function readFaqResponse(response) {
  let body
  try { body = await response.json() } catch { throw new FaqApiError(response.status) }
  if (!response.ok) throw new FaqApiError(response.status, body?.code || body?.safe_error_code)
  return body
}

export function createFaqTransport(fetchImpl = globalThis.fetch) {
  async function request(path, options = {}) {
    let response
    try { response = await fetchImpl(path, options) } catch { throw new FaqApiError() }
    return readFaqResponse(response)
  }
  async function write(path, method, body) {
    return publicFaq(await request(path, {
      method,
      ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    }))
  }
  return {
    async list({ offset = 0, limit = 20, includeDeleted = true } = {}) {
      const params = new URLSearchParams({ offset: String(offset), limit: String(limit), include_deleted: String(includeDeleted) })
      const body = await request(`/api/faqs?${params}`)
      if (!Array.isArray(body?.items) || !Number.isInteger(body.total) || body.total < 0) throw new FaqApiError()
      return { items: body.items.map(publicFaq), total: body.total,
        next_offset: Number.isInteger(body.next_offset) && body.next_offset >= 0 ? body.next_offset : null,
        sync_enabled: body.sync_enabled === true }
    },
    async detail(id) { return publicFaq(await request(`/api/faqs/${encodeURIComponent(id)}`)) },
    create(payload) { return write('/api/faqs', 'POST', payload) },
    remove(id) { return write(`/api/faqs/${encodeURIComponent(id)}`, 'DELETE') },
    retry(id) { return write(`/api/faqs/${encodeURIComponent(id)}/sync-retry`, 'POST') },
  }
}
