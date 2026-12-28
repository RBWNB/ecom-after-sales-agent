<script setup>
import { playSound } from '../sound/feedback.js'
import {ref} from 'vue'
import {Plus, Location, Check} from '@element-plus/icons-vue'
import {portalRequest} from '../portalTransport.js'
import AddressPicker from './AddressPicker.vue'

const props=defineProps({entries:Array,createOnly:Boolean})
const emit=defineEmits(['refresh','cancel'])
const draft=ref(null), removing=ref(null), busy=ref(false), error=ref('')
function edit(row={}) {
  removing.value=null
  error.value=''
  draft.value={id:row.id,revision:row.revision,recipient:row.recipient||'',street:row.street||'',
    phone:'',detail:row.detail||'',lng:row.lng,lat:row.lat,primary:!!row.is_default || !props.entries.length}
}
if (props.createOnly) edit()
async function change(row,action) {
  if (busy.value) return
  busy.value=true
  error.value=''
  try {
    const path='/api/customer/assets/addresses'
    if (action) await portalRequest(path+'/'+row.id+'/'+row.revision+'/'+action,{method:'POST'})
    else await portalRequest(path,{method:'POST',body:{...row,phone:row.phone||null}})
    playSound('success')
    draft.value=null
    removing.value=null
    emit('refresh')
  } catch(e) {
    playSound('retry')
    error.value=e.status===409?'地址已变更，请重新打开地址簿。':e.status===400?'请核对收货人、手机号与地址。':'暂时无法保存，请刷新后核对。'
  } finally {busy.value=false}
}
</script>
<template>
  <div class="book">
    <p v-if="error" role="alert">{{ error }}</p>
    <form v-if="draft" @submit.prevent="change(draft)">
      <strong>{{ draft.id?'编辑地址':'新增地址' }}</strong>
      <AddressPicker @pick="Object.assign(draft,$event)"/>
      <label>省市区与街道<input v-model.trim="draft.street" required maxlength="160" placeholder="省、市、区、街道或小区" @input="draft.lng=draft.lat=null"/></label>
      <label>详细地址<input v-model.trim="draft.detail" maxlength="120" placeholder="楼栋、单元、门牌号等"/></label>
      <div class="pair">
        <label>收货人<input v-model.trim="draft.recipient" required maxlength="40" placeholder="姓名"/></label>
        <label>联系电话<input v-model.trim="draft.phone" inputmode="tel" type="tel" :required="!draft.id" maxlength="11" pattern="1[3-9][0-9]{9}" :placeholder="draft.id?'留空保留原号码':'11 位手机号'"/></label>
      </div>
      <button type="button" role="switch" :aria-checked="draft.primary" :disabled="!entries.length || !!entries.find(a=>a.id===draft.id)?.is_default" @click="draft.primary=!draft.primary"><i/>设为默认地址</button>
      <small v-if="draft.street && !draft.lng">手填地址可直接保存，选择地图地点后可查看配送路线。</small>
      <footer><button type="button" :disabled="busy" @click="draft=null; $emit('cancel')">取消</button>
        <button class="main" :disabled="busy">保存地址</button></footer>
    </form>
    <template v-else-if="!createOnly">
      <p v-if="!entries.length">还没有收货地址。添加后，结算时会自动选中默认地址。</p>
      <article v-for="a of entries" :key="a.id" :class="{primary:a.is_default}">
        <div class="line"><Location/><strong>{{ a.recipient }}</strong>{{ a.masked_phone }}<b v-if="a.is_default">默认</b></div>
        <div>{{ a.street }} {{ a.detail }}</div>
        <footer v-if="removing===a.id"><span>确认删除？</span><button @click="removing=null">取消</button><button class="danger" :disabled="busy" @click="change(a,'delete')">确认删除</button></footer>
        <footer v-else><button v-if="!a.is_default" :disabled="busy" @click="change(a,'default')"><Check/>设为默认</button>
          <button @click="edit(a)">编辑</button><button @click="removing=a.id">删除</button></footer>
      </article>
      <button class="main" @click="edit()"><Plus/>新增地址</button>
      <small>仅用于模拟配送。编辑和删除不会改变已有订单。</small>
    </template>
  </div>
</template>
<style scoped>
.book,form,label {display:grid;gap:10px;min-width:0;font-size:14px;line-height:1.55;overflow-wrap:anywhere}
.book,form {grid-template-columns:minmax(0,1fr)}
article {border:1px solid var(--edge);border-radius:16px;padding:14px 14px 6px}
.primary {background:var(--light);border-color:color-mix(in srgb,var(--leaf) 27%,var(--paper))}
.line,footer,button {display:flex;align-items:center;gap:7px}
.line {flex-wrap:wrap;margin-bottom:5px;color:var(--muted)}
strong {font-size:16px;color:var(--ink)}
.line svg,b {color:var(--leaf)}
b {font-size:12px;background:var(--paper);border-radius:8px;padding:2px 7px}
form footer {position:sticky;bottom:0;z-index:2;background:var(--paper);padding:8px 0}
footer {justify-content:flex-end;gap:14px;margin-top:6px}
button {min-height:38px;color:var(--muted);border-radius:10px;font-weight:500}
button:hover,.danger,[role=alert] {color:var(--accent)}
.main {background:var(--accent);color:var(--night-action,white);justify-content:center;padding:0 18px;min-height:44px;border-radius:13px;font-weight:600}
.main:hover {color:var(--night-action,white);filter:brightness(.94)}
svg {width:16px}
small,label {color:var(--muted)}
.pair {display:grid;grid-template-columns:2fr 3fr;gap:8px}
label {font-size:13px;gap:4px}
.book :deep(input) {width:100%;min-width:0;color:var(--ink);background:var(--paper);height:42px;font-size:14px;padding:0 10px;border:1px solid var(--edge);border-radius:11px}
.book :deep(input:focus),.book :deep(button:focus-visible) {outline:none;box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
i {background:var(--edge);padding:3px;width:36px;border-radius:15px}
i::after {content:'';display:block;background:white;border-radius:50%;width:16px;height:16px}
[aria-checked=true] i {background:var(--leaf)}
[aria-checked=true] i::after {transform:translateX(14px)}
</style>
