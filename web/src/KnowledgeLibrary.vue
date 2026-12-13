<script setup>
import { vGlide, vRefresh } from './motion.js'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch, nextTick } from 'vue'
import ShopFaqs from './ShopFaqs.vue'
import FaqMaintenance from './FaqMaintenance.vue'
import { portalFetch } from './portalTransport.js'
import { createKnowledgeTransport, knowledgeMetadata, knowledgeStates, validateKnowledgeFile } from './knowledgeTransport.js'

const props = defineProps({shop:String, staff:Boolean, documentsEnabled:{type:Boolean,default:undefined}})
const api = createKnowledgeTransport(portalFetch, props.staff ? '/api/staff/knowledge/' + encodeURIComponent(props.shop) : undefined)
const tab = ref('faq')
const enabled = ref(false)
const items = ref([])
const selected = ref(null)
const busy = ref(false)
const loading = ref(false)
const detailLoading = ref(false)
const hasMore = ref(false)
const detailHeading = ref(null)
const error = ref('')
const notice = ref('')
const confirmed = ref(false)
const deleting = ref(false)
const file = ref(null)
const fileInput = ref(null)
const documentId = ref(null)
const form = reactive({ title: '', category: '', products: '', materials: '', aliases: '', synthetic: true })
const controller = new AbortController()
let disposed = false
let generation = 0
let requestId = crypto.randomUUID()
let timer
watch(form, () => { requestId = crypto.randomUUID() })
const canUpload = computed(() => file.value && form.title.trim() && form.category.trim() && !busy.value && !detailLoading.value)
/* 列表徽标用短标签；详情保留 knowledgeStates 的完整说明。 */
const shortStates = { PARSE_PENDING: '等待解析', PARSING: '正在解析', AWAITING_CONFIRMATION: '待核对', INDEX_PENDING: '待索引', INDEXING: '建索引中', READY: '已发布', FAILED: '处理失败', RETIRED: '已失效' }
function stateTone(item) {
  if (item.deleted_at || item.state === 'RETIRED') return 'retired'
  if (item.state === 'READY') return 'ready'
  if (item.state === 'FAILED') return 'failed'
  if (item.state === 'AWAITING_CONFIRMATION') return 'confirm'
  return 'busy'
}

async function refresh({ append = false } = {}) {
  if (loading.value || disposed || props.documentsEnabled === false) return
  if (!enabled.value) error.value = ''
  loading.value = true
  try {
    const target = append ? items.value.length + 20 : Math.max(20, items.value.length)
    const fresh = new Map()
    let more = false
    for (let offset = 0; offset < target; offset += 20) {
      const page = await api.list(offset, controller.signal)
      for (const item of page.items) fresh.set(item.version_id, item)
      more = page.items.length === 20
      if (!more) break
    }
    if (!disposed) { enabled.value = true; items.value = [...fresh.values()]; hasMore.value = more }
  } catch (failure) {
    if (!disposed && (props.staff || failure.status !== 404)) error.value = failure.status === 404 ? '找不到本店文档入口，请检查服务配置和店铺权限。' : failure.message
  } finally { if (!disposed) loading.value = false }
}
async function choose(id, quiet = false) {
  const current = ++generation
  detailLoading.value = true
  if (!quiet) { error.value = ''; confirmed.value = false; deleting.value = false; selected.value = null }
  try {
    const item = await api.detail(id, controller.signal)
    if (!disposed && current === generation) {
      if (selected.value?.version_id !== item.version_id || selected.value?.snapshot_hash !== item.snapshot_hash || selected.value?.state !== item.state) {
        confirmed.value = false; deleting.value = false
      }
      selected.value = item
      if (!quiet) {
        await nextTick()
        detailHeading.value?.focus({ preventScroll: true })
        if (window.matchMedia('(max-width: 820px)').matches) detailHeading.value?.scrollIntoView({ block: 'start' })
      }
    }
  } catch (failure) {
    if (!disposed && current === generation) { error.value = failure.message; selected.value = null; confirmed.value = false; deleting.value = false }
  } finally { if (!disposed && current === generation) detailLoading.value = false }
}
async function act(action) {
  if (busy.value || detailLoading.value || disposed) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (failure) { if (!disposed) error.value = failure.message }
  finally { if (!disposed) busy.value = false }
}
function pickFile(event) {
  file.value = event.target.files?.[0] || null
  error.value = validateKnowledgeFile(file.value)
  requestId = crypto.randomUUID()
}
async function upload() {
  const problem = validateKnowledgeFile(file.value)
  if (problem) { error.value = problem; return }
  await act(async () => {
    const item = await api.upload(knowledgeMetadata(form, requestId), file.value, documentId.value, controller.signal)
    if (disposed) return
    selected.value = item; confirmed.value = false; deleting.value = false
    file.value = null; if (fileInput.value) fileInput.value.value = ''
    requestId = crypto.randomUUID(); documentId.value = null
    notice.value = '原件已保存，解析完成后请核对预览；当前尚未用于回答。'
    await refresh()
  })
}
function replaceVersion() {
  documentId.value = selected.value.document_id
  const meta = selected.value.metadata
  Object.assign(form, { title: meta.title, category: meta.category, products: meta.product_refs.join('，'), materials: meta.material_refs.join('，'), aliases: meta.aliases.join('，'), synthetic: meta.synthetic })
  requestId = crypto.randomUUID()
  notice.value = '请选择新文件。已有发布版会保留到新版索引完整并发布。'
  fileInput.value?.focus()
}
function cancelVersion() { documentId.value = null; requestId = crypto.randomUUID() }
async function confirm() {
  if (!confirmed.value) return
  await act(async () => {
    const result = await api.confirm(selected.value, controller.signal)
    if (!disposed) { selected.value = result; notice.value = '已确认解析内容，正在等待索引；发布后需单独开启检索与回答能力。'; confirmed.value = false; await refresh() }
  })
}
async function remove() {
  if (!deleting.value) return
  await act(async () => {
    await api.remove(selected.value.document_id, controller.signal)
    if (!disposed) { await choose(selected.value.version_id); notice.value = '文档已失效，发布指针已撤销；后台将清理派生索引。'; await refresh() }
  })
}
async function retry() {
  await act(async () => { const result = await api.retry(selected.value.version_id, controller.signal); if (!disposed) { selected.value = result; await refresh() } })
}
onMounted(async () => {
  await refresh()
  timer = setInterval(async () => {
    if (tab.value !== 'documents' || busy.value || disposed) return
    if (items.value.some(item => ['PARSE_PENDING', 'PARSING', 'INDEX_PENDING', 'INDEXING'].includes(item.state) || ['PENDING', 'RUNNING'].includes(item.cleanup_state))) {
      await refresh(); if (selected.value) await choose(selected.value.version_id, true)
    }
  }, 3000)
})
onBeforeUnmount(() => { disposed = true; controller.abort(); clearInterval(timer) })
</script>

