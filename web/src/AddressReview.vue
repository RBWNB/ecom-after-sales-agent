<script setup>
import { onMounted,ref } from 'vue'
import { portalRequest } from './portalTransport.js'
import { stopLabel } from './customer/demo-routes.js'
const path = '/api/staff/address-requests'
const rows = ref([]), reasons = ref({}), rejecting = ref(null), busy = ref(false), error = ref(''), ready = ref(false)
async function load() {
  rows.value = await portalRequest(path)
  ready.value = true
}
async function refresh() {
  busy.value = true
  error.value = ''
  try { await load() } catch(e) { error.value = e.message }
  finally {busy.value = false}
}
async function review(row,approve) {
  busy.value = true
  error.value = ''
  try {
    await portalRequest(path+'/'+row.id,{method:'POST',body:{approve,reason:approve ? '' : reasons.value[row.id]}})
    rejecting.value = null
    await load()
  } catch(e) {
    error.value = e.status === 409 ? '物流或审核状态已变化，请刷新队列。' : e.message
  } finally { busy.value = false }
}
onMounted(refresh)
</script>
<template>
  <section class="panel address-review"><header><h2>本店改址申请</h2><button class="quiet-button" :disabled="busy" @click="refresh">刷新</button></header>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="ready && !rows.length">暂无待审核的改址申请。</p>
    <article v-for="row in rows" :key="row.id"><strong>{{ row.item_name }}</strong><small>订单 {{ row.order_id }}</small>
      <p>{{ row.old_street || stopLabel(row.order_id,row.previous_stop) }} → <b>{{ row.new_street || stopLabel(row.order_id,row.requested_stop) }}</b></p>
      <template v-if="rejecting!==row.id"><button class="primary-button" :disabled="busy" @click="review(row,true)">同意改址</button>
        <button class="quiet-button" :disabled="busy" @click="rejecting=row.id">驳回</button></template>
      <form v-else @submit.prevent="review(row,false)"><label>驳回原因<input v-model.trim="reasons[row.id]" required maxlength="300"></label>
        <button type="button" class="quiet-button" :disabled="busy" @click="rejecting=null">取消</button>
        <button class="primary-button" :disabled="busy || !reasons[row.id]">确认驳回</button></form>
    </article>
  </section>
</template>
<style scoped>
.address-review{width:min(880px,100%);margin:0 auto;padding:24px;box-sizing:border-box}.address-review header{display:flex;align-items:center;justify-content:space-between}.address-review article{border-top:1px solid var(--night-edge, #ddd);padding:16px 0}.address-review small{display:block;margin-top:4px}.address-review button{margin-right:6px}.address-review label{display:block;margin-bottom:8px}.address-review input{margin-left:8px}
</style>
