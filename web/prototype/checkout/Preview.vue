<script setup>
import { computed, onMounted, ref } from 'vue'
import CheckoutDialog from '../../src/customer/CheckoutDialog.vue'
import ThemeToggle from '../../src/ThemeToggle.vue'
import bottle from '../../../scripts/fixtures/new-shop/wuling.png'
import lamp from '../customer/photos/lamp.jpg'

// 独立演示只模拟等待和回执，不访问顾客接口。
const dialog=ref(null), busy=ref(false), message=ref('')
const mode=ref('single')
const sample={addresses:[{id:1,route_key:'MC12010462',delivery_stop:100},{id:2,route_key:'QH12050318',delivery_stop:100}],
  orders:[{state:'ready',valid_coupon:true,coupon:'demo-0001',coupon_end:'2027-01-26'}]}
const catalog=[
  {product_id:'sample-1',name:'雾岭随行保温杯',variant:'松针绿 · 500 mL',price:'129.90',quantity:1,photo_key:'bottle'},
  {product_id:'sample-2',name:'林间 LED 阅读台灯',variant:'鼠尾草绿 · 可调光',price:'219.00',quantity:2,photo_key:'lamp'},
]
const items=computed(()=>mode.value==='multiple'?catalog:catalog.slice(0,1))
function show(value) {
  message.value=''
  mode.value=value
  dialog.value.open()
}
async function confirm() {
  if (busy.value) return
  busy.value=true
  await new Promise(resolve=>setTimeout(resolve,900))
  await dialog.value.success()
  busy.value=false
  message.value='模拟支付成功，订单与售后保障已建立。'
}
onMounted(()=>show('single'))
</script>
<template>
  <main>
    <ThemeToggle/>
    <h1>有应 · 模拟结算</h1>
    <p>仅演示交互，不生成订单，也不扣除余额。</p>
    <button v-for="[key,label] in [['single','单件商品'],['multiple','多件商品'],['low','余额不足']]" :key="key" class="secondary" @click="show(key)">{{ label }}</button>
    <p role="status">{{ message }}</p>
    <CheckoutDialog ref="dialog" :sample="sample" recipient="小周" :photos="{bottle,lamp}" :source="()=>''" :items="items"
      :total="mode==='multiple'?56790:12990" :balance="mode==='low'?10000:500000" :busy="busy" @confirm="confirm"/>
  </main>
</template>
<style scoped>
main {width:min(500px,92%);margin:12vh auto;padding:24px;background:var(--paper);border-radius:20px}
h1 {font-size:22px}
p {margin:12px 0;color:var(--muted)}
button {margin:4px}
.theme-toggle {float:right}
</style>
