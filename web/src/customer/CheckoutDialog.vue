<script setup>
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { Box, Check, Close, Location, Wallet, Tickets, CircleCheckFilled, Right } from '@element-plus/icons-vue'
import ManagedImage from '../ManagedImage.vue'
import PortalSelect from '../PortalSelect.vue'
import { portalRequest } from '../portalTransport.js'
import { stopLabel } from './demo-routes.js'
import AddressBook from './AddressBook.vue'
import Xiaoying from './Xiaoying.vue'

const props = defineProps({
  selectedCoupon:String, sample:Object, items:Array, photos:Object, source:Function, recipient:String,
  // 预览金额使用整数分，提交只传购物车及商品版本，由 Java 核算。
  total:Number, balance:Number, busy:Boolean,
})
const emit = defineEmits(['confirm'])
const sheet = ref(null), menus = ref(null)
const paid = ref(false)
const assets=ref(null), failed=ref(false), addressId=ref(null), coupon=ref('')
const adding=ref(false)
const chosen=computed(()=>assets.value?.book?.find(a=>a.id===addressId.value))
const addresses=computed(()=>props.sample ? props.sample.addresses.map(a=>({
  value:a.id,label:props.recipient+' · '+stopLabel(a.route_key,a.delivery_stop),
})) : (assets.value?.book || []).map(a=>({
  value:a.id,label:a.recipient+' · '+a.street+' '+a.detail,
})))
const coupons=computed(()=>(assets.value?.orders || []).filter(o=>o.valid_coupon && o.state==='ready')
  .sort((a,b)=>a.coupon_end.localeCompare(b.coupon_end))
  .map(o=>({value:o.coupon,label:'减 ¥10 · '+o.coupon_end.slice(0,10)+' 到期 · '+o.coupon.slice(-4)})))
const discount=computed(()=>coupon.value && props.total>=10000 ? 1000 : 0)
const payable=computed(()=>props.total-discount.value)
const remaining=computed(()=>props.balance-payable.value)
const ready=computed(()=>assets.value && !props.busy && props.items.length && remaining.value>=0 &&
  (!addresses.value.length || addressId.value))
let request
async function refresh(afterSave=false) {
  const savedCoupon=coupon.value
  const previous=addresses.value.map(a=>a.value)
  adding.value=false
  request?.abort()
  request=new AbortController()
  const {signal}=request
  assets.value=null
  addressId.value=null
  coupon.value=''
  failed.value=false
  try {
    const data=props.sample || await portalRequest('/api/customer/assets',{signal})
    if (signal.aborted) return
    if (!Array.isArray(data.addresses)) throw new Error('checkout assets unavailable')
    assets.value=data
    const added=afterSave===true && addresses.value.find(a=>!previous.includes(a.value))
    addressId.value=added?.value ?? addresses.value[0]?.value ?? null
    const requested=afterSave===true?savedCoupon:props.selectedCoupon
    if (props.total>=10000 && coupons.value.some(c=>c.value===requested)) coupon.value=requested
  } catch {
    if (!signal.aborted) failed.value=true
  }
}
onBeforeUnmount(()=>request?.abort())
function confirm() {
  if (!ready.value) return
  const options={}
  if (addressId.value) options.addressId=addressId.value
  if (chosen.value) options.addressRevision=chosen.value.revision
  if (discount.value) options.coupon=coupon.value
  emit('confirm',options)
}
const money = cents=>'¥'+(cents/100).toFixed(2)
function open() {
  refresh()
  paid.value=false
  sheet.value.showModal()
}
function dismiss() {
  if (!paid.value) sheet.value?.close()
}
async function success() {
  const dialog=sheet.value
  if (!dialog?.open) return
  paid.value=true
  await new Promise(resolve=>setTimeout(resolve,1050))
  dialog.close()
}
// 失败时回到购物车展示原有的错误提示，由父级刷新商品版本。
watch(()=>props.busy,busy=>{ if (!busy) dismiss() })
defineExpose({open,dismiss,success})
</script>

