<script setup>
import { ref } from 'vue'
import { Close, Picture } from '@element-plus/icons-vue'

defineProps({ src: { type: String, required: true } })
const dialog = ref(null)
const opened = ref(false)
const failed = ref(false)
const attempts = ref(0)
function retry() {
  failed.value = false
  ++attempts.value
}
</script>
<template>
  <button v-if="failed" type="button" class="photo-fallback" @click="retry"><Picture />重新加载照片</button>
  <button v-else type="button" class="chat-photo" aria-label="查看顾客照片"
    @click="opened=true; dialog.showModal()">
    <img :key="attempts" :src="src" alt="顾客上传的照片" loading="lazy" @error="failed=true">
  </button>
  <dialog ref="dialog" class="photo-viewer" aria-label="顾客照片" @close="opened=false"
    @click="event => { if (event.target === dialog) dialog.close() }">
    <div>
      <button type="button" aria-label="关闭照片" autofocus @click="dialog.close()"><Close /></button>
      <img v-if="opened" :src="src" alt="顾客上传的照片">
    </div>
  </dialog>
</template>
<style scoped>
.chat-photo{display:inline-grid;place-items:center;padding:3px;border:1px solid var(--night-edge, #d7ddd4);border-radius:13px;background:var(--night-panel, #fff);cursor:zoom-in;overflow:hidden}
.chat-photo img{display:block;max-width:min(55vw,215px);max-height:165px;border-radius:9px;object-fit:contain}
.photo-fallback{display:inline-flex;gap:6px;align-items:center;padding:7px 10px;border:1px solid var(--night-edge, #d7ddd4);border-radius:9px;color:var(--night-muted, #45564a);background:var(--night-panel, #fff)}
.photo-fallback svg,.photo-viewer button svg{width:17px;height:17px}
.photo-viewer{padding:0;border:0;border-radius:15px;background:#1c241e;max-width:94vw;max-height:92dvh}
.photo-viewer::backdrop{background:#171d19c4}
.photo-viewer>div{position:relative;padding:7px;display:grid;place-items:center}
.photo-viewer img{display:block;max-height:88dvh;max-width:calc(94vw - 14px);object-fit:contain;border-radius:10px}
.photo-viewer button{position:absolute;inset:11px 11px auto auto;display:grid;place-items:center;width:42px;height:42px;border:0;border-radius:50%;background:#fffc;color:#142119;cursor:pointer}
</style>