<template>
  <div>
    <nav v-if="enabled || staff" v-glide="tab" class="surface-nav knowledge-tabs" aria-label="知识类型">
      <button type="button" :class="{ active: tab === 'faq' }" :aria-pressed="tab === 'faq'" @click="tab = 'faq'">{{ staff ? '店铺问答' : 'FAQ 与政策' }}</button>
      <button type="button" :class="{ active: tab === 'documents' }" :aria-pressed="tab === 'documents'" @click="tab = 'documents'">文档资料</button>
    </nav>
    <ShopFaqs v-if="staff && tab === 'faq'" :shop="shop"/>
    <FaqMaintenance v-else-if="tab === 'faq'" />
    <section v-else class="knowledge-workspace" aria-label="店铺文档资料">
      <div class="faq-intro"><div><h1>文档资料</h1><p>上传说明书或售后政策，核对解析内容后确认发布。只有已发布的版本可供检索。</p></div></div>
      <p v-if="error" class="conversation-notice error-notice" role="alert">{{ error }}</p>
      <p v-if="notice" class="conversation-notice" role="status">{{ notice }}</p>
      <section v-if="staff && !enabled" class="panel portal-card docs-state">
        <h2>{{ documentsEnabled === false ? '当前环境未开启文档管理' : loading ? '正在读取文档…' : '文档列表读取失败' }}</h2>
        <p v-if="documentsEnabled === false">店铺问答仍可单独维护。如需上传文档，请联系管理员启用文档服务。</p>
        <button v-else-if="!loading" class="quiet-button" @click="refresh()">重新读取</button>
        <button class="quiet-button" @click="tab = 'faq'">返回店铺问答</button>
      </section>
      <div v-if="enabled" class="knowledge-columns">
        <section class="panel portal-card">
          <h2>{{ documentId ? '上传新版本' : '上传文档' }}</h2>
          <p class="card-note">支持 TXT、Markdown、DOCX、文字型 PDF，最大 10 MiB。暂不支持扫描件；请重点核对表格和单位。</p>
          <form class="portal-create-form" @submit.prevent="upload">
            <fieldset :disabled="busy || detailLoading">
              <label>名称<input v-model="form.title" maxlength="200" required></label>
              <label>类别<input v-model="form.category" maxlength="120" required></label>
              <label>适用商品编号<input v-model="form.products" placeholder="多个编号用逗号分隔；通用政策可留空"></label>
              <label>面料或材料编号<input v-model="form.materials"></label>
              <label>别名<input v-model="form.aliases" placeholder="多个别名用逗号分隔"></label>
              <label>原件<input ref="fileInput" type="file" accept=".txt,.md,.docx,.pdf" required @change="pickFile"></label>
              <label><input v-model="form.synthetic" type="checkbox">这是演示资料</label>
            </fieldset>
            <button class="primary-button" :disabled="!canUpload">{{ busy ? '处理中…' : '上传并解析' }}</button>
            <button v-if="documentId" type="button" class="quiet-button" :disabled="busy" @click="cancelVersion">取消新版本</button>
          </form>
        </section>
        <section class="panel portal-card">
          <div class="knowledge-list-head"><h2>文档与版本</h2><button class="quiet-button" type="button" :disabled="busy || loading" @click="refresh()">刷新列表</button></div>
          <p v-if="loading && !items.length" class="card-note" role="status">正在读取资料…</p>
          <p v-else-if="!items.length" class="card-note">暂无文档。上传原件后可在这里查看解析结果。</p>
          <ul class="knowledge-list"><li v-for="item in items" :key="item.version_id"><button class="knowledge-row" :class="{ selected: selected?.version_id === item.version_id }" :data-version-id="item.version_id" :disabled="busy" :aria-current="selected?.version_id === item.version_id ? 'true' : undefined" @click="choose(item.version_id)"><strong>{{ item.title }}</strong><span class="knowledge-state" :class="stateTone(item)">{{ item.deleted_at ? '已失效' : shortStates[item.state] || item.state }}</span><small>版本 {{ item.version_id.slice(0, 8) }} · {{ new Date(item.created_at).toLocaleString() }}</small></button></li></ul>
          <button v-if="items.length && hasMore" class="quiet-button" type="button" :disabled="loading || busy" @click="refresh({ append: true })">加载更多</button>
          <p v-if="detailLoading" class="card-note" role="status">正在读取版本，确认和删除暂不可用…</p>
          <template v-if="selected">
            <h3 ref="detailHeading" v-refresh="selected.version_id" class="knowledge-detail-title" tabindex="-1">{{ selected.metadata.title }}</h3>
            <dl class="faq-metadata knowledge-metadata">
              <div><dt>版本</dt><dd>{{ selected.version_id.slice(0, 8) }}</dd></div>
              <div><dt>类别</dt><dd>{{ selected.metadata.category }}</dd></div>
              <div><dt>适用商品</dt><dd>{{ selected.metadata.product_refs.join('、') || '未指定；不据此推断具体商品' }}</dd></div>
              <div><dt>适用材料</dt><dd>{{ selected.metadata.material_refs.join('、') || '未指定' }}</dd></div>
              <div><dt>别名</dt><dd>{{ selected.metadata.aliases.join('、') || '未指定' }}</dd></div>
              <div><dt>资料性质</dt><dd>{{ selected.metadata.synthetic ? '演示资料' : '非演示资料' }}</dd></div>
            </dl>
            <p class="knowledge-status-line" role="status"><span class="knowledge-state" :class="stateTone(selected)">{{ selected.deleted ? '已失效' : shortStates[selected.state] || selected.state }}</span><span>{{ selected.deleted ? '已失效' : knowledgeStates[selected.state] }} · {{ selected.file_format.toUpperCase() }}</span></p>
            <p v-if="selected.state === 'FAILED'" class="conversation-notice warning-notice" role="status">{{ selected.confirmed_at ? '索引未完成，当前版本尚未发布。请检查是否存在过长句子或表格行，可重试索引或上传修正版本；已有发布版继续保留。' : '解析未完成。请核对文件是否含可提取文字、表格结构是否清晰，可重试原任务或上传修正版本。' }}</p>
            <p v-if="selected.safe_error_code" class="card-note">处理代码：{{ selected.safe_error_code }}</p>
            <p v-if="selected.cleanup_state" class="card-note">索引清理：{{ ({ PENDING: '等待清理', RUNNING: '正在清理', READY: '已完成', FAILED: '清理失败，可重试；资料仍已失效' })[selected.cleanup_state] }}</p>
            <button v-if="selected.cleanup_state === 'FAILED'" class="quiet-button" type="button" :disabled="busy || detailLoading" @click="retry">重试清理</button>
            <div v-if="selected.snapshot" class="knowledge-preview" role="region" aria-label="解析预览">
              <article v-for="block in selected.snapshot.blocks" :key="block.ordinal">
                <p>{{ block.heading_path.join(' / ') || '正文' }} · {{ Object.entries(block.locator).map(([key, value]) => `${({page:'页', paragraph:'段', table:'表', row:'行'})[key]} ${value}`).join(' / ') }}</p>
                <pre>{{ block.text }}</pre>
              </article>
            </div>
            <div v-if="!selected.deleted && selected.state !== 'RETIRED'" class="knowledge-actions">
              <template v-if="selected.state === 'AWAITING_CONFIRMATION'">
                <label><input v-model="confirmed" type="checkbox" :disabled="busy || detailLoading">我已核对解析内容、适用范围和演示标识，可供客服引用</label>
                <button class="primary-button" type="button" :disabled="busy || detailLoading || !confirmed" @click="confirm">确认内容并等待索引</button>
              </template>
              <button v-if="selected.state === 'FAILED'" class="quiet-button" type="button" :disabled="busy" @click="retry">{{ selected.confirmed_at ? '重试索引' : '重试解析' }}</button>
              <button class="quiet-button" type="button" :disabled="busy || detailLoading" @click="replaceVersion">上传新版本</button>
              <label><input v-model="deleting" type="checkbox" :disabled="busy || detailLoading">确认使整份文档及所有版本失效</label>
              <button class="faq-delete-button" type="button" :disabled="busy || detailLoading || !deleting" @click="remove">删除文档</button>
            </div>
          </template>
        </section>
      </div>
    </section>
  </div>
