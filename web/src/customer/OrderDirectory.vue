<script setup>
import { rememberChat } from './echo.js'
import EchoState from './EchoState.vue'
import { vGlide, rememberProduct } from '../motion.js'
import { computed, ref } from 'vue'
import { Box, ChatDotRound, CircleCheck, Search, Shop, Van } from '@element-plus/icons-vue'
import ServiceSteps from './ServiceSteps.vue'
import ShippingProgress from './ShippingProgress.vue'
import ManagedImage from '../ManagedImage.vue'

const props = defineProps({ orders: Array, shops: Object, notice: String })
defineEmits(['choose','refresh','ask'])
const query = ref('')
const filter = ref('全部')
const filters = computed(() => ['全部', ...new Set(props.orders.map(order => order.status))])
const visibleOrders = computed(() => props.orders.filter(order => (filter.value === '全部' || order.status === filter.value)
  && [order.id, order.name, props.shops[order.shop].name].some(field => field.toLowerCase().includes(query.value.trim().toLowerCase()))))
</script>
<template>
    <main class="workspace">
      <div class="page-heading"><div><h1 tabindex="-1">我的订单</h1><p>{{ orders.length }} 笔模拟订单 · {{ Object.values(shops).filter(shop => shop.registered !== false).length }} 家店铺</p></div>
        <label class="search-field"><Search /><input v-model="query" type="search" aria-label="搜索商品、店铺或订单号" placeholder="搜索商品、店铺或订单号"></label>
      </div>
      <p v-if="notice" role="status">{{ notice }}</p>
      <div v-glide="filter" class="order-filters" @animationend="event => { if (event.animationName === 'yy-glide') event.target.removeAttribute('data-glide') }" role="group" aria-label="订单状态"><button v-for="item in filters" :key="item" :class="{ chosen: filter === item }" :aria-pressed="filter === item" @click="filter = item">{{ item }}<span>{{ item === '全部' ? orders.length : orders.filter(o => o.status === item).length }}</span></button></div>
      <TransitionGroup tag="div" class="order-list" name="order-shift">
        <article v-for="(order,i) in visibleOrders" :style="{'--echo-delay':Math.min(i,6)*40+'ms'}" :key="order.id" class="order-card">
          <header><div class="shop-name"><Shop />{{ shops[order.shop].name }}</div><span class="order-status" :class="{ shipping: ['待发货','待收货','运输中'].includes(order.status) }"><component :is="['待发货','待收货','运输中'].includes(order.status) ? Van : CircleCheck" />{{ order.status }}</span></header>
          <div class="order-body"><ManagedImage :src="order.photo" :fallback="order.photoFallback" :alt="order.name" width="104" height="104"><Box class="photo-fallback" aria-hidden="true" /></ManagedImage><div class="product-info"><h2>{{ order.name }}</h2><p>{{ order.variant }}</p><small v-if="order.quantity">数量 {{ order.quantity }}</small></div><strong class="price"><span>¥</span>{{ order.price }}</strong></div>
          <ServiceSteps v-if="order.shopRegistered" :order="order" />
          <ShippingProgress v-if="order.simulated && order.shipment" :order="order" @refresh="$emit('refresh')" />
          <footer><span class="order-meta"><time :datetime="order.date">{{ order.day }}</time><i></i><span>{{ order.id }}</span></span>
            <div class="contact-actions">
              <button v-if="!order.shopRegistered" class="contact" @click="rememberProduct($event.currentTarget, order.id); $emit('choose', order)"><ChatDotRound />{{ order.shopRegistered === false ? '查看本单咨询' : '联系店铺客服' }}</button>
              <button v-else class="contact ask" @click="rememberChat($event.currentTarget,order.id); rememberProduct($event.currentTarget, order.id); $emit('ask', order)">
                <span aria-hidden="true">✦</span>问问有应
              </button>
            </div>
          </footer>
        </article>
        <div v-if="!visibleOrders.length" key="empty-results" class="empty"><EchoState><h2>{{ orders.length ? '没有找到相关订单' : '暂无可查询的订单' }}</h2></EchoState><button v-if="orders.length" class="secondary" @click="query = ''; filter = '全部'">查看全部订单</button></div>
      </TransitionGroup>
    </main>

</template>

<style scoped>
.service-steps { margin:10px 20px 14px; }
.order-card footer { flex-wrap:wrap; }
.contact-actions { margin-left:auto; display:flex; gap:8px; }
.contact.ask { background:var(--night-sand,#fff5e4); color:var(--night-amber,#874712);
  border-radius:22px; font-size:13px; min-height:40px; padding:0 13px; gap:5px; white-space:nowrap; }
.contact.ask span { color:var(--night-amber,#cd7916) }
.contact.ask:hover {background:var(--night-sand,#ffebc8)}
.order-meta { flex-wrap:wrap; overflow-wrap:anywhere; }
@media(max-width:700px) {
  .service-steps { margin-inline:13px; }
  .order-card footer {flex-wrap:nowrap;gap:8px;padding-block:8px 12px}
  .order-meta {min-width:0;display:grid;gap:3px;line-height:1.45}
  .order-meta i {display:none}
  .contact-actions {flex:none}
  .contact.ask {padding-inline:11px}
}
</style>
