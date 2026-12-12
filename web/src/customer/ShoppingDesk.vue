<script setup>
import { computed, ref, watch } from 'vue'
import { Box, Delete, Minus, Plus, Shop, ShoppingCart } from '@element-plus/icons-vue'
import ManagedImage from '../ManagedImage.vue'

const props = defineProps({
  tab: String, cart: Object, photos: Object, media: Boolean, failed: Boolean, busy: Boolean, notice: String,
})
const emit = defineEmits(['update', 'refresh'])
const selected = ref([])
const dialog = ref(null)
const pendingRemoval = ref(null)
const products = computed(() => props.cart?.products || [])
const listed = computed(() => products.value.filter(p => p.listed))
const items = computed(() => products.value.filter(p => p.quantity))
const available = computed(() => items.value.filter(p => p.listed))
const chosen = computed(() => available.value.filter(p => selected.value.includes(p.product_id)))
const count = computed(() => chosen.value.reduce((sum, p) => sum + p.quantity, 0))
const cents = price => Number(price.replace('.', ''))
const total = computed(() => chosen.value.reduce((sum, p) => sum + cents(p.price) * p.quantity, 0))
const money = value => '¥' + (value / 100).toFixed(2)
const groups = computed(() => {
  const shops = new Map()
  for (const p of items.value) {
    if (!shops.has(p.shop_id)) shops.set(p.shop_id, { id: p.shop_id, name: p.shop_name, rows: [] })
    shops.get(p.shop_id).rows.push(p)
  }
  return [...shops.values()]
})
function source(p) {
  if (props.media && p.image_id) return '/api/customer/products/' + encodeURIComponent(p.product_id) + '/image?v=' + p.image_id
}
function checked(rows) {
  const enabled = rows.filter(p => p.listed)
  return enabled.length > 0 && enabled.every(p => selected.value.includes(p.product_id))
}
function toggle(rows, value) {
  const ids = new Set(selected.value)
  for (const p of rows.filter(p => p.listed)) {
    if (value) ids.add(p.product_id)
    else ids.delete(p.product_id)
  }
  selected.value = [...ids]
}
function change(p, quantity) {
  emit('update', { product: p.product_id, quantity })
}
function confirmRemoval(p) {
  pendingRemoval.value = p
  dialog.value.showModal()
}
function confirmAction() {
  dialog.value.close()
  if (pendingRemoval.value) change(pendingRemoval.value, 0)
  else emit('update', { versions: Object.fromEntries(chosen.value.map(p => [p.product_id, p.version])) })
}
watch([() => props.cart, () => props.tab], () => {
  dialog.value?.close()
  selected.value = chosen.value.map(p => p.product_id)
})
</script>

