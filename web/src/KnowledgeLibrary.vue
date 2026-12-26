<script setup>
import { UploadFilled, Document, Refresh, Close, Lock, CopyDocument, Search, Check, MoreFilled } from '@element-plus/icons-vue'
import PortalSelect from './PortalSelect.vue'
import DocumentPreview from './DocumentPreview.vue'
import { vGlide } from './motion.js'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch, nextTick } from 'vue'
import ShopFaqs from './ShopFaqs.vue'
import FaqMaintenance from './FaqMaintenance.vue'
import { portalFetch, portalRequest } from './portalTransport.js'
import { createKnowledgeTransport, reviewFields, knowledgeFailure, knowledgeMetadata, knowledgeStates, validateKnowledgeFile } from './knowledgeTransport.js'

const props = defineProps({demoApi:Object, shop:String, staff:Boolean, documentsEnabled:{type:Boolean,default:undefined}})
const api = props.demoApi || createKnowledgeTransport(portalFetch, props.staff ? '/api/staff/knowledge/' + encodeURIComponent(props.shop) : undefined)
const tab = ref(props.demoApi?'documents':'faq')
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
const file = ref(null)
const fileInput = ref(null)
const documentId = ref(null)
const form = reactive({ title: '', category: '', products: '', materials: '', aliases: '', synthetic: true })
const controller = new AbortController()
let disposed = false
let generation = 0
let requestId = crypto.randomUUID()
let timer
const cloud = ref(false)
const assist = ref(false)

const review = computed(() => selected.value?.metadata.draft && selected.value.state === 'AWAITING_CONFIRMATION' && !selected.value.deleted)
const fieldNames = { title: '名称', category: '类别', product_refs: '商品编号', material_refs: '材料编号', aliases: '别名', synthetic: '演示资料' }
const valid = computed(() => !review.value || (form.title.trim() && form.category.trim() && typeof form.synthetic === 'boolean'
  && !(form.products.split(/[,，]/).filter(s => s.trim()).length > 1 && form.aliases.trim())))
