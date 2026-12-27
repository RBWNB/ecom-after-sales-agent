<script setup>
import { onMounted, ref } from 'vue'
import { Box, ArrowDown, Picture, Bottom, Top } from '@element-plus/icons-vue'
import { portalRequest } from './portalTransport.js'
import ManagedImage from './ManagedImage.vue'
import MediaEditor from './MediaEditor.vue'
import earbuds from '../prototype/customer/photos/earbuds.jpg'
import keyboard from '../prototype/customer/photos/keyboard.jpg'
import lamp from '../prototype/customer/photos/lamp.jpg'

const pictures = { earbuds, keyboard, lamp }
const props = defineProps({ mediaEnabled: Boolean })
const products = ref([])
const opened = ref('')
const busy = ref(false)
const loaded = ref(false)
const error = ref('')
const notice = ref('')
const endpoint = '/api/staff/products'

function imagePath(product) {
  return endpoint + '/' + encodeURIComponent(product.product_id) + '/image'
}

async function load() {
  products.value = await portalRequest(endpoint)
  loaded.value = true
}

async function refresh() {
  error.value = ''
  try { await load() } catch (failure) { error.value = failure.message }
}

async function change(product) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await portalRequest(endpoint + '/' + encodeURIComponent(product.product_id), {
      method:'PATCH', body:{listed:!product.listed,version:product.version},
    })
    await load()
    notice.value = product.name + (product.listed ? '已下架' : '已上架')
  } catch (failure) {
    error.value = failure.status === 409 ? '商品状态已被更新，请查看最新状态。' : failure.message
    if (failure.status === 409) await load().catch(() => {})
  } finally { busy.value = false }
}
onMounted(refresh)
</script>