<template>
  <main class="workspace shopping">
    <div class="heading">
      <h1>{{ tab === 'mall' ? '商城' : '购物车' }}</h1>
      <small v-if="cart">{{ tab === 'mall' ? listed.length + ' 款在售' : items.length + ' 款商品' }}</small>
      <a v-if="tab === 'cart'" href="#mall">继续逛逛</a>
      <a v-else href="#cart"><ShoppingCart />购物车</a>
    </div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <div v-if="!cart" class="empty">{{ failed ? '商品和余额暂时无法读取' : '正在加载…' }} <button v-if="failed" class="secondary" @click="emit('refresh')">重新读取</button></div>
    <section v-else-if="tab === 'mall'" class="catalog">
      <article v-for="p in listed" :key="p.product_id">
        <ManagedImage :src="source(p)" :fallback="photos[p.photo_key]" :alt="p.name"><Box /></ManagedImage>
        <div class="info">
          <small>{{ p.shop_name }}</small>
          <h2>{{ p.name }}</h2>
          <small>{{ p.variant }}</small>
        </div>
        <footer>
          <strong>¥{{ p.price }}</strong>
          <button class="add" :aria-label="'加入购物车 ' + p.name" :disabled="busy || p.quantity >= 99" @click="change(p, p.quantity + 1)">
            <Plus /><span v-if="p.quantity">{{ p.quantity }}</span>
          </button>
        </footer>
      </article>
      <p v-if="!listed.length">暂无上架商品</p>
    </section>
    <div v-else-if="!items.length" class="empty"><ShoppingCart /><h2>购物车还是空的</h2><a href="#mall" class="contact">去逛商城</a></div>
    <template v-else>
      <section v-for="group in groups" :key="group.id" class="store">
        <label>
          <input type="checkbox" :checked="checked(group.rows)" :disabled="!group.rows.some(p => p.listed)"
            @change="toggle(group.rows, $event.target.checked)">
          <Shop />{{ group.name }}
        </label>
        <article v-for="p in group.rows" :key="p.product_id" class="row">
          <label><input v-model="selected" type="checkbox" :value="p.product_id" :aria-label="'选择 ' + p.name" :disabled="!p.listed"></label>
          <ManagedImage :src="source(p)" :fallback="photos[p.photo_key]" :alt="p.name"><Box /></ManagedImage>
          <div class="details"><h2>{{ p.name }}</h2><small>{{ p.variant }}</small></div>
          <strong>{{ p.listed ? '¥' + p.price : '已下架' }}</strong>
          <div class="stepper">
            <button :disabled="busy || !p.listed || p.quantity <= 1" :aria-label="'减少 ' + p.name" @click="change(p, p.quantity - 1)"><Minus /></button>
            {{ p.quantity }}
            <button :disabled="busy || !p.listed || p.quantity >= 99" :aria-label="'增加 ' + p.name" @click="change(p, p.quantity + 1)"><Plus /></button>
          </div>
          <button class="remove" :aria-label="'删除 ' + p.name" :disabled="busy" @click="confirmRemoval(p)"><Delete /></button>
        </article>
      </section>
      <footer class="summary">
        <label><input type="checkbox" :checked="checked(available)" :disabled="!available.length" @change="toggle(available, $event.target.checked)">全选</label>
        <div><small>合计</small> <strong>{{ money(total) }}</strong></div>
        <button class="pay" :disabled="busy || !count" @click="pendingRemoval = null; dialog.showModal()">去结算 ({{ count }})</button>
      </footer>
    </template>
    <dialog ref="dialog" aria-labelledby="confirm-heading">
      <h2 id="confirm-heading">{{ pendingRemoval ? '移出购物车？' : '确认模拟支付' }}</h2>
      <p v-if="pendingRemoval">{{ pendingRemoval.name }} × {{ pendingRemoval.quantity }}</p>
      <template v-else-if="cart">
        <p v-for="p in chosen" :key="p.product_id">{{ p.name }} × {{ p.quantity }} <b>{{ money(cents(p.price) * p.quantity) }}</b></p>
        <p>模拟余额 <b>¥{{ cart.balance }}</b></p>
        <p>合计 · {{ chosen.length }} 笔订单 <strong>{{ money(total) }}</strong></p>
        <p v-if="total > cents(cart.balance)" role="alert">模拟余额不足，请减少购买数量。</p>
      </template>
      <footer>
        <button class="secondary" autofocus @click="dialog.close()">取消</button>
        <button class="pay" :disabled="busy || (!pendingRemoval && (!count || total > cents(cart.balance)))" @click="confirmAction">
          {{ pendingRemoval ? '确认删除' : '确认支付' }}
        </button>
      </footer>
    </dialog>
  </main>
</template>

