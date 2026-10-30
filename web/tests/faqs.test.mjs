import assert from 'node:assert/strict'
import test from 'node:test'
import {
  canRetryFaq, createFaqRequestTracker, createFaqTransport, emptyFaqDraft, FaqApiError,
  faqSyncLabel, faqSyncReason,
} from '../src/faqTransport.js'
import { publicCitation } from '../src/conversationTransport.js'
import { useFaqMaintenance } from '../src/useFaqMaintenance.js'

const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
const tick = () => new Promise(resolve => setImmediate(resolve))
const draft = (title = '演示保修') => ({ ...emptyFaqDraft(), title, answer: '签收后可以提交演示保修咨询。', confirmed: true })
const source = (id = 'FAQ-A', extra = {}) => ({
  faq_id: id, title: id, answer: '演示原文', version: 'demo-policy-v0.1', content_version: 1,
  content_hash: 'hash', synthetic: true, desired_revision: 1, sync_state: 'PENDING', effective: false,
  deleted: false, created_at: '2026-10-30T00:00:00Z', updated_at: '2026-10-30T00:00:00Z', ...extra,
})
const page = (items = [], extra = {}) => ({ items, total: items.length, next_offset: null, sync_enabled: true, ...extra })

test('create retries keep the same request ID and whitelist payload until its normalized content changes', () => {
  let ids = 0
  const tracker = createFaqRequestTracker(() => `request-${++ids}`)
  const first = tracker.request({ ...draft(), title: ' 演示保修 ', answer: '原文\r\n第二行', effective: true, synthetic: false, private_token: 'private' })
  const retry = tracker.request({ ...draft(), answer: '原文\n第二行' })
  assert.equal(first.request_id, retry.request_id)
  assert.equal(first.title, '演示保修')
  assert.equal(first.answer, '原文\n第二行')
  assert.equal(JSON.stringify(first).includes('private'), false)
  assert.equal(Object.hasOwn(first, 'synthetic'), false)
  const changed = tracker.request({ ...draft('新演示政策'), answer: '原文\n第二行' })
  assert.notEqual(changed.request_id, first.request_id)
  tracker.clear()
  assert.notEqual(tracker.request(draft('新演示政策')).request_id, changed.request_id)
})

test('transport only uses the Java FAQ endpoints and excludes private response fields', async () => {
  const calls = []
  const client = createFaqTransport(async (url, options = {}) => {
    calls.push([url, options])
    return json(url.startsWith('/api/faqs?') ? page([source('A')])
      : source('A', { lease_token: 'private', operation_id: 'private', body: { private: true } }))
  })
  const list = await client.list({ offset: 20, limit: 10, includeDeleted: false })
  assert.equal(list.items[0].faq_id, 'A')
  const detail = await client.detail('A/B')
  await client.remove('A/B')
  await client.retry('A/B')
  assert.deepEqual(calls.map(([url]) => url), [
    '/api/faqs?offset=20&limit=10&include_deleted=false', '/api/faqs/A%2FB',
    '/api/faqs/A%2FB', '/api/faqs/A%2FB/sync-retry',
  ])
  assert.deepEqual(calls.map(([, options]) => options.method || 'GET'), ['GET', 'GET', 'DELETE', 'POST'])
  assert.equal(JSON.stringify(detail).includes('private'), false)
})

test('API failures display stable safe messages without echoing raw service error text', async () => {
  for (const [status, code] of [[400, 'unknown'], [409, 'unknown'], [503, 'FAQ_MAINTENANCE_UNAVAILABLE']]) {
    const client = createFaqTransport(async () => json({ code, message: 'private password and stack trace' }, status))
    await assert.rejects(client.detail('A'), failure => failure instanceof FaqApiError
      && failure.status === status && !failure.message.includes('private'))
  }
  const malformed = createFaqTransport(async () => new Response('private malformed page', { status: 500 }))
  await assert.rejects(malformed.detail('A'), failure => !failure.message.includes('private'))
})