<template>
  <Teleport to="body">
    <dialog ref="sheet" class="checkout" aria-labelledby="checkout-title"
      @cancel="e=>{ if (busy || paid) e.preventDefault() }" @click.self="!busy && dismiss()">
      <!-- 菜单挂载点与表单分离，切换成功态时不会移除 Vue 使用的相邻锚点。 -->
      <div ref="menus"></div>
      <div v-if="paid" class="success" role="status">
        <div class="echo"><Xiaoying entering/><Check/></div>
        <h2 id="checkout-title">模拟支付成功</h2>
        <p>订单与售后保障已建立</p>
      </div>
      <div class="new-address" v-else-if="adding">
        <AddressBook :entries="assets.book || []" create-only @cancel="adding=false" @refresh="refresh(true)"/>
      </div>
      <form v-else @submit.prevent="confirm">
        <header>
          <div>
            <h2 id="checkout-title" tabindex="-1" autofocus><span aria-hidden="true">✦</span> 确认支付</h2>
            <p>小应会同步为你建立售后保障</p>
          </div>
          <button type="button" class="close" aria-label="关闭支付窗口" :disabled="busy" @click="dismiss"><Close/></button>
        </header>
        <div class="body">
          <section class="goods" aria-label="结算商品">
            <article v-for="item in items" :key="item.product_id">
              <ManagedImage :src="source(item)" :fallback="photos[item.photo_key]" :alt="item.name">
                <span class="placeholder"><Box/></span>
              </ManagedImage>
              <div class="description">
                <strong>{{ item.name }}</strong>
                <p>{{ item.variant }} × {{ item.quantity }}</p>
                <div class="tags"><span>7天无理由 · 演示</span><span>售后保障</span></div>
              </div>
              <b>¥{{ item.price }}</b>
            </article>
          </section>
          <div v-if="failed" class="delivery" role="alert">地址与优惠券读取失败<button type="button" @click="refresh">重试</button></div>
          <p v-else-if="!assets" class="delivery" role="status">正在读取地址与优惠券…</p>
          <div v-else class="options">
            <div class="delivery"><Location/>配送至</div>
            <PortalSelect v-if="addresses.length" v-model="addressId" label="收货地址" :append-to="menus"
              :options="addresses" :disabled="busy"/>
            <span v-else>{{ recipient }} · 默认模拟收货点</span>
            <div v-if="!sample" class="selected-place">
              <small v-if="chosen">{{ chosen.masked_phone }}<br>{{ chosen.street }} {{ chosen.detail }}</small>
              <button type="button" :disabled="busy" @click="adding=true">＋ 新增地址</button>
            </div>
            <div class="delivery"><Tickets/>优惠券</div>
            <PortalSelect v-if="coupons.length && total>=10000" v-model="coupon" label="优惠券" :append-to="menus"
              :options="[{value:'',label:'不使用 · '+coupons.length+' 张满 100 减 10 可用'},...coupons]" :disabled="busy"/>
            <span v-else>{{ coupons.length?'满 ¥100 可减 ¥10，还差 '+money(10000-total):'暂无可用券' }}</span>
          </div>
          <div class="method" role="radiogroup" aria-label="支付方式">
            <div role="radio" aria-checked="true" tabindex="0">
              <Wallet/>
              <div><strong>模拟余额　{{ money(balance) }}</strong>
                <p v-if="remaining>=0">支付后余额 {{ money(remaining) }}</p>
                <p v-else role="alert">余额不足，还差 {{ money(-remaining) }}，请减少购买数量。</p>
              </div>
              <CircleCheckFilled/>
            </div>
          </div>
          <dl>
            <dt>商品小计</dt><dd>{{ money(total) }}</dd>
            <dt>运费</dt><dd class="free">免运费</dd>
            <dt>优惠</dt><dd :class="{free:discount}">{{ discount?'−':'' }}{{ money(discount) }}</dd>
          </dl>
          <div class="tip"><Xiaoying small/>支付成功后，有应将自动关联订单，支持一键查物流与售后。</div>
        </div>
        <div class="total"><strong>合计 <small>· {{ items.length }} 笔订单</small></strong><b aria-live="polite">{{ money(payable) }}</b></div>
        <footer>
          <button type="button" class="cancel" :disabled="busy" @click="dismiss">取消</button>
          <button class="confirm" :disabled="!ready">
            <span v-if="busy" role="status"><i aria-hidden="true"/>小应正在确认…</span>
            <template v-else>确认支付<Right aria-hidden="true"/></template>
          </button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.checkout {
  --edge:var(--night-edge,#ebe2d9);--cream:var(--night-sand,#fff5df);--gold:var(--night-amber,#855524);
  --green:var(--night-green,#39694e);--sink:var(--night-page,#fffdfa);
  width:min(508px,calc(100vw - 24px));max-width:none;max-height:92dvh;
  padding:0;border:1px solid var(--edge);border-radius:23px;color:var(--ink);background:var(--sink);
  box-shadow:0 22px 86px #49271538,0 4px 14px #49271512;font-size:14px;font-variant-numeric:tabular-nums;
}
.checkout::backdrop {background:rgba(59,36,24,.37);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
form {display:flex;flex-direction:column;max-height:calc(92dvh - 2px);--pad:24px}
header,footer,.total,.tip,.delivery,[role=radio],button,.confirm span {display:flex;align-items:center;gap:10px}
header,.total {justify-content:space-between}
header,footer,.total {flex:none}
header {padding:21px var(--pad) 16px}
h2 {font-size:22px;letter-spacing:.02em}
h2 span {color:var(--night-amber,#ce7614);font-size:20px}
p,small {color:var(--muted);font-size:13px;margin-top:3px;font-weight:400}
.body {flex:1 1 auto;padding:0 var(--pad);min-height:0;overflow:auto;overscroll-behavior:contain}
.goods {background:var(--paper);border:1px solid var(--edge);padding:0 14px;border-radius:17px}
article {display:grid;grid-template-columns:72px 1fr auto;gap:12px;align-items:center;padding:14px 0}
article+article {border-top:1px solid var(--edge)}
article img,.placeholder {width:72px;height:72px;object-fit:cover;background:var(--canvas);border-radius:13px;display:grid;place-items:center}
.description,.delivery strong {min-width:0;overflow-wrap:anywhere}
article strong,article b {font-size:15px}
article b {align-self:start;white-space:nowrap}
.tags {display:flex;gap:5px;flex-wrap:wrap;margin-top:7px;font-size:11px}
.tags span {background:var(--night-sage,#eaf2ea);border-radius:6px;padding:2px 6px;color:var(--green)}
.tags span+span {background:var(--cream);color:var(--gold)}
.delivery {color:var(--muted);font-size:13px;gap:6px;margin:13px 2px 18px}
.options {display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:8px 12px;margin:14px 2px;font-size:13px}
.new-address {padding:20px}
.selected-place {grid-column:1/-1;display:flex;align-items:center;justify-content:flex-end;gap:6px;overflow-wrap:anywhere}
.selected-place button {height:32px;color:var(--accent);flex:none;font-size:13px}
.selected-place small {margin-right:auto}
.options .delivery {margin:0}
.options span {color:var(--muted);padding:6px 0}
.delivery button {color:var(--accent)}
.checkout :deep(.el-select__input) {outline:none;border:none;box-shadow:none;background:none}
[role=radio] {background:color-mix(in srgb,var(--rose) 62%,var(--paper));border:1px solid color-mix(in srgb,var(--accent) 38%,var(--paper));border-radius:15px;padding:12px 15px}
[role=radio] svg {width:21px;height:21px;color:var(--accent)}
[role=radio] svg:last-child {margin-left:auto}
[role=alert]{color:var(--accent)}
dl {display:grid;grid-template-columns:1fr auto;gap:6px;margin:16px 4px;color:var(--muted);font-size:13px}
dd {text-align:right;color:var(--ink)}
.free {color:var(--green)}
.total {margin:14px var(--pad) 0;background:var(--rose);border-radius:13px;padding:10px 15px}
.total b {font-size:24px;color:var(--accent)}
.tip {margin-top:12px;padding:11px 15px;gap:5px;color:var(--gold);background:var(--cream);border-radius:15px 15px 15px 5px;font-size:13px;line-height:1.6}
footer {padding:18px var(--pad) 22px}
button {height:46px;justify-content:center;font-weight:600;border-radius:13px;transition:background .18s,box-shadow .18s}
.close {width:36px;height:36px;border-radius:50%;color:var(--muted)}
.cancel {border:1px solid var(--edge);flex:1}
.confirm {flex:2;background:var(--accent);color:var(--night-action,white);font-size:15px}
button:disabled {opacity:.55}
h2:focus,button:focus,[role=radio]:focus {outline:none}
button:focus-visible,[role=radio]:focus-visible,.cancel:hover:enabled {box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
.close:hover:enabled {background:var(--rose)}
.confirm:hover:enabled {background:color-mix(in srgb,var(--accent) 92%,black)}
.confirm span {gap:8px}
.confirm i {width:8px;height:8px;background:currentColor;border-radius:50%}
.success {text-align:center;padding:55px 14px 40px}
.echo {position:relative;width:max-content;margin:0 auto 21px}
.echo>svg {position:absolute;bottom:-4px;right:-6px;width:26px;height:26px;border-radius:50%;background:var(--green);color:var(--paper);padding:4px}
@media(prefers-reduced-motion:no-preference) {
  .checkout[open] {animation:appear .23s ease-out}
  .echo::before {content:'';position:absolute;inset:-8px;border:2px solid #f3b24f;border-radius:50%;animation:ripple .8s ease-out both}
  .confirm i {animation:pulse .8s ease-in-out infinite alternate}
}
@keyframes appear {from{opacity:0;transform:translateY(10px)}}
@keyframes ripple {to{transform:scale(1.65);opacity:0}}
@keyframes pulse {from{opacity:.4;transform:scale(.7)}to{transform:scale(1.1)}}
@media(max-width:480px){
  form {--pad:16px}
  header {padding-block:15px 12px}
  article {grid-template-columns:58px minmax(0,1fr);gap:6px 10px;padding-block:11px}
  article img,.placeholder {width:58px;height:58px;grid-row:1/3;align-self:start}
  article b {font-size:14px;grid-column:2}
  .total {margin-top:10px;padding-block:7px}
  .delivery {margin-block:10px 12px}
  footer {padding-block:14px}
  dl {margin-block:12px}
}
</style>