watch(form, () => { confirmed.value = false }, { flush: 'sync' })
watch([cloud, assist], () => { requestId = crypto.randomUUID() })
const canUpload = computed(() => file.value && !busy.value && !detailLoading.value)
function openVersion(item) {
  if (item.deleted || item.version_id !== selected.value?.version_id) cancelVersion()
  if (item.control_revision !== selected.value?.control_revision || item.state !== selected.value?.state || item.version_id !== selected.value?.version_id || item.deleted) {
    moreOpen.value = false
    pending.value = ''
    notice.value = ''
  }
  if (item.metadata.draft && item.state === 'AWAITING_CONFIRMATION' &&
      (selected.value?.version_id !== item.version_id || selected.value?.snapshot_hash !== item.snapshot_hash)) {
    Object.assign(form, reviewFields(item))
  }
  selected.value = item
}
/* 列表徽标用短标签；详情保留 knowledgeStates 的完整说明。 */
const shortStates = { PARSE_PENDING: '等待解析', PARSING: '正在解析', AWAITING_CONFIRMATION: '待核对', INDEX_PENDING: '待索引', INDEXING: '建索引中', READY: '已发布', FAILED: '处理失败', RETIRED: '已失效' }
function stateTone(item) {
  if (item.deleted || item.deleted_at || item.stopped || item.state === 'RETIRED') return 'retired'
  if (item.state === 'READY') {
    if (item.index_published===false || ('current_version_id' in item && item.current_version_id!==item.version_id)) return 'retired'
    return 'ready'
  }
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
      capabilities.value = page.capabilities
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
  if (!quiet && review.value && id === selected.value.version_id) {
    detailHeading.value?.scrollIntoView({block:'nearest'})
    return
  }
  const current = ++generation
  if (!quiet) cancelVersion()
  detailLoading.value = true
  if (!quiet) { notice.value = ''; error.value = ''; confirmed.value = false; selected.value = null }
  try {
    const item = await api.detail(id, controller.signal)
    if (!disposed && current === generation) {
      if (selected.value?.version_id !== item.version_id || selected.value?.snapshot_hash !== item.snapshot_hash || selected.value?.state !== item.state) {
        confirmed.value = false
      }
      openVersion(item)
      if (!quiet) {
        await nextTick()
        detailHeading.value?.focus({ preventScroll: true })
        detailHeading.value?.scrollIntoView({ block: 'nearest' })
      }
    }
  } catch (failure) {
    if (!disposed && current === generation) { error.value = failure.message; selected.value = null; confirmed.value = false }
  } finally { if (!disposed && current === generation) detailLoading.value = false }
}
async function act(action) {
  if (busy.value || detailLoading.value || disposed) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (failure) { if (!disposed) error.value = failure.message }
  finally { if (!disposed) busy.value = false }
}
function pickFile(files) {
  dragging.value = false
  if (busy.value || !files?.length) return
  error.value = files.length > 1 ? '请一次上传一份原件。' : validateKnowledgeFile(files[0])
  file.value = error.value ? null : files[0]
  cloud.value = assist.value = false
  fileInput.value.value = ''
  requestId = crypto.randomUUID()
}
async function upload() {
  const problem = validateKnowledgeFile(file.value)
  if (problem) { error.value = problem; return }
  await act(async () => {
    const draft = { draft: true, request_id: requestId, title: file.value.name.slice(0, 200),
      mineru: cloud.value && /\.pdf$/i.test(file.value.name), assist: assist.value }
    const item = await api.upload(draft, file.value, documentId.value, controller.signal)
    if (disposed) return
    openVersion(item); confirmed.value = false
    file.value = null; if (fileInput.value) fileInput.value.value = ''
    requestId = crypto.randomUUID(); documentId.value = null
    resetFilters()
    cloud.value = assist.value = false
    await refresh()
    await nextTick()
    detailHeading.value?.scrollIntoView({block:'nearest'})
  })
}
function replaceVersion() {
  file.value = null
  assist.value = cloud.value = false
  documentId.value = selected.value.document_id
  requestId = crypto.randomUUID()
  notice.value = '请选择新文件。已有发布版会保留到新版索引完整并发布。'
  uploadButton.value?.focus()
}
function cancelVersion() {
  if (!documentId.value) return
  documentId.value = null
  file.value = null
  notice.value = ''
  requestId = crypto.randomUUID()
}
async function confirm() {
  if (!confirmed.value || !valid.value) return
  await act(async () => {
    const result = await api.confirm(selected.value, controller.signal,
      review.value ? knowledgeMetadata(form, selected.value.metadata.request_id) : undefined)
    if (!disposed) { selected.value = result; resetFilters(); confirmed.value = false; await refresh() }
  })
}
async function remove() {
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
  await enterDocuments()
  if (disposed) return
  timer = setInterval(async () => {
    if (tab.value !== 'documents' || busy.value || loading.value || detailLoading.value || disposed) return
    if (['PARSE_PENDING', 'PARSING', 'INDEX_PENDING', 'INDEXING'].includes(selected.value?.state) || items.value.some(item => ['PARSE_PENDING', 'PARSING', 'INDEX_PENDING', 'INDEXING'].includes(item.state) || ['PENDING', 'RUNNING'].includes(item.cleanup_state))) {
      await reload()
    }
  }, 3000)
})
onBeforeUnmount(() => { disposed = true; controller.abort(); clearInterval(timer) })
const capabilities = ref()
const dragging = ref(false)
const uploadButton = ref(null)
const query = ref('')
const filter = ref('')
const products = ref(props.demoApi?.products || {})
const moreOpen = ref(false)
const pending = ref('')
const copied = ref('')
const filters = [
  ['', '全部状态'], ['confirm','待核对'], ['index','待索引'], ['ready','已发布'],
  ['retired','已停用'], ['busy','解析中'], ['failed','处理失败'],
].map(([value,label])=>({value,label}))
function status(row) {
  if (row.deleted_at || row.deleted) return '已删除'
  if (row.state==='RETIRED') return '已退役'
  if (stateTone(row)==='retired') return '已停用'
  return shortStates[row.state]
}
function aliases(row) {
  return row.aliases || (row.aliases_json && JSON.parse(row.aliases_json)) || []
}
const visible = computed(()=>items.value.filter(row=>{
  const state = stateTone(row)
  const key = state==='busy' && row.state.startsWith('INDEX') ? 'index' : state
  return (!filter.value || filter.value===key) &&
    [row.title,row.category,...aliases(row),row.version_id].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())
}))
const versions = computed(()=>items.value.filter(row=>row.document_id===selected.value?.document_id))
const current = computed(()=>selected.value && visible.value.some(row=>row.version_id===selected.value.version_id))
const published = computed(()=>selected.value?.index_published && !selected.value.stopped)
const controls = computed(()=>!!props.demoApi || Number.isInteger(selected.value?.control_revision))
const permitted = computed(()=>props.demoApi ? selected.value?.answering : selected.value?.qa_enabled)
const answering = computed(()=>published.value && (props.demoApi ? permitted.value :
  selected.value.target_matches!==false && (!controls.value || permitted.value) && capabilities.value?.search && capabilities.value?.answer))
