<script setup>
import { computed, ref, watch } from 'vue'
import { Box, Check, Close, Location, Wallet, CircleCheckFilled, Right } from '@element-plus/icons-vue'
import ManagedImage from '../ManagedImage.vue'
import Xiaoying from './Xiaoying.vue'

const props = defineProps({
  items:Array, photos:Object, source:Function, recipient:String,
  // 预览金额使用整数分，提交只传购物车及商品版本，由 Java 核算。
  total:Number, balance:Number, busy:Boolean,
})
const emit = defineEmits(['confirm'])
const sheet = ref(null)
const paid = ref(false)
const remaining = computed(()=>props.balance-props.total)
const money = cents=>'¥'+(cents/100).toFixed(2)
function open() {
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
      <div v-if="paid" class="success" role="status">
        <div class="echo"><Xiaoying entering/><Check/></div>
        <h2 id="checkout-title">模拟支付成功</h2>
        <p>订单与售后保障已建立</p>
      </div>
      <form v-else @submit.prevent="!busy && items.length && remaining>=0 && emit('confirm')">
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
          <div class="delivery"><Location/>配送至 <strong>{{ recipient }} · 模拟收货地址</strong></div>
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
            <dt>优惠</dt><dd>¥0.00</dd>
          </dl>
          <div class="tip"><Xiaoying small/>支付成功后，有应将自动关联订单，支持一键查物流与售后。</div>
        </div>
        <div class="total"><strong>合计 <small>· {{ items.length }} 笔订单</small></strong><b>{{ money(total) }}</b></div>
        <footer>
          <button type="button" class="cancel" :disabled="busy" @click="dismiss">取消</button>
          <button class="confirm" :disabled="busy || !items.length || remaining<0">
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
.delivery strong {font-weight:500;color:var(--ink)}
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
