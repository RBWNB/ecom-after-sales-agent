<script setup>
import { vRefresh } from './motion.js'
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, reactive, ref } from 'vue'
import { canRetryFaq, emptyFaqDraft, faqSyncLabel, faqSyncReason } from './faqTransport.js'
import { useFaqMaintenance } from './useFaqMaintenance.js'
import { portalFetch } from './portalTransport.js'

const client = useFaqMaintenance({ fetchImpl: portalFetch })
const {
  items, selected, selectedId, mode, total, nextOffset, includeDeleted, syncEnabled,
  loading, detailLoading, busy, error, detailError, mutationError, notice, unavailable, hasPending,
} = client
const form = reactive(emptyFaqDraft())
const confirmingDelete = ref(false)
const canSave = computed(() => form.confirmed && form.title.trim() && form.answer.trim()
  && form.source_name.trim() && form.source_location.trim() && form.version.trim() && !busy.value && !unavailable.value)
let interval
let pageActive = false

function formatTime(value) {
  if (!value) return '未记录'
  const time = Date.parse(value)
  return Number.isFinite(time) ? new Date(time).toLocaleString() : '未记录'
}

function beginCreate() {
  if (client.startCreate()) {
    Object.assign(form, emptyFaqDraft())
    confirmingDelete.value = false
  }
}

async function choose(id) {
  confirmingDelete.value = false
  await client.select(id)
}

async function save() {
  if (!canSave.value) return
  await client.create(form)
}

async function remove() {
  if (!confirmingDelete.value) return
  await client.remove()
  confirmingDelete.value = false
}

function activate() {
  if (pageActive) return
  pageActive = true
  client.setActive(true)
  client.refresh({ quiet: items.value.length > 0 })
  interval = setInterval(() => {
    if (hasPending.value && !loading.value && !busy.value) client.refresh({ quiet: true })
  }, 3000)
}

function deactivate() {
  pageActive = false
  clearInterval(interval)
  client.setActive(false)
}

onMounted(activate)
onActivated(activate)
onDeactivated(deactivate)
onBeforeUnmount(() => { deactivate(); client.dispose() })
</script>

