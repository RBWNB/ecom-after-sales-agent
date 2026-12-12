<script setup>
import { computed, onMounted, ref } from 'vue'
import { Plus, Search } from '@element-plus/icons-vue'
import { portalRequest } from './portalTransport.js'

const props = defineProps({shop:String, order:String})
const staff = !props.order
const path = staff ? '/api/staff/shop-faqs/' + encodeURIComponent(props.shop) :
  '/api/customer/orders/' + encodeURIComponent(props.order) + '/faqs'
const items = ref([]), query = ref(''), draft = ref(null), busy = ref(false)
const error = ref(''), ready = ref(false), confirmDelete = ref(false)
const matches = computed(() => items.value.filter(row => (row.question + ' ' + row.answer)
  .toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())))
async function load() {
  if (staff && !props.shop) { error.value = '请联系管理员分配店铺。'; return }
  ready.value = false
  error.value = ''
  try { items.value = await portalRequest(path); ready.value = true }
  catch (e) { error.value = e.message }
}
function edit(row) {
  draft.value = row ? {...row} : {faq_id:crypto.randomUUID(),revision:0,question:'',answer:''}
  confirmDelete.value = false
  error.value = ''
}
async function save(remove = false) {
  const row = draft.value
  if (!row || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const url = path + '/' + row.faq_id
    if (remove) await portalRequest(url + '?revision=' + row.revision,{method:'DELETE'})
    else await portalRequest(url,{method:'PUT',body:{question:row.question, answer:row.answer, revision:row.revision}})
    draft.value = null
    await load()
  } catch (e) {
    error.value = e.status === 409 ? '内容已变更。请取消编辑并刷新，再核对最新版本。' : e.message
  } finally { busy.value = false }
}
onMounted(load)
</script>
<template>
  <section class="shop-faq" :aria-label="staff ? '本店语料' : '本店常见问题'">
    <header v-if="staff"><div><h1>本店语料</h1><p>保存后，顾客可在本店订单对话中查看答复。</p></div>
      <button class="primary-button" :disabled="!ready || !!draft" @click="edit(null)"><Plus/>新增问答</button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <form v-if="draft" @submit.prevent="save()">
      <h2>{{ draft.revision ? '编辑问答' : '新增问答' }}</h2>
      <label>顾客问题<input v-model="draft.question" required maxlength="200" /></label>
      <label>本店答复<textarea v-model="draft.answer" rows="6" required maxlength="6000" /></label>
      <div class="faq-actions">
        <button class="primary-button" :disabled="busy || !draft.answer.trim() || !draft.question.trim()">保存答复</button>
        <button type="button" class="quiet-button" :disabled="busy" @click="draft=null; load()">取消</button>
        <button v-if="draft.revision" type="button" class="quiet-button" :disabled="busy" @click="confirmDelete=true">删除</button>
      </div>
      <div v-if="confirmDelete" class="faq-actions"><span>从本店常见问题中移除这条答复？</span>
        <button type="button" class="quiet-button" :disabled="busy" @click="save(true)">确认删除</button>
        <button type="button" class="quiet-button" @click="confirmDelete=false">保留</button></div>
    </form>
    <template v-else>
      <div class="faq-actions"><label class="faq-search"><Search/><input v-model="query" type="search" aria-label="搜索本店问答" placeholder="搜索问题或答复" /></label>
        <button class="quiet-button" @click="load">刷新</button></div>
      <p v-if="!ready && !error" role="status">正在读取问答…</p>
      <template v-if="ready">
        <p v-if="!matches.length">{{ items.length ? '没有匹配的问答。' : '本店暂无常见问题。' }}</p>
        <details v-for="item in matches" :key="item.faq_id"><summary>{{ item.question }}</summary>
          <p class="answer">{{ item.answer }}</p>
          <button v-if="staff" class="quiet-button" @click="edit(item)">编辑问答</button></details>
      </template>
    </template>
  </section>
</template>
<style scoped>
.shop-faq{width:100%;max-width:850px;margin:0 auto;padding:clamp(16px,3vw,32px);background:var(--night-panel, white);border:1px solid var(--night-edge, #deded8);border-radius:16px;color:var(--night-text, #242925)}
.shop-faq header,.faq-actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.shop-faq header{justify-content:space-between;margin-bottom:20px}
.shop-faq h1,.shop-faq h2{margin:0;font-size:1.25rem}.shop-faq p{line-height:1.6}.shop-faq header p{margin:4px 0;color:var(--night-muted, #59645b)}
.shop-faq svg{width:16px;height:16px}.shop-faq .primary-button{display:inline-flex;align-items:center;gap:6px}
.shop-faq form{display:grid;gap:14px}.shop-faq label{display:grid;gap:6px}.shop-faq input,.shop-faq textarea{width:100%;font:inherit;padding:10px;border:1px solid var(--night-control, #c6ccc6);border-radius:8px}.shop-faq .faq-search{display:flex;align-items:center;flex:1}
.shop-faq details{border-top:1px solid var(--night-edge, #e4e6e3);padding:13px 0}.shop-faq summary{cursor:pointer;font-weight:600;overflow-wrap:anywhere}.shop-faq .answer{white-space:pre-wrap;overflow-wrap:anywhere}
.faq-actions{margin-bottom:10px}.shop-faq [role=alert]{color:var(--night-accent, #983e28)}
</style>
