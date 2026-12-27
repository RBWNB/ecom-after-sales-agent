<script setup>
import { onBeforeUnmount, ref } from 'vue'
import { portalFetch } from './portalTransport.js'

const props = defineProps({ label: String, endpoint: String, removable: Boolean })
const emit = defineEmits(['changed'])
const input = ref(null)
const draft = ref(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')

function clear() {
  if (draft.value) URL.revokeObjectURL(draft.value.preview)
  draft.value = null
}

function choose(event) {
  const [file] = event.target.files
  event.target.value = ''
  if (!file) return
  error.value = ''
  notice.value = ''
  clear()
  if (file.size > 5 * 1024 * 1024) {
    error.value = '请选择 5 MB 以内的图片。'
    return
  }
  draft.value = { file, preview: URL.createObjectURL(file), endpoint: props.endpoint }
}

async function write(remove = false) {
  if (busy.value || (!remove && !draft.value)) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const response = await portalFetch(remove ? props.endpoint : draft.value.endpoint, remove ? {
      method: 'DELETE',
    } : {
      method: 'PUT',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: draft.value.file,
    })
    if (!response.ok) {
      error.value = {
        404: '此图片已不可操作，请刷新页面后重试。',
        409: '资料已更新，请重新选择图片后再保存。',
        413: '图片体积或分辨率超出限制。',
        415: '请选择可读取的 JPEG、PNG 或 WebP 图片。',
      }[response.status] || '图片保存失败，请稍后重试。'
      if (response.status === 409) { clear(); emit('changed') }
      return
    }
    clear()
    emit('changed')
    notice.value = remove ? `已移除${props.label}。` : `已保存${props.label}。`
  } catch {
    error.value = '暂时无法连接图片服务，请重试。'
  } finally {
    busy.value = false
  }
}

onBeforeUnmount(clear)
</script>

<template>
  <div class="media-editor" :aria-busy="busy">
    <input ref="input" type="file" :aria-label="'选择'+label" accept="image/jpeg,image/png,image/webp" hidden @change="choose">
    <div v-if="draft" class="media-preview">
      <img :src="draft.preview" :alt="label+'预览'">
      <div><strong>{{ label }}预览</strong><small>{{ draft.file.name }}</small></div>
    </div>
    <div class="media-actions">
      <template v-if="draft">
        <button type="button" class="quiet-button media-save" :disabled="busy" @click="write()">{{ busy ? '正在保存…' : '保存'+label }}</button>
        <button type="button" class="quiet-button" :disabled="busy" @click="clear">取消</button>
      </template>
      <template v-else>
        <button type="button" class="quiet-button" :disabled="busy" @click="input.click()"><slot name="choose-icon"/>{{ removable ? '更换'+label : '选择'+label }}</button>
        <button v-if="removable" type="button" class="quiet-button media-remove" :disabled="busy" @click="write(true)">{{ busy ? '正在移除…' : '移除'+label }}</button>
      </template>
    </div>
    <p v-if="error" class="media-error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
  </div>
</template>

<style scoped>
.media-editor{display:grid;gap:8px}
.media-actions,.media-preview{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.media-actions .quiet-button{min-height:44px;padding:0 12px;border:1px solid var(--night-control, #d2d6d1);border-radius:9px;background:var(--night-panel, white);color:var(--night-text, #2f3d36);font:inherit;cursor:pointer}
.media-actions .quiet-button:hover:not(:disabled){background:var(--night-raised, #f0f3ef)}
.media-actions .quiet-button:focus-visible{outline:2px solid var(--night-green, #476658);outline-offset:2px}
.media-actions .quiet-button:disabled{opacity:.65;cursor:wait}
.media-actions .media-save,.media-actions .media-save:hover:not(:disabled){background:#a43b30;color:white;border-color:#a43b30}
.media-actions .media-remove,.media-error{color:var(--night-accent, #9b2b25)}
.media-preview img{width:60px;height:60px;border-radius:10px;object-fit:cover;background:var(--night-raised, #edf0eb)}
.media-preview div{min-width:0;display:grid;gap:2px}.media-preview small{color:var(--night-muted, #556158);overflow-wrap:anywhere}
.media-editor p{margin:0;font-size:.86rem}
</style>
