<script setup>
import { onBeforeUnmount, ref } from 'vue'
import { Close, Iphone, Refresh } from '@element-plus/icons-vue'
import Xiaoying from './customer/Xiaoying.vue'

const dialog = ref(null)
const state = ref({phase:'starting'})
const messages = {
  idle:'当前只启动了电脑端。请先确认电脑连接的是可信 Wi-Fi。',
  starting:'正在准备手机页面和二维码…',
  offline:'电脑尚未连接局域网，连上 Wi-Fi 后会自动重试。',
  occupied:'8443 已被占用。请先关闭单独启动的 H5，再重试。',
  failed:'启动失败，请查看 Web 任务终端，检查 Swift 和 OpenSSL。',
  disconnected:'暂时连不上电脑端，正在重试…',
  stale:'更新失败，扫码可打开上次成功的版本。',
  updating:'正在更新，完成后请在手机上刷新。',
}
let timer, request
function stop() {
  clearTimeout(timer)
  request?.abort()
  state.value={phase:'starting'}
}
async function sync(start=false) {
  clearTimeout(timer)
  request?.abort()
  const controller = request = new AbortController()
  if (start) state.value={phase:'starting'}
  try {
    const response = await fetch('/__youying/phone',{
      method:start?'POST':'GET', cache:'no-store', signal:controller.signal,
      headers:{'X-Youying-Preview':'1'},
    })
    if (!response.ok) throw Error()
    const data=await response.json()
    if (!controller.signal.aborted) state.value=data
  } catch {
    if (!controller.signal.aborted) state.value={phase:'disconnected'}
  } finally {
    if (!controller.signal.aborted && dialog.value?.open)
      timer=setTimeout(sync,state.value.phase==='starting'?900:3000)
  }
}
function open() {
  dialog.value.showModal()
  sync()
}
onBeforeUnmount(stop)
</script>

<template>
  <button class="phone-entry" type="button" aria-haspopup="dialog" @click="open"><Iphone/>手机体验</button>
  <dialog ref="dialog" class="phone-preview" aria-labelledby="phone-title" @close="stop"
    @keydown.esc.stop @click.self="dialog.close()">
    <section>
      <button class="dismiss" autofocus aria-label="关闭手机体验" @click="dialog.close()"><Close/></button>
      <h2 id="phone-title"><Xiaoying small/>手机体验</h2>
      <p>手机和电脑连接同一 Wi-Fi，用系统相机扫码</p>
      <div v-if="state.qr" class="code">
        <img :src="'data:image/png;base64,'+state.qr" alt="有应顾客端登录二维码">
      </div>
      <div v-if="state.host" class="host">{{ state.host }}</div>
      <p v-if="messages[state.phase]" role="status">{{ messages[state.phase] }}</p>
      <button v-if="['idle','failed','occupied','stale'].includes(state.phase)" class="retry" @click="sync(true)">
        <Refresh v-if="state.phase!=='idle'"/>{{ state.phase==='idle'?'启动手机体验':'重试' }}
      </button>
      <p v-if="state.qr" class="hint">使用本地自签名证书，请核对地址。<br>仅限演示账号，请勿转发二维码。</p>
    </section>
  </dialog>
</template>

<style scoped>
.phone-entry,.phone-preview button,h2,.host {display:flex;align-items:center;justify-content:center;gap:6px}
.phone-entry,.phone-preview button {color:var(--ink);font:inherit;font-size:14px;min-height:44px;border-radius:24px;background:none}
.phone-entry {position:absolute;z-index:2;top:12px;right:62px;padding:0 14px;background:color-mix(in srgb,var(--paper) 52%,transparent);box-shadow:inset 0 0 0 1px #ffffff50}
svg {width:18px;height:18px}
.phone-entry:hover,.dismiss:hover {background:color-mix(in srgb,var(--paper) 88%,transparent)}
.phone-entry:focus-visible,.phone-preview button:focus-visible {outline:2px solid var(--accent);outline-offset:2px}
.phone-preview {margin:auto;padding:0;border:0;border-radius:26px;background:var(--paper);color:var(--ink);width:min(368px,94vw);max-height:92dvh;box-shadow:0 24px 80px #43221435}
.phone-preview::backdrop {background:#321a1447;backdrop-filter:blur(6px)}
section {padding:28px 18px 24px}
h2 {margin:0;font-size:21px}
.dismiss {position:absolute;right:10px;top:10px;width:44px}
.phone-preview p {margin:12px auto 0;line-height:1.6;font-size:14px;text-wrap:pretty}
.code {width:min(232px,100%);margin:18px auto 14px;border-radius:18px;overflow:hidden;box-shadow:0 0 0 1px #96643c26,0 8px 22px #96643c10}
img {display:block;width:100%;aspect-ratio:1;image-rendering:pixelated}
.host {font-size:14px;font-variant-numeric:tabular-nums}
.host::before {content:'';width:8px;height:8px;background:#459773;border-radius:50%}
.phone-preview .hint {font-size:13px}
.phone-preview .retry {margin:18px auto 0;padding:0 20px;background:var(--accent);color:var(--action-text)}
@media (max-width:700px) {
  .phone-entry {top:calc(10px + env(safe-area-inset-top));right:calc(60px + env(safe-area-inset-right))}
}
@media (prefers-reduced-motion:no-preference) {
  .phone-preview[open] {animation:enter .22s var(--ease)}
  .phone-entry {transition:transform .16s var(--ease)}
  .phone-entry:active {transform:scale(.96)}
  @keyframes enter {from{opacity:0;transform:translateY(8px)}}
}
</style>