<template>
  <section class="faq-workspace" aria-label="FAQ 与政策维护">
    <div class="faq-intro">
      <div><h1>FAQ 与政策</h1><p>维护可供客服引用的演示内容。保存后完成索引，才会用于回答。</p></div>
      <span class="faq-demo-label">演示政策</span>
    </div>
    <p v-if="notice" class="conversation-notice" role="status">{{ notice }}</p>
    <p v-if="mutationError" class="conversation-notice error-notice" role="alert">{{ mutationError }}</p>
    <p v-if="error" class="conversation-notice error-notice" role="alert">{{ error }}</p>
    <p v-if="!unavailable && !syncEnabled && !loading && !error" class="conversation-notice warning-notice" role="status">索引同步当前暂停。你仍可保存内容，完成同步后才会用于回答；删除会先使内容失效。</p>

    <div class="faq-columns">
      <aside class="panel faq-list-panel">
        <div class="panel-heading faq-list-heading">
          <div><h2>内容列表</h2><p>{{ total }} 条记录</p></div>
          <button class="primary-button" :disabled="busy || unavailable" @click="beginCreate">新增演示 FAQ</button>
        </div>
        <div class="faq-list-toolbar">
          <label><input v-model="includeDeleted" type="checkbox" :disabled="loading || busy" @change="client.refresh()" />显示已删除</label>
          <button class="quiet-button" :disabled="loading || busy" @click="client.refresh()">{{ loading ? '读取中…' : '刷新' }}</button>
        </div>
        <p v-if="loading && !items.length" class="faq-empty" role="status">正在读取内容…</p>
        <p v-else-if="unavailable" class="faq-empty">FAQ 维护暂不可用，请稍后刷新。</p>
        <p v-else-if="!items.length" class="faq-empty">{{ error ? '暂时无法读取内容，请刷新重试。' : '暂无内容。新增一条演示 FAQ 开始维护。' }}</p>
        <div class="faq-list" aria-label="FAQ 列表">
          <div v-for="item in items" :key="item.faq_id" class="faq-list-entry">
            <button class="faq-list-row" :class="{ selected: selectedId === item.faq_id && mode === 'detail', deleted: item.deleted }" :aria-current="selectedId === item.faq_id && mode === 'detail' ? 'true' : undefined" :disabled="busy" @click="choose(item.faq_id)">
            <span class="faq-row-kicker">{{ item.category || '售后政策' }}<small>演示</small></span>
            <strong>{{ item.title }}</strong>
            <span class="faq-state" :class="{ effective: item.effective && !item.deleted, deleted: item.deleted }">{{ faqSyncLabel(item) }}</span>
            <small>{{ item.version }} · {{ formatTime(item.created_at) }}</small>
            </button>
            <button v-if="canRetryFaq(item)" class="quiet-button" :aria-label="(item.deleted ? '重试索引清理：' : '重试同步：') + item.title"
              :disabled="busy || unavailable || !syncEnabled || detailLoading || Boolean(detailError && selectedId === item.faq_id)"
              @click="async () => {
                confirmingDelete = false
                if (await client.select(item.faq_id) && selectedId === item.faq_id && canRetryFaq(selected)
                  && selected.deleted === item.deleted && !busy && !unavailable && syncEnabled && !detailLoading && !detailError) await client.retry()
              }">{{ item.deleted ? '重试索引清理' : '重试同步' }}</button>
          </div>
        </div>
        <button v-if="nextOffset !== null" class="quiet-button faq-load-more" :disabled="loading || busy" @click="client.refresh({ append: true })">{{ loading ? '读取中…' : '更多内容' }}</button>
      </aside>

      <section v-refresh="mode + ':' + (selected?.faq_id || '')" class="panel faq-detail-panel">
        <template v-if="mode === 'create'">
          <div class="panel-heading"><h2>新增演示 FAQ</h2><p>填写已核对的原文与来源。此处保存的内容均明确标为演示政策。</p></div>
          <form class="faq-editor" @submit.prevent="save">
            <fieldset :disabled="busy || unavailable">
              <div class="faq-form-grid">
                <label class="full-width">标题 <span>*</span><input v-model="form.title" name="faq_title" required maxlength="200" placeholder="例如：签收后如何咨询保修" /></label>
                <label>分类<input v-model="form.category" name="faq_category" maxlength="120" placeholder="例如：保修" /></label>
                <label>来源版本 <span>*</span><input v-model="form.version" name="faq_version" required maxlength="80" /></label>
                <label class="full-width">常见问法<textarea v-model="form.questions" name="faq_questions" rows="2" maxlength="2000" placeholder="用户可能怎样询问这条政策？" /></label>
                <label class="full-width">演示答复原文 <span>*</span><textarea v-model="form.answer" name="faq_answer" required rows="7" maxlength="8000" placeholder="填写可供逐字引用的演示政策内容。不要将它描述为真实商家承诺。" /></label>
                <label>来源名称 <span>*</span><input v-model="form.source_name" name="faq_source_name" required maxlength="255" /></label>
                <label>来源位置 <span>*</span><input v-model="form.source_location" name="faq_source_location" required maxlength="500" /></label>
                <label class="full-width">标签<input v-model="form.tags" name="faq_tags" maxlength="500" placeholder="例如：保修、人工核查" /></label>
              </div>
              <label class="faq-confirmation"><input v-model="form.confirmed" type="checkbox" name="faq_confirmed" /><span>我已核对内容和来源，确认可用于演示回答。</span></label>
              <div class="faq-editor-actions"><small>保存成功会显示同步进度；未完成时不会用于回答。</small><button class="primary-button" type="submit" :disabled="!canSave">{{ busy ? '保存中…' : '保存演示 FAQ' }}</button></div>
            </fieldset>
          </form>
        </template>

        <template v-else-if="selected">
          <div class="panel-heading faq-detail-heading">
            <div><div class="faq-row-kicker">{{ selected.category || '售后政策' }} · {{ selected.faq_id }}</div><h2>{{ selected.title }}</h2><p>此处展示已保存的原文与来源。</p></div>
            <span class="faq-state" :class="{ effective: selected.effective && !selected.deleted, deleted: selected.deleted }">{{ faqSyncLabel(selected) }}</span>
          </div>
          <div class="faq-detail-content">
            <p v-if="detailLoading" class="faq-read-note" role="status">正在核对最新状态…</p>
            <p v-if="detailError" class="conversation-notice error-notice" role="alert">{{ detailError }}</p>
            <p v-if="faqSyncReason(selected)" class="conversation-notice warning-notice" role="status">{{ faqSyncReason(selected) }}</p>
            <div class="faq-source-meta"><span class="faq-demo-label">演示政策</span><span>来源版本：{{ selected.version }}</span><span>内容版本：{{ selected.content_version || '未记录' }}</span></div>
            <article class="faq-source-body"><h3>演示答复原文</h3><p>{{ selected.answer }}</p></article>
            <dl class="faq-metadata">
              <div><dt>常见问法</dt><dd>{{ selected.questions || '未填写' }}</dd></div>
              <div><dt>来源名称</dt><dd>{{ selected.source_name }}</dd></div>
              <div><dt>来源位置</dt><dd>{{ selected.source_location }}</dd></div>
              <div><dt>标签</dt><dd>{{ selected.tags || '未填写' }}</dd></div>
              <div><dt>保存时间</dt><dd>{{ formatTime(selected.created_at) }}</dd></div>
              <div><dt>最近更新</dt><dd>{{ formatTime(selected.updated_at) }}</dd></div>
              <div v-if="selected.deleted"><dt>失效时间</dt><dd>{{ formatTime(selected.deleted_at) }}</dd></div>
            </dl>
            <p v-if="selected.deleted" class="faq-history-note">此内容已退出新的政策检索。这里保留当时的正文与来源，用于解释历史引用。</p>
            <div class="faq-detail-actions">
              <button class="quiet-button" :disabled="busy || detailLoading" @click="client.select(selectedId)">刷新记录状态</button>
              <button v-if="canRetryFaq(selected)" class="primary-button" :disabled="busy || unavailable || !syncEnabled || detailLoading || Boolean(detailError)" @click="client.retry()">{{ busy ? '核对中…' : selected.deleted ? '重试索引清理' : '重试同步' }}</button>
              <button v-if="!selected.deleted && !confirmingDelete" class="faq-delete-button" :disabled="busy || unavailable || detailLoading || Boolean(detailError)" @click="confirmingDelete = true">删除此 FAQ</button>
            </div>
            <div v-if="confirmingDelete && !selected.deleted" class="faq-delete-confirmation" role="group" aria-label="确认删除 FAQ">
              <p>确认删除《{{ selected.title }}》？删除后停止供新检索使用，历史引用和原文会保留。</p>
              <div><button class="quiet-button" :disabled="busy" @click="confirmingDelete = false">暂不删除</button><button class="faq-delete-button" :disabled="busy || unavailable" @click="remove">{{ busy ? '提交中…' : '确认删除' }}</button></div>
            </div>
          </div>
        </template>

        <div v-else class="faq-detail-empty">
          <div class="empty-mark">知</div><h2>{{ detailLoading ? '正在读取内容' : unavailable ? 'FAQ 维护暂不可用' : '选择一条内容' }}</h2>
          <p>{{ detailError || '从列表查看原文、来源与同步状态，或新增一条演示 FAQ。' }}</p>
          <button v-if="!unavailable && !detailLoading" class="primary-button" :disabled="busy" @click="beginCreate">新增演示 FAQ</button>
        </div>
      </section>
    </div>
  </section>
</template>