<template>
  <section class="panel products" aria-label="本店商品">
    <header><h2>本店商品</h2><button class="quiet-button" type="button" :disabled="busy" @click="refresh">刷新</button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="loaded && !products.length">本店暂无商品。</p>
    <div v-for="product in products" :key="product.product_id" class="product" :class="{expanded:opened === product.product_id}">
      <button class="product-row" type="button" :aria-expanded="opened === product.product_id" :aria-controls="product.product_id"
        @click="opened = opened === product.product_id ? '' : product.product_id">
        <ManagedImage :src="props.mediaEnabled && product.image_id ? imagePath(product)+'?v='+encodeURIComponent(product.image_id) : ''"
          :fallback="pictures[product.photo_key]">
          <span class="picture-placeholder"><Box aria-hidden="true"/></span>
        </ManagedImage>
        <span class="product-title"><strong>{{ product.name }}</strong><small>{{ product.variant }}</small></span>
        <span class="price">¥{{ Number(product.price).toFixed(2) }}</span>
        <span class="listed" :class="{active:product.listed}">{{ product.listed ? '已上架' : '已下架' }}</span>
        <ArrowDown class="chevron" aria-hidden="true"/>
      </button>
      <Transition name="product-details">
        <div v-if="opened === product.product_id" :id="product.product_id" class="details">
          <div class="details-content">
            <dl>
              <dt>商品编号</dt><dd>{{ product.product_id }}</dd>
              <dt>商品介绍</dt><dd>{{ product.description || '暂无介绍' }}</dd>
            </dl>
            <div class="product-actions">
              <MediaEditor v-if="props.mediaEnabled" label="商品图" :endpoint="imagePath(product)+'?version='+product.version"
                :removable="!!product.image_id" @changed="refresh">
                <template #choose-icon><Picture aria-hidden="true"/></template>
              </MediaEditor>
              <button type="button" class="listing-action" :class="{publish:!product.listed}" :disabled="busy" @click="change(product)">
                <component :is="product.listed ? Bottom : Top" aria-hidden="true"/>
                {{ product.listed ? '下架商品' : '上架商品' }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </div>
  </section>
</template>

<style scoped>
.products{width:min(100%,880px);margin:0 auto;padding:20px;display:grid;gap:10px;box-sizing:border-box}
.products header{display:flex;align-items:center;justify-content:space-between}.products h2,.products p{margin:0}
.notice{color:var(--night-green, #365a42)}
.product{border:1px solid var(--night-edge, #dfe2dc);border-radius:14px;background:var(--night-panel, white)}.product.expanded{border-color:var(--night-control, #c4cec2)}
.product-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px;width:100%;padding:11px;text-align:start;background:transparent;border:0;border-radius:14px;color:inherit;cursor:pointer;font:inherit}
.product-row:hover{background:var(--night-raised, #f6f7f4)}
.product-row img,.picture-placeholder{width:49px;height:49px;border-radius:9px;object-fit:cover;background:var(--night-raised, #edf0eb)}
.picture-placeholder{display:grid;place-items:center}.picture-placeholder svg{width:20px}
.product-title{flex:1 1 110px;min-width:0}.product-title small{display:block;color:var(--night-muted, #526057);margin-top:4px}
.price{font-weight:650;font-variant-numeric:tabular-nums}.listed{padding:4px 8px;background:var(--night-raised, #f1f2ef);color:var(--night-muted, #566056);border-radius:7px;font-size:.78rem;white-space:nowrap}
.listed.active{background:var(--night-sage, #e6eee3);color:var(--night-green, #365a42)}
.chevron{width:16px;color:var(--night-muted, #526057);transition:transform .2s}.expanded .chevron{transform:rotate(180deg)}
.details{display:grid;grid-template-rows:1fr}.details-content{overflow:hidden;padding:0 12px 12px}
.details dl{margin:0 0 8px;border-top:1px solid var(--night-edge, #e4e7e1);padding:12px 0;display:grid;gap:7px 12px;grid-template-columns:auto minmax(0,1fr);font-size:.85rem}
.details dt{color:var(--night-muted, #526057)}.details dd{margin:0;overflow-wrap:anywhere}
.product-details-enter-active,.product-details-leave-active{transition:grid-template-rows .22s ease,opacity .2s ease}
.product-details-enter-from,.product-details-leave-to{grid-template-rows:0fr;opacity:0}
@media(max-width:480px){.products{padding:12px}.product-row{gap:8px}.product-title{flex-basis:145px}.chevron{margin-inline-start:auto}}
@media(prefers-reduced-motion:reduce){.product-details-enter-active,.product-details-leave-active,.chevron{transition:none}}
.product-actions {
  display:flex;align-items:flex-start;justify-content:space-between;gap:8px;flex-wrap:wrap;
  container-type:inline-size;
}
.media-editor {min-width:0;flex:1 1 110px}
.product-actions :deep(.media-actions .quiet-button),.listing-action {
  display:inline-flex;align-items:center;justify-content:center;gap:6px;
  min-height:38px;padding:0 12px;border-radius:11px;border:1px solid transparent;
  font-size:13px;font-weight:600;white-space:nowrap;cursor:pointer;
}
.product-actions svg {width:16px;height:16px}
.product-actions :deep(.media-actions .quiet-button:first-child:not(.media-save)) {
  color:var(--night-green,#355e49);background:var(--night-sage,#eaf2eb)
}
.product-actions :deep(.media-actions .media-remove) {background:transparent;color:var(--night-muted,#69655f)}
.listing-action {
  margin-left:auto;color:var(--night-accent,#9b4137);background:transparent;
  border-color:color-mix(in srgb,currentColor 23%,transparent);
}
.listing-action.publish {color:var(--night-green,#326048);background:var(--night-sage,#eaf2eb)}
.product-actions:has(.media-preview) .listing-action {display:none}
.product-actions:has(.media-preview) .media-editor {flex-basis:100%}
.product-actions :deep(button:disabled) {opacity:.5;cursor:wait}
.product-actions :deep(button:focus-visible) {outline:none;box-shadow:0 0 0 3px color-mix(in srgb,var(--primary) 20%,transparent)}
@media(hover:hover) {
  .listing-action:not(.publish):hover:not(:disabled),.product-actions :deep(.media-actions .media-remove:hover:not(:disabled)) {
    color:var(--night-accent,#95392f);background:var(--night-tint,#fbede9)
  }
  .product-actions :deep(button:hover:not(:disabled)) {border-color:color-mix(in srgb,currentColor 36%,transparent)}
}
@media(prefers-reduced-motion:no-preference) {
  .product-actions :deep(button) {transition:background-color .16s,border-color .16s,transform .16s}
  .product-actions :deep(button:active:not(:disabled)) {transform:scale(.97)}
}
@container (max-width:340px) {
  .product-actions :deep(.media-actions .quiet-button),.listing-action {min-height:44px;padding-inline:9px}
}

</style>
