<script setup>
import { ref, onBeforeUnmount } from 'vue'
import { MagicStick, Close } from '@element-plus/icons-vue'
import { portalRequest } from './portalTransport.js'

const props = defineProps({ ticket:Object })
const conclusion = defineModel('conclusion')
const note = defineModel('note')
const open = ref(false), busy = ref(false), draft = ref(null), error = ref('')
const trigger = ref(null)
let controller
function cancel() {
  controller?.abort()
  controller = null
  busy.value = false
}
onBeforeUnmount(cancel)
function close() {
  cancel()
  open.value = false
  trigger.value?.focus()
}
async function generate() {
  if (busy.value) return
  draft.value = null
  open.value = true
  error.value = ''
  busy.value = true
  const request = controller = new AbortController()
  try {
    const path = '/api/tickets/' + encodeURIComponent(props.ticket.ticket_id) + '/draft?updated=' + encodeURIComponent(props.ticket.updated_at)
    const result = await portalRequest(path, { method:'POST', signal:request.signal })
    if (!result?.conclusion || !result.note) throw new Error('Invalid draft')
    if (request === controller) draft.value = result
  } catch (e) {
    if (request !== controller) return
    if ([403,404,409].includes(e.status)) {
      error.value = '工单或访问权限已变化，请刷新工单。'
    } else error.value = '暂时无法生成建议，可继续手动填写。'
  } finally {
    if (request === controller) busy.value = false
  }
}
</script>

<template>
  <div class="writing" :class="{expanded:open}" @keydown.esc="open && close()">
    <div class="fields">
      <header><h2>处理结果</h2>
        <button ref="trigger" class="suggest" :aria-expanded="open" @click="open ? close() : draft ? open = true : generate()"><MagicStick />{{ open ? '收起建议' : 'AI 辅写' }}</button>
      </header>
      <label>工单处理结论<textarea v-model="conclusion" maxlength="500" rows="3" placeholder="记录已核实的情况和实际处理结果" /></label>
      <label>内部备注（选填）<textarea v-model="note" maxlength="500" rows="2" placeholder="仅供坐席查阅" /></label>
      <small>办结仅保存工单记录，不会向顾客发送消息。</small>
    </div>
    <aside v-if="open" aria-label="工单建议" aria-live="polite">
      <header><h2>{{ draft?.provider === 'mock' ? '模拟模板' : 'AI 建议' }}</h2><button aria-label="关闭建议" @click="close"><Close /></button></header>
      <small>依据建单记录和最近补充，未核验实时订单。请核实后再办结。</small>
      <p v-if="busy" role="status">正在整理工单…</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <template v-else-if="draft">
        <strong>回复草稿</strong><p>{{ draft.conclusion }}</p>
        <button :disabled="!!conclusion" @click="conclusion = draft.conclusion">{{ conclusion ? '结论已有内容' : '填入结论' }}</button>
        <strong>内部核查要点</strong><p>{{ draft.note }}</p>
        <button :disabled="!!note" @click="note = draft.note">{{ note ? '备注已有内容' : '填入备注' }}</button>
      </template>
      <button v-if="!busy" class="retry" @click="generate">重新生成</button>
    </aside>
  </div>
</template>

<style scoped>
.writing { display:grid; gap:20px; align-items:start; }
.fields, label, aside { display:grid; gap:10px; min-width:0; }
.fields { gap:14px; }
header { display:flex; align-items:center; justify-content:space-between; }
h2 { font-size:16px; margin:0; }
label, strong { font-size:13px; font-weight:600; }
textarea { width:100%; padding:10px 12px; resize:vertical; border:1px solid var(--border-strong); border-radius:10px; background:var(--surface); color:inherit; font-size:14px; font-family:inherit; line-height:1.6; font-weight:400; }
textarea:focus { outline:2px solid var(--primary-border); border-color:var(--primary); }
aside { border-radius:14px; background:var(--surface-2); padding:14px 16px; gap:6px; overflow-wrap:anywhere; }
strong { margin-top:6px; }
p,small { margin:0; line-height:1.65; color:var(--text-2); font-size:13px; }
small { font-size:12px; }
button { cursor:pointer; display:inline-flex; align-items:center; gap:6px; justify-self:start; padding:6px 10px; border-radius:9px; min-height:36px; font-size:13px; font-weight:600; background:transparent; color:var(--primary-deep); border:0; }
button:enabled:hover, .suggest { background:var(--primary-soft); }
button:disabled { color:var(--text-2); cursor:default; }
svg { width:17px; }
.retry { border-top:1px solid var(--border); border-radius:0; margin-top:4px; }
@container (min-width: 590px) { .expanded { grid-template-columns: minmax(0,1fr) minmax(245px,40%); } }
@media (prefers-reduced-motion:no-preference) { aside { animation:yy-arrive var(--yy-content) var(--yy-ease); } }
</style>