test('deletion and uncertain synchronization labels never imply that a deleted source is usable', () => {
  assert.equal(faqSyncLabel(source('A', { sync_state: 'READY', effective: true })), '已生效')
  assert.equal(faqSyncLabel(source('A', { sync_state: 'READY', effective: false })), '状态待核对')
  const deleted = source('A', { sync_state: 'READY', effective: true, deleted: true })
  assert.equal(faqSyncLabel(deleted), '已删除，清理完成')
  const unknown = source('A', { sync_state: 'FAILED', safe_error_code: 'SYNC_CONFIRMATION_PENDING' })
  assert.equal(faqSyncLabel(unknown), '同步结果待核对')
  assert.match(faqSyncReason(unknown), /尚待核对/)
  assert.equal(canRetryFaq(unknown), true)
  assert.equal(canRetryFaq(source('A', { sync_state: 'RUNNING' })), false)
  assert.equal(faqSyncReason({ safe_error_code: '<private>' }), '')
})

test('a lost create response can be retried once with the original operation while double-clicks do not dispatch', async t => {
  let resolveFirst
  const posts = []
  let ids = 0
  const client = useFaqMaintenance({ makeId: () => `id-${++ids}`, fetchImpl: async (url, options = {}) => {
    if (options.method === 'POST') {
      posts.push(JSON.parse(options.body))
      if (posts.length === 1) return new Promise(resolve => { resolveFirst = resolve })
      return json(source('created'), 202)
    }
    if (url.startsWith('/api/faqs?')) return json(page([source('created')]))
    return json(source('created'))
  } })
  t.after(() => client.dispose())
  client.startCreate()
  const first = client.create(draft())
  await tick()
  assert.equal(await client.create(draft()), false)
  resolveFirst(json({ message: 'private' }, 502))
  assert.equal(await first, false)
  assert.match(client.mutationError.value, /尚未确认/)
  client.setActive(false)
  client.setActive(true)
  assert.equal(await client.create(draft()), true)
  assert.equal(posts.length, 2)
  assert.equal(posts[0].request_id, posts[1].request_id)
  assert.equal(client.selected.value.faq_id, 'created')
  assert.match(client.notice.value, /保存/)
  assert.equal(client.selected.value.effective, false)
})

test('missing confirmation does not dispatch a create and changed content after failure gets a new request ID', async t => {
  const posts = []
  let ids = 0
  const client = useFaqMaintenance({ makeId: () => `id-${++ids}`, fetchImpl: async (url, options = {}) => {
    posts.push(JSON.parse(options.body))
    throw new TypeError('private connection failure')
  } })
  t.after(() => client.dispose())
  assert.equal(await client.create({ ...draft(), confirmed: false }), false)
  assert.equal(posts.length, 0)
  await client.create(draft())
  await client.create(draft('另一条演示政策'))
  assert.notEqual(posts[0].request_id, posts[1].request_id)
  assert.equal(client.mutationError.value.includes('private'), false)
})

test('a slow detail for the previous selection cannot replace the newly selected FAQ', async t => {
  let resolveA
  const client = useFaqMaintenance({ fetchImpl: async url => url.endsWith('/A')
    ? new Promise(resolve => { resolveA = resolve }) : json(source('B')) })
  t.after(() => client.dispose())
  const loadingA = client.select('A')
  await tick()
  await client.select('B')
  resolveA(json(source('A')))
  await loadingA
  assert.equal(client.selectedId.value, 'B')
  assert.equal(client.selected.value.faq_id, 'B')
  assert.equal(client.detailLoading.value, false)
})

test('delete failure keeps the source unmodified and asks for a state read instead of claiming deletion failed', async t => {
  const methods = []
  const client = useFaqMaintenance({ fetchImpl: async (url, options = {}) => {
    methods.push(options.method || 'GET')
    if (options.method === 'DELETE') throw new TypeError('private network failure')
    return json(source('A', { sync_state: 'READY', effective: true }))
  } })
  t.after(() => client.dispose())
  await client.select('A')
  assert.equal(await client.remove(), false)
  assert.equal(client.selected.value.deleted, false)
  assert.match(client.mutationError.value, /尚未确认/)
  assert.deepEqual(methods, ['GET', 'DELETE'])
})