const qaStatus = computed(()=>{
  if (!published.value || !(props.demoApi || capabilities.value)) return ''
  if (answering.value) return '　›　问答已开启'
  if (permitted.value && capabilities.value?.search && selected.value.target_matches) return '　›　仅检索已开启'
  return '　›　问答未开启'
})
const operations = { 停用:'STOP', 启用:'START', 重新索引:'REINDEX', 开启检索与回答:'QA_ON', 关闭检索与回答:'QA_OFF' }
const warnings = {
  删除文档:'整份文档及所有版本都将失效，无法撤销。',
  重新解析:props.demoApi?'将创建新的待核对版本。':'请重新选择原件，将创建新版本。',
  重新索引:props.demoApi?'演示重建期间将暂停引用，完成后恢复原配置。':'重建期间将暂停引用。会重新生成全部向量和关键词索引，云端向量服务可能产生费用。',
  停用:'本版将从检索、问答和欢迎推荐中移除，保留原有配置。',
  启用:'恢复此版本，沿用停用前的问答配置。',
  开启检索与回答:'允许小应检索本版资料并按服务配置引用，内容可能展示给本店顾客。',
  关闭检索与回答:'本版资料将退出顾客检索与问答，保留已发布索引。',
}
const stage = computed(()=>{
  if (file.value || documentId.value || !current.value) return 0
  if (stateTone(selected.value)==='retired') return -1
  if (published.value) return answering.value ? 4 : 3
  return selected.value.confirmed_at ? 2 : 1
})
const guidance = computed(()=>{
  const row = selected.value
  if (row.deleted) return '所有版本已失效，不再参与新检索。'
  if (row.state==='READY' && row.stopped) return '已暂停引用，可在更多操作中重新启用。'
  if (row.state==='RETIRED') return '此版本已停用，仅保留历史记录。'
  if (row.state==='FAILED') return knowledgeFailure(row)
  if (row.state==='AWAITING_CONFIRMATION') return '请核对资料与正文。确认发布后将建立索引，完成后自动发布。'
  if (row.index_generation && ['INDEX_PENDING','INDEXING'].includes(row.state)) return '正在重建索引，完成后自动恢复原配置。'
  if (!published.value) return row.state==='READY'?'该版本不是当前发布版。':knowledgeStates[row.state]
  if (props.demoApi) return answering.value?'已开启检索与回答。':'索引已就绪，可开启检索与回答。'
  if (!capabilities.value) return '索引已发布。当前服务未返回检索与回答配置，请联系管理员核对。'
  const {search,answer}=capabilities.value
  if (row.target_matches===false) return '索引目标与当前服务不一致，请联系管理员核对。'
  if (controls.value && !permitted.value) return search?'本版尚未授权检索。开启后按服务配置提供问答。':'服务未开放检索，请联系管理员。'
  return '服务配置 · 检索'+(search?'已开启':'已关闭')+'，回答'+(answer?'已开启':'已关闭')+
    (answering.value?'。小应按问题相关性引用资料。':'。请联系管理员配置服务开关。')
})
function resetFilters() { query.value=''; filter.value='' }
function stamp(value) {
  return new Date(value).toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})
}
async function copy(value) {
  try { await navigator.clipboard.writeText(value); copied.value=value }
  catch { error.value='无法访问剪贴板，请手动复制。' }
}
async function enterDocuments() {
  if (tab.value!=='documents' || !enabled.value || disposed) return
  if (props.staff && !props.demoApi) {
    portalRequest('/api/staff/products',{signal:controller.signal}).then(rows=>{
      products.value=Object.fromEntries(rows.map(row=>[row.product_id,row.name]))
    }).catch(()=>{ products.value={} })
  }
  if (!selected.value && visible.value.length) await choose(visible.value[0].version_id,true)
}
watch(tab,enterDocuments)
async function reload() {
  const id = selected.value?.version_id
  error.value = ''
  await refresh()
  if (id && selected.value?.version_id===id && !busy.value && !detailLoading.value) await choose(id,true)
}
function requestAction(action) {
  pending.value = action
  moreOpen.value = false
}
async function perform() {
  const action=pending.value
  if (!action || !current.value) return
  pending.value=''
  if (action==='删除文档') { await remove(); return }
  if (!props.demoApi && action==='重新解析') { replaceVersion(); return }
  await act(async()=>{
    const result = props.demoApi ? await api.change(selected.value.version_id,action)
      : await api.control(selected.value,operations[action],controller.signal)
    if (disposed) return
    openVersion(result)
    resetFilters()
    await refresh()
  })
}
</script>

