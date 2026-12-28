<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Close } from '@element-plus/icons-vue'
import { play } from '../motion.js'

const props = defineProps({
  placeholder:String, disabled:Boolean, photosEnabled:Boolean, photoDisabled:Boolean,
  photo:Object, photoError:String, uploading:Boolean,
})
const draft = defineModel({ type:String, required:true })
const emit = defineEmits(['send','choosePhoto','discardPhoto','sendPhoto'])
const editor = ref(null)
const picker = ref(null)
let observer
// iOS 软键盘只缩小可视区域。缩放手势仍交给浏览器处理。
const viewport = window.visualViewport
function fitKeyboard() {
  const shell = editor.value?.closest('.chat-shell')
  if (!shell || !viewport) return
  if (viewport.scale === 1 && window.innerHeight - viewport.height > 90) {
    shell.style.setProperty('--keyboard-height',viewport.height+'px')
    shell.style.setProperty('--keyboard-top',viewport.offsetTop+'px')
  } else {
    shell.style.removeProperty('--keyboard-height')
    shell.style.removeProperty('--keyboard-top')
  }
}
onMounted(()=>{
  fitKeyboard()
  viewport?.addEventListener('resize',fitKeyboard)
  viewport?.addEventListener('scroll',fitKeyboard)
})
onBeforeUnmount(()=>{
  viewport?.removeEventListener('resize',fitKeyboard)
  viewport?.removeEventListener('scroll',fitKeyboard)
})

// 旧浏览器没有 field-sizing 时，也要响应预填草稿、发送清空和窗口变窄。
function fit() {
  const el = editor.value
  if (!el || !observer) return
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}
onMounted(() => {
  if (CSS.supports('field-sizing', 'content')) return
  let width
  observer = new ResizeObserver(([entry]) => {
    if (entry.contentRect.width === width) return
    width = entry.contentRect.width
    fit()
  })
  observer.observe(editor.value)
  fit()
})
watch(draft, fit, {flush:'post'})
onBeforeUnmount(() => observer?.disconnect())

function submit() {
  if (!props.disabled && draft.value.trim()) emit('send', draft.value)
}
function enter(event) {
  // Safari 确认输入法候选词时可能先结束 composition，再发出 229。
  if (event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat) submit()
}
defineExpose({
  focus() {
    editor.value.focus({preventScroll:true})
    play(editor.value, [{opacity:.5,translate:'0 4px'}, {opacity:1,translate:'0 0'}], 220)
  },
})
</script>

<template>
  <div v-if="photo" class="photo-strip">
    <img :src="photo.url" alt="待发送照片预览">
    <small>转人工后，本店坐席可查看</small>
    <button type="button" :disabled="photoDisabled" @click="emit('sendPhoto')">
      {{ uploading ? '发送中…' : photoError ? '重试发送' : '发送照片' }}
    </button>
    <button type="button" class="remove" aria-label="移除照片" :disabled="uploading" @click="emit('discardPhoto')">
      <Close aria-hidden="true" />
    </button>
  </div>
  <p v-if="photoError" class="photo-error" role="alert">{{ photoError }}</p>
  <form class="chat-entry" @submit.prevent="submit">
    <template v-if="photosEnabled">
      <input ref="picker" type="file" accept="image/jpeg,image/png,image/webp" hidden @change="emit('choosePhoto',$event)">
      <button class="pick-photo" type="button" aria-label="选择照片" title="上传故障照片"
        :disabled="photoDisabled" @click="picker.click()">
        <svg viewBox="0 0 24 24" aria-hidden="true" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
          <path d="M13 3.5H6A2.5 2.5 0 0 0 3.5 6v12A2.5 2.5 0 0 0 6 20.5h12a2.5 2.5 0 0 0 2.5-2.5v-7M3.5 17l5-5 3.5 3.5 3-3 5.5 5.5M19 2v6m-3-3h6"/>
          <circle cx="9" cy="8" r="1.25"/>
        </svg>
      </button>
    </template>
    <textarea ref="editor" enterkeyhint="send" v-model="draft" rows="1" maxlength="2000" aria-label="咨询内容"
      :placeholder="placeholder || '问问小应...'" @input="fit" @keydown.enter="enter" />
    <button class="send" type="submit" aria-label="发送消息" :disabled="disabled || !draft.trim()">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M21.6 2.6a1.1 1.1 0 0 0-1.2-.23L2.9 9.6a1.1 1.1 0 0 0 .06 2.05l6.35 2.12 7.15-6.24-6.24 7.16 2.13 6.36a1.1 1.1 0 0 0 2.05.05l7.23-17.5a1.1 1.1 0 0 0-.03-1Z"/>
      </svg>
    </button>
  </form>
</template>

<style scoped>
.chat-entry {
  display:flex; align-items:flex-end; gap:8px; padding:6px;
  background:var(--paper); border:1px solid var(--night-edge,#ddd9d3); border-radius:17px;
  box-shadow:0 2px 7px rgb(95 56 31 / 5%);
}
.chat-entry:focus-within {
  border-color:var(--accent);
  box-shadow:0 0 0 3px rgba(182,57,50,.13),0 2px 7px rgb(95 56 31 / 5%);
}
.chat-entry textarea, .chat-entry textarea:focus-visible {
  appearance:none; background:transparent; outline:none; box-shadow:none; border:0;
  flex:1; min-width:0; min-height:34px; max-height:100px; field-sizing:content;
  padding:6px 0; resize:none; overflow-y:auto; overflow-wrap:anywhere;
  font:inherit; font-size:16px; line-height:22px; color:var(--ink); caret-color:var(--accent);
}
.chat-entry textarea:first-child { margin-left:8px; }
.chat-entry button, .photo-strip .remove {
  display:grid; place-items:center; width:34px; height:34px; flex:none; padding:0; border-radius:11px;
}
.chat-entry button:focus-visible { outline:none; box-shadow:inset 0 0 0 2px currentColor; }
.pick-photo { color:var(--night-green,#52695c); }
.pick-photo svg { fill:none; width:22px; height:22px; }
.pick-photo:disabled, .photo-strip button:disabled { opacity:.5; }
.chat-entry .send { background:#b63932; color:white; }
.send svg { width:19px; height:19px; }
.chat-entry .send:disabled { background:var(--night-raised,#f4f3f1); color:var(--night-muted,#a9aba8); }
.photo-strip {
  display:flex; align-items:center; gap:8px; margin-bottom:10px; color:var(--muted);
}
.photo-strip img { width:46px; height:46px; object-fit:cover; border-radius:10px; }
.photo-strip small { flex:1; font-size:13px; }
.photo-strip button { color:var(--accent); padding:0 4px; min-height:34px; font-size:14px; }
.photo-strip .remove { color:var(--muted); }
.photo-error { color:var(--accent); font-size:14px; margin-bottom:8px; }
@media(max-width:700px) { .chat-entry { padding:5px; gap:6px; } }
@media(hover:hover) {
  .pick-photo:enabled:hover,.remove:enabled:hover { background:var(--night-raised,#f4f1ed); }
  .send:enabled:hover { background:#9f302b; }
}
@media(prefers-reduced-motion:no-preference) {
  .chat-entry { transition:border-color .18s ease,box-shadow .18s ease; }
  .chat-entry button { transition:background-color .16s ease,color .16s ease; }
}
</style>