<style scoped>
.shopping {
  --soft: var(--night-raised, #f4f4f1);
  --line-color: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: calc(100dvh - 150px);
}
.heading, footer, label, .heading a, dialog p, .stepper {
  display: flex;
  align-items: center;
  gap: 10px;
}
.heading a, .summary div { margin-left: auto; }
.heading a, label, button { min-height: 44px; cursor: pointer; }
.heading a, strong, [role=status], [role=alert] { color: var(--accent); }
h1 { font-size: 1.65rem; }
h2 { font-size: 1rem; line-height: 1.45; overflow-wrap: anywhere; }
strong { font-size: 1.1rem; font-variant-numeric: tabular-nums; }
.catalog { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 228px), 1fr)); gap: 20px; }
.catalog article, .store, .summary, dialog {
  background: var(--paper);
  border: var(--line-color);
  border-radius: 18px;
}
.catalog article { overflow: hidden; display: flex; flex-direction: column; }
.catalog article > :first-child { width: 100%; height: auto; aspect-ratio: 1.24; object-fit: cover; background: var(--soft); }
.info { padding: 14px 16px 0; flex: 1; }
.info h2 { margin: 4px 0; }
footer, dialog p { justify-content: space-between; }
.catalog footer { padding: 10px 14px 14px; }
.add, .pay { background: var(--accent); color: var(--night-action, white); font-weight: 600; }
.add { position: relative; width: 44px; border-radius: 50%; display: grid; place-items: center; }
.add span { position: absolute; top: -6px; right: -5px; border-radius: 12px; padding: 0 6px; font-size: .75rem; background: var(--ink); color: var(--paper); }
button:disabled { opacity: .45; cursor: default; }
button:enabled:active { opacity: .75; }
.store { padding: 6px 16px; }
.store > label { font-weight: 650; width: fit-content; }
input { width: 20px; height: 20px; margin: 0 2px; accent-color: var(--accent); cursor: pointer; }
.row {
  border-top: var(--line-color);
  display: grid;
  grid-template-columns: 24px 96px minmax(0,1fr) auto auto 44px;
  gap: 16px;
  align-items: center;
  padding: 18px 0;
}
.row > :nth-child(2) { width: 100%; height: auto; aspect-ratio: 1; object-fit: cover; border-radius: 12px; }
.details small { display: block; margin-top: 5px; }
.stepper { background: var(--soft); border-radius: 10px; gap: 2px; font-size: .9rem; }
.stepper button, .remove { width: 44px; display: grid; place-items: center; }
.remove { color: var(--muted); }
.summary {
  position: sticky;
  bottom: 12px;
  padding: 12px 16px;
  margin-top: auto;
  box-shadow: 0 -4px 22px #161c1a0a;
  flex-wrap: wrap;
}
.pay { border-radius: 12px; padding: 0 20px; }
dialog { width: min(420px, 94vw); padding: 22px; color: var(--ink); }
dialog::backdrop { background: #13151570; }
dialog p { margin: 16px 0; font-size: .9rem; }
dialog b { white-space: nowrap; }
dialog footer { margin-top: 22px; }
@media (max-width: 930px) {
  .row { grid-template-columns: 24px 84px minmax(0,1fr) auto 44px; gap: 8px; }
  .row > :is(label, img, svg) { grid-row: 1 / 3; }
  .details { grid-column: 3 / 5; }
  .remove { grid-column: 5; grid-row: 1; }
  .stepper { grid-column: 4 / 6; justify-self: end; }
}
@media (max-width: 700px) {
  .shopping { min-height: calc(100dvh - 178px - env(safe-area-inset-bottom)); gap: 12px; }
  .catalog { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; }
  .info { padding: 10px 10px 0; }
  .catalog footer { padding: 6px 10px 10px; flex-wrap: wrap; gap: 4px; }
  .add { margin-left: auto; }
  .store { padding: 5px 10px; }
  .summary { bottom: calc(62px + env(safe-area-inset-bottom)); gap: 7px; padding: 10px; }
  .summary label { gap: 4px; }
  .pay { padding: 0 12px; }
  h2, .summary { font-size: .9rem; }
  strong { font-size: 1rem; }
}
@media (max-width: 440px) {
  .row { grid-template-columns: 22px 76px minmax(0,1fr) auto 40px; gap: 5px; padding: 10px 0; }
  .row strong { font-size: .94rem; overflow-wrap: anywhere; }
  .stepper button { width: 40px; }
  .summary small { display: none; }
}
@media (max-width: 374px) {
  .row { grid-template-columns: 22px 68px minmax(0,1fr) 40px; }
  .row > label { grid-row: 1 / 4; }
  .row > :nth-child(2) { grid-row: 1 / 3; }
  .details { grid-column: 3; }
  .remove { grid-column: 4; }
  .row strong { grid-column: 3 / 5; }
  .stepper { grid-column: 3 / 5; grid-row: 3; }
}
</style>