</template>

<style scoped>
.knowledge-tabs { width: max-content; max-width: 100%; flex-wrap: wrap; margin: 0 0 14px; }
.knowledge-columns { display: grid; grid-template-columns: minmax(16rem, .8fr) minmax(0, 1.2fr); gap: 16px; align-items: start; }
fieldset { border: 0; padding: 0; margin: 0; display: grid; gap: 13px; min-width: 0; }
.card-note { margin: 0 0 14px; color: var(--text-2); font-size: var(--fs-sm); line-height: 1.7; }
.knowledge-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.knowledge-list-head h2 { margin: 0; font-size: 16px; }
.knowledge-list { list-style: none; margin: 12px 0; padding: 0; max-height: 22rem; overflow-y: auto; display: grid; gap: 8px; }
.knowledge-row { width: 100%; display: grid; gap: 6px; justify-items: start; padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); color: var(--text-2); text-align: left; cursor: pointer; overflow-wrap: anywhere; transition: .15s; }
.knowledge-row:hover { border-color: var(--primary-border); }
.knowledge-row.selected { border-color: var(--primary); background: var(--primary-soft); }
.knowledge-row:disabled { opacity: .6; cursor: not-allowed; }
.knowledge-row strong { color: var(--text-1); font-size: var(--fs-sm); font-weight: 600; line-height: 1.5; }
.knowledge-row small { font-size: var(--fs-xs); }
.knowledge-state { display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px; border-radius: 99px; background: var(--surface-2); color: var(--text-1); font-size: var(--fs-xs); font-weight: 600; }
.knowledge-state::before { content: ''; flex: 0 0 6px; width: 6px; height: 6px; border-radius: 50%; background: var(--border-strong); }
.knowledge-state.ready { background: var(--success-soft); }
.knowledge-state.ready::before { background: var(--success); }
.knowledge-state.failed { background: var(--danger-soft); }
.knowledge-state.failed::before { background: var(--danger); }
.knowledge-state.confirm { background: var(--warning-soft); }
.knowledge-state.confirm::before { background: var(--warning); }
.knowledge-state.busy { background: var(--primary-soft); }
.knowledge-state.busy::before { background: var(--primary); }
.knowledge-detail-title { margin: 16px 0 10px; font-size: 16px; line-height: 1.5; overflow-wrap: anywhere; }
.knowledge-metadata { margin-bottom: 12px; }
.knowledge-status-line { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0 0 12px; color: var(--text-2); font-size: var(--fs-sm); }
.knowledge-preview { max-height: 32rem; overflow: auto; display: grid; gap: 10px; }
.knowledge-preview article { padding: 12px 14px; border: 1px solid var(--border); border-left: 3px solid var(--primary); border-radius: var(--r-md); background: var(--surface-2); }
.knowledge-preview article > p { margin: 0; color: var(--text-2); font-size: var(--fs-xs); }
.knowledge-preview pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; font-size: var(--fs-sm); line-height: 1.8; margin: 8px 0 0; }
.knowledge-workspace label:has(> input[type="checkbox"]) { display: flex; flex-direction: row; align-items: flex-start; gap: 8px; min-height: 2.75rem; color: var(--text-2); font-size: var(--fs-sm); font-weight: 400; line-height: 1.7; }
.knowledge-workspace input[type="checkbox"] { width: 1.125rem; height: 1.125rem; min-height: 0; flex: 0 0 1.125rem; padding: 0; margin: .125rem 0; accent-color: var(--primary); }
.knowledge-actions { display: flex; flex-direction: column; align-items: flex-start; gap: 12px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border); }
@media (max-width: 820px) { .knowledge-columns { grid-template-columns: minmax(0, 1fr); } }
</style>