test('a stale list read cannot revive a source after a successful deletion', async t => {
  let resolveList
  const client = useFaqMaintenance({ fetchImpl: async (url, options = {}) => {
    if (url.startsWith('/api/faqs?')) return new Promise(resolve => { resolveList = resolve })
    if (options.method === 'DELETE') return json(source('A', { deleted: true, desired_revision: 2, updated_at: '2026-10-30T00:01:00Z' }))
    return json(source('A', { effective: true, sync_state: 'READY' }))
  } })
  t.after(() => client.dispose())
  await client.select('A')
  const loadingList = client.refresh()
  await tick()
  await client.remove()
  resolveList(json(page([source('A', { effective: true, sync_state: 'READY' })])))
  await loadingList
  assert.equal(client.items.value[0].deleted, true)
  assert.equal(client.selected.value.deleted, true)
  assert.equal(client.selected.value.desired_revision, 2)
})

test('a mutation for the previous selection updates its row without replacing the new detail', async t => {
  let resolveDelete
  const client = useFaqMaintenance({ fetchImpl: async (url, options = {}) => {
    if (options.method === 'DELETE') return new Promise(resolve => { resolveDelete = resolve })
    return json(source(url.endsWith('/A') ? 'A' : 'B'))
  } })
  t.after(() => client.dispose())
  await client.select('A')
  const deleting = client.remove()
  await tick()
  await client.select('B')
  resolveDelete(json(source('A', { deleted: true, desired_revision: 2 })))
  await deleting
  assert.equal(client.selectedId.value, 'B')
  assert.equal(client.selected.value.faq_id, 'B')
})

test('database mode unavailable disables maintenance and later successful refresh restores it', async t => {
  let available = false
  const client = useFaqMaintenance({ fetchImpl: async () => available
    ? json(page()) : json({ code: 'FAQ_MAINTENANCE_UNAVAILABLE', message: 'private' }, 503) })
  t.after(() => client.dispose())
  assert.equal(await client.refresh(), false)
  assert.equal(client.unavailable.value, true)
  assert.equal(client.startCreate(), false)
  assert.match(client.error.value, /数据库模式/)
  available = true
  assert.equal(await client.refresh(), true)
  assert.equal(client.unavailable.value, false)
  assert.equal(client.startCreate(), true)
})

test('deactivating the cached maintenance view ignores late reads', async t => {
  let resolveList
  const client = useFaqMaintenance({ fetchImpl: async () => new Promise(resolve => { resolveList = resolve }) })
  t.after(() => client.dispose())
  const refreshing = client.refresh()
  await tick()
  client.setActive(false)
  resolveList(json(page([source('A')])))
  await refreshing
  assert.deepEqual(client.items.value, [])
  assert.equal(client.loading.value, false)
  client.setActive(true)
  assert.equal(client.startCreate(), true)
})

test('a creation completed while the maintenance view is hidden is shown as saved on return', async t => {
  let resolveCreate
  const client = useFaqMaintenance({ makeId: () => 'request-A', fetchImpl: async (url, options = {}) => {
    if (options.method === 'POST') return new Promise(resolve => { resolveCreate = resolve })
    if (url.startsWith('/api/faqs?')) return json(page([source('saved')]))
    return json(source('saved'))
  } })
  t.after(() => client.dispose())
  client.startCreate()
  const saving = client.create(draft())
  await tick()
  client.setActive(false)
  resolveCreate(json(source('saved'), 202))
  await saving
  client.setActive(true)
  await client.refresh()
  assert.equal(client.mode.value, 'detail')
  assert.equal(client.selected.value.faq_id, 'saved')
  assert.equal(client.busy.value, false)
})

test('source citations preserve version and demonstration metadata while excluding private payloads', () => {
  const citation = publicCitation({ doc_id: 'FAQ-A', title: '演示', version: 'demo-policy-v0.1',
    content_version: 1, content_hash: 'hash', synthetic: true, index_fingerprint: 'index',
    quote: '原文', preview_token: 'private' })
  assert.equal(citation.version, 'demo-policy-v0.1')
  assert.equal(citation.content_version, 1)
  assert.equal(citation.synthetic, true)
  assert.equal(citation.content_hash, 'hash')
  assert.equal(JSON.stringify(citation).includes('private'), false)
})