<template>
  <div>
    <nav v-if="!demoApi && (enabled || staff)" v-glide="tab" class="surface-nav knowledge-tabs" aria-label="知识类型">
      <button type="button" :class="{ active: tab === 'faq' }" :aria-pressed="tab === 'faq'" @click="tab = 'faq'">{{ staff ? '店铺问答' : 'FAQ 与政策' }}</button>
      <button type="button" :class="{ active: tab === 'documents' }" :aria-pressed="tab === 'documents'" @click="tab = 'documents'">文档资料</button>
    </nav>
    <ShopFaqs v-if="staff && tab === 'faq'" :shop="shop"/>
    <FaqMaintenance v-else-if="tab === 'faq'" />
    <section v-else class="knowledge-workspace" aria-label="店铺文档资料">
      <div class="faq-intro"><div><h1>文档资料</h1><p>上传说明书或售后政策，核对解析内容后确认发布。只有已发布的版本可供检索。</p></div></div>
      <p v-if="error" class="conversation-notice error-notice" role="alert">{{ error }}</p>
      <p v-if="notice" class="banner" role="status">{{ notice }}</p>
      <section v-if="staff && !enabled" class="panel portal-card docs-state">
        <h2>{{ documentsEnabled === false ? '当前环境未开启文档管理' : loading ? '正在读取文档…' : '文档列表读取失败' }}</h2>
        <p v-if="documentsEnabled === false">店铺问答仍可单独维护。如需上传文档，请联系管理员启用文档服务。</p>
        <button v-else-if="!loading" class="quiet-button" @click="refresh()">重新读取</button>
        <button class="quiet-button" @click="tab = 'faq'">返回店铺问答</button>
      </section>
      <template v-if="enabled">
        <ol class="steps">
          <li v-for="(step,i) in ['上传原件','解析核对','发布版本','开启检索问答']" :key="step" :class="{done:i<stage,now:i===stage}">
            <b><Check v-if="i<stage"/><template v-else>{{ i+1 }}</template></b>{{ step }}
          </li>
        </ol>
        <div class="columns">
          <aside>
            <form class="sheet" @submit.prevent="upload">
              <h2>{{ documentId?'上传新版本':'上传文档' }}</h2>
              <strong v-if="documentId">替换目标 · {{ selected?.metadata.title }}</strong>
              <p>支持 TXT、Markdown、DOCX 和文本 PDF，最大 10 MiB，暂不支持扫描件。</p>
              <fieldset :disabled="busy || detailLoading">
                <input hidden ref="fileInput" type="file" aria-label="原件" accept=".txt,.md,.docx,.pdf" @change="pickFile($event.target.files)">
                <button type="button" ref="uploadButton" class="drop" :class="{dragging}"
                  @dragover.prevent="dragging=true" @dragleave="dragging=false" @drop.prevent="pickFile($event.dataTransfer.files)" @click="fileInput.click()">
                  <UploadFilled/><strong>拖拽文件到此处</strong><span>或点击选择{{ file?'其他文件':'' }}</span>
                </button>
                <div v-if="file" class="line file">
                  <span><strong>{{ file.name }}</strong><small>{{ file.name.split('.').pop().toUpperCase() }} · {{ Math.ceil(file.size/1024) }} KiB</small></span>
                  <button type="button" aria-label="移除文件" @click="file=null;cloud=assist=false;error=''"><Close/></button>
                </div>
                <div class="setting">
                  <button type="button" role="switch" :aria-checked="assist" @click="assist=!assist">云端智能预填资料<i/></button>
                  <small>开启后将正文片段发给 Qwen，关闭后手动填写资料。</small>
                </div>
                <div v-if="file?.name.toLowerCase().endsWith('.pdf')" class="setting">
                  <button type="button" role="switch" :aria-checked="cloud" @click="cloud=!cloud">云端解析 PDF<i/></button>
                  <small>开启后将整份 PDF 发给 MinerU，关闭时使用本地解析。</small>
                </div>
                <button class="primary-button" :disabled="!canUpload">{{ busy?'处理中…':'上传并解析' }}</button>
                <button v-if="documentId" type="button" @click="cancelVersion">取消新版本</button>
              </fieldset>
              <small class="privacy"><Lock/>{{ demoApi?'演示仅在本页处理，文本取前 2 万字符，PDF 和 DOCX 使用示例正文。':'仅上传获准处理的资料。关闭云端选项后使用本地解析。' }}</small>
            </form>
            <section class="sheet tips"><h3>核对提示</h3><p>重点检查表格、计量单位和适用商品。新版本发布前，原发布版仍可供检索。</p></section>
          </aside>
          <div class="manager">
            <section class="sheet">
              <div class="line"><h2>文档与版本 <small>{{ visible.length }}{{ hasMore?'+':'' }}</small></h2>
                <button aria-label="刷新列表" title="刷新列表" :disabled="busy || loading || detailLoading" @click="reload"><Refresh/></button>
              </div>
              <div class="tools">
                <div><Search/><input v-model="query" type="search" aria-label="搜索文档" placeholder="搜索标题、类别或别名"></div>
                <PortalSelect v-model="filter" label="文档状态" :options="filters"/>
              </div>
              <ul class="rows knowledge-list">
                <li v-for="row in visible" :key="row.version_id"><button class="knowledge-row" :data-version-id="row.version_id"
                  :aria-current="selected?.version_id===row.version_id" :disabled="busy" @click="choose(row.version_id)">
                  <Document/>
                  <span><strong>{{ row.title }}</strong>
                    <small>{{ [row.category,...aliases(row)].filter(Boolean).join(' · ') || row.file_format?.toUpperCase() || '文档' }}</small>
                    <small><code>{{ row.version_id.slice(0,8) }}</code> · {{ stamp(row.updated_at||row.created_at) }} <template v-if="row.block_count!=null"> · {{ row.block_count }} 块</template></small>
                  </span>
                  <span class="pill" :class="stateTone(row)">{{ status(row) }}</span>
                </button></li>
              </ul>
              <p v-if="!visible.length">{{ items.length?'没有匹配的文档，试试其他关键词或状态。':'还没有文档。上传第一份说明书，开始核对资料。' }}</p>
              <button v-if="hasMore" aria-label="加载更多" :disabled="loading||busy" @click="refresh({append:true})">加载更多 · 搜索与历史仅含已加载版本</button>
            </section>
            <p v-if="detailLoading && !selected" role="status">正在读取版本，确认和删除暂不可用…</p>
            <section v-if="current" class="sheet detail">
              <div class="line"><h2 ref="detailHeading" tabindex="-1">{{ selected.metadata.title }}</h2>
                <button v-if="!selected.deleted" aria-label="更多操作" :aria-expanded="moreOpen" @click="moreOpen=!moreOpen;pending=''"><MoreFilled/></button>
              </div>
              <p v-if="error" class="banner failed">{{ error }}</p>
              <fieldset :disabled="busy||detailLoading">
                <div v-if="moreOpen" class="actions">
                  <button v-if="controls && selected.index_published" @click="requestAction(selected.stopped?'启用':'停用')">{{ selected.stopped?'启用':'停用' }}</button>
                  <button v-if="published && (demoApi || selected.can_reindex)" @click="requestAction('重新索引')">重新索引</button>
                  <button v-if="selected.state!=='RETIRED'" @click="requestAction('重新解析')">重新解析</button>
                  <button class="danger" @click="requestAction('删除文档')">删除文档</button>
                </div>
                <div v-if="pending" class="banner" :class="{failed:pending==='删除文档'}" role="alert">
                  {{ warnings[pending] }}
                  <div class="actions"><button @click="pending=''">取消</button><button class="primary-button" @click="perform">确认{{ pending }}</button></div>
                </div>
                <div class="banner" :class="published && !answering ? 'busy' : stateTone(selected)" role="status">
                  <strong>{{ selected.snapshot?'已解析　›　':'' }}{{ status(selected) }}{{ qaStatus }}</strong>
                  <div>{{ guidance }}</div>
                  <small v-if="selected.safe_error_code">{{ selected.safe_error_code }}</small>
                  <div v-if="selected.cleanup_state">索引清理 · {{ ({PENDING:'等待清理',RUNNING:'正在清理',READY:'已完成',FAILED:'清理失败，可重试'})[selected.cleanup_state] }}</div>
                </div>
                <div class="actions">
                  <button v-if="selected.cleanup_state==='FAILED'" @click="retry">重试清理</button>
                  <template v-if="!selected.deleted && selected.state!=='RETIRED'">
                    <button v-if="selected.state==='FAILED'" class="primary-button" @click="retry">{{ selected.confirmed_at?'重试索引':'重试解析' }}</button>
                    <button v-if="controls && published && (demoApi || permitted || (capabilities?.search && selected.target_matches))"
                      :class="{'primary-button':!permitted}" @click="requestAction(permitted?'关闭检索与回答':'开启检索与回答')">{{ permitted?'关闭':'开启' }}检索与回答</button>
                    <button v-if="!review" @click="replaceVersion">上传新版本</button>
                  </template>
                </div>
              </fieldset>
              <div v-if="review" class="portal-create-form">
                <h2>核对资料</h2>
                <p class="card-note">{{ !selected.metadata.assist ? '请填写资料并核对原文。' : selected.metadata.suggestions?.length ? '已根据部分原文预填，请核对类别、适用范围和资料性质。' : '未获得有效建议，请手动填写。' }}</p>
                <fieldset :disabled="busy || detailLoading">
                  <label>名称<input v-model="form.title" maxlength="200" required></label>
                  <label>类别<input v-model="form.category" maxlength="120" required placeholder="填写资料类别"></label>
                  <label>适用商品编号<input v-model="form.products" placeholder="多个编号用逗号分隔，通用政策留空"></label>
                  <label>面料或材料编号<input v-model="form.materials" placeholder="可选"></label>
                  <label>别名<input v-model="form.aliases" placeholder="多款商品请留空"></label>
                  <div>资料性质<div class="segments">
                    <button v-for="value in [true,false]" :key="String(value)" :aria-pressed="form.synthetic===value" @click="form.synthetic=value">{{ value?'演示资料':'非演示资料' }}</button>
                  </div></div>
                </fieldset>
                <p v-if="form.products.split(/[,，]/).filter(s => s.trim()).length > 1 && form.aliases.trim()" role="alert" class="conversation-notice warning-notice">多款商品不能共用别名，请清空别名后再确认。</p>
                <p v-if="form.demo && form.synthetic === false" role="alert" class="conversation-notice warning-notice">原文含演示标识，请确认资料性质。</p>
                <p v-if="selected.metadata.image_pages?.length" class="card-note">第 {{ selected.metadata.image_pages.join('、') }} 页含图片，仅保留图注。请核对图中是否有未录入的条款。</p>
                <details v-if="selected.metadata.suggestions?.length" open>
                  <summary>查看预填依据</summary>
                  <p v-for="(hint, i) in selected.metadata.suggestions" :key="i" class="hint">
                    {{ fieldNames[hint.field] }} · 第 {{ hint.ordinal + 1 }} 块 · {{ !hint.matched ? '本店未匹配，未填入' : hint.field === 'category' ? 'AI 推断' : '原文依据' }}<br>{{ hint.quote }}
                  </p>
                </details>
              </div>
              <dl v-if="!selected.metadata.draft" class="knowledge-metadata">
                <div><dt>类别</dt><dd>{{ selected.metadata.category }}</dd></div>
                <div><dt>适用商品</dt><dd>{{ selected.metadata.product_refs.length?'':'未指定' }}
                  <div v-for="id in selected.metadata.product_refs" :key="id">{{ products[id] }}
                    <button class="code" :title="id" @click="copy(id)"><code>{{ id }}</code><CopyDocument/>{{ copied===id?'已复制':'' }}</button>
                  </div>
                </dd></div>
                <div><dt>适用材料</dt><dd>{{ selected.metadata.material_refs.join('、')||'未指定' }}</dd></div>
                <div><dt>别名</dt><dd>{{ selected.metadata.aliases.join('、')||'未指定' }}</dd></div>
                <div><dt>资料性质</dt><dd>{{ selected.metadata.synthetic?'演示资料':'非演示资料' }}</dd></div>
                <div><dt>文件类型</dt><dd>{{ selected.file_format.toUpperCase() }}</dd></div>
                <div v-if="selected.snapshot_hash"><dt>版本快照哈希</dt><dd><button class="code" :title="selected.snapshot_hash" @click="copy(selected.snapshot_hash)"><code>{{ selected.snapshot_hash.slice(0,12) }}…</code><CopyDocument/>{{ copied===selected.snapshot_hash?'已复制':'' }}</button></dd></div>
              </dl>
              <DocumentPreview v-if="selected.snapshot" :key="selected.version_id" :snapshot="selected.snapshot"/>
              <fieldset v-if="!selected.deleted && selected.state==='AWAITING_CONFIRMATION'" :disabled="busy||detailLoading">
                <label class="consent"><input type="checkbox" v-model="confirmed">我已核对解析内容、适用范围和演示标识，可供客服引用</label>
                <button class="primary-button" :disabled="!confirmed||!valid" @click="confirm">发布版本</button>
              </fieldset>
              <details open><summary>版本历史 · {{ versions.length }}</summary>
                <div class="history" v-for="row in versions" :key="row.version_id">
                  <button :disabled="busy" @click="resetFilters();choose(row.version_id)"><code>{{ row.version_id.slice(0,8) }}</code> {{ status(row) }}</button>
                  <small>{{ row.published_at?'发布':'创建' }}于 {{ stamp(row.published_at||row.created_at) }}{{ row.confirmed_by?' · 确认人 '+row.confirmed_by:'' }}</small>
                </div>
              </details>
            </section>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>
<style scoped src="./knowledge.css"></style>
