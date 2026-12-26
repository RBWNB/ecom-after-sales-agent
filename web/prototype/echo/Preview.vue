<script setup>
import { computed, nextTick, reactive, ref } from 'vue'
import { ArrowLeft, ArrowRight, Sunny, Moon, Delete, Minus, Plus, Check, Van, ChatDotRound, Refresh, Shop, Promotion, CircleCheckFilled, Wallet, MagicStick } from '@element-plus/icons-vue'
import { orders, shops } from '../customer/orders'
import CustomerFace from '../../src/customer/CustomerFace.vue'
import TabBar from './TabBar.vue'
import PageTransition from './PageTransition.vue'
import XiaoYingMascot from './XiaoYingMascot.vue'
import AddToCartBubble from './AddToCartBubble.vue'
import Trace from './Trace.vue'
import Meadow from './Meadow.vue'
import Counter from './Counter.vue'
import { enabled, muted, play, center, particle } from './motion'

function beginPull(event) {
  startY = window.scrollY ? null : event.touches[0].clientY
}
const tabs = ['商城','购物车','我的订单','客服消息','我的']
const page = ref('我的'), previous = ref('我的'), dark = ref(false)
const products = reactive([...orders].reverse().map((row,i)=>({
  ...row, qty:i===2?0:1, selected:true, messages:[], unread:i===0
})))
const active = ref(products[0])
const items = computed(()=>products.filter(p=>p.qty))
const count = computed(()=>items.value.reduce((n,p)=>n+p.qty,0))
const selected = computed(()=>items.value.filter(p=>p.selected))
const total = computed(()=>selected.value.reduce((n,p)=>n+p.qty*Number(p.price),0))
const balance = ref(1280)
const filters = ['全部','运输中','已签收']
const filter = ref(0), expanded = ref('')
const visible = computed(()=>products.filter(p=>!filter.value || p.status===filters[filter.value]))
const shopsList = ref(products.slice(0,2))
const toast = ref(''), loading = ref(false), draft = ref(''), pull = ref(0)
let timer, refreshTimer, startY

function notify(message) {
  clearTimeout(timer)
  toast.value = message
  timer = setTimeout(()=>toast.value='',2000)
}
function visit(index, status=0) {
  filter.value=status
  expanded.value=''
  page.value=tabs[index]
  window.scrollTo(0,0)
}
function refresh() {
  clearTimeout(refreshTimer)
  loading.value=true
  refreshTimer=setTimeout(()=>{
    loading.value=false
    if(page.value==='商城') notify('好物已更新')
  },850)
}
function drag(event) {
  if (startY!=null) pull.value=Math.min(85,Math.max(0,(event.touches[0].clientY-startY)*.5))
}
function release() {
  if(pull.value>48) refresh()
  startY=null
  pull.value=0
}
// Capture row positions before Vue removes the item from the grid.
function pinRow(node) {
  node.style.top=node.offsetTop+'px'
  node.style.left=node.offsetLeft+'px'
}
function remove(event,p) {
  const at=center(event.currentTarget)
  for (const x of [-38,-16,12]) particle('seed',at,[
    {opacity:1},{transform:'translate('+x+'px,-42px) scale(.4)',opacity:0}
  ],300)
  p.qty=0
}
async function showHistory(event,id) {
  const row=event.currentTarget.closest('.order')
  const oldHeight=row.offsetHeight
  expanded.value=expanded.value===id?'':id
  await nextTick()
  // Scale only the background. The text and the progress line stay undistorted.
  play(row.querySelector('.paper'),[
    {transform:'scaleY('+oldHeight/row.offsetHeight+')'},
    {transform:'none'}
  ],280)
}
function toggleAll() {
  const all = selected.value.length===items.value.length
  items.value.forEach(p=>p.selected=!all)
}
function checkout() {
  if(total.value>balance.value) return notify('演示余额不足，请减少选购数量')
  balance.value-=total.value
  selected.value.forEach(p=>p.qty=0)
  notify('已模拟结算，仅更新演示余额和购物车')
}
async function ask(event,p) {
  const source=event.currentTarget
  const avatar=source.querySelector('.shop-icon')
  const start=center(avatar||source)
  const hero=source.closest('.hero')
  if(hero) {
    play(hero,{transform:['scale(1)','scale(.98)','scale(1)']})
    play(hero.querySelector('.buddy'),{transform:['none','translateY(-12px) scale(1.1)','none']})
  }
  shopsList.value = [p,...shopsList.value.filter(row=>row.shop!==p.shop)]
  active.value=p
  p.unread=false
  previous.value=page.value
  page.value='聊天'
  draft.value=''
  window.scrollTo(0,0)
  await nextTick()
  const target=document.querySelector('.chat .shop-icon')
  if(!target) return
  const end=center(target)
  const delta='translate('+(start.x-end.x)+'px,'+(start.y-end.y)+'px)'
  play(target,[
    {transform:delta+' scale('+(avatar?start.width/end.width:.45)+')'},
    {transform:'none'}
  ],420)
  if(!avatar) particle('wrap',start,[
    {transform:'scale(.1)',opacity:.9},{transform:'scale(4)',opacity:0}
  ],420)
}
async function send() {
  if(!draft.value.trim()) return
  const p=active.value
  p.messages.push(draft.value.trim())
  draft.value=''
  await nextTick()
  window.scrollTo(0,document.body.scrollHeight)
}
function eclipse(event) {
  const at=center(event.currentTarget)
  const diameter=2*Math.hypot(Math.max(at.x,innerWidth-at.x),Math.max(at.y,innerHeight-at.y))
  const next = !dark.value
  dark.value=next
  particle(next?'eclipse night':'eclipse',at,[
    {transform:'scale(.01)',opacity:1},
    {transform:'scale('+diameter/100+')',opacity:.92,offset:.73},
    {transform:'scale('+diameter/100+')',opacity:0}
  ],440)
}
</script>

<template>
<div class="shell" :class="{dark,quiet:!enabled}">
  <header><div class="line frame">
    <button class="brand" @click="visit(4)"><span :key="page"><img src="/project-logo-256.png" alt=""></span>有应</button>
    <span class="sub">售后服务</span>
    <div class="grow"></div>
    <span class="demo">模拟体验</span>
    <button class="motion" :disabled="!enabled&&!muted" :aria-pressed="enabled" @click="muted=!muted"><MagicStick/>{{enabled?'动效开':'动效关'}}</button>
    <button class="round" aria-label="切换深浅主题" @click="eclipse"><component :is="dark?Sunny:Moon"/></button>
  </div></header>

  <PageTransition :page="page" class="frame">
    <template v-if="page==='我的'">
      <div class="identity line">
        <CustomerFace/>
        <div><h1>你好，小林</h1><small class="verified"><CircleCheckFilled/>有应用户</small></div>
        <div class="metrics">
          <button @click="visit(2)"><b><Counter :value="products.length"/></b>累计订单</button>
          <button @click="visit(2,2)"><b><Counter :value="2"/></b>已签收</button>
          <button @click="visit(1)"><b :key="balance">¥<Counter :value="balance"/></b>余额（模拟）</button>
        </div>
      </div>
      <div class="hero card">
        <Meadow/><XiaoYingMascot/>
        <div class="hero-copy">
          <h2>小应服务摘要</h2>
          <p>有 <b>1</b> 个包裹在路上，<br>小应陪你一起等它到家。</p>
          <button class="primary" @click="ask($event,products[0])"><span class="star">✦</span>问问小应<ArrowRight/></button>
        </div>
      </div>
      <div class="dashboard">
        <article class="card">
          <div class="line"><h3>最近订单</h3><button class="link" @click="visit(2)">全部订单<ArrowRight/></button></div>
          <button class="info line" @click="visit(2,1)">
            <img :src="products[0].photo" alt="">
            <span class="grow"><strong>{{products[0].name}}</strong><small>{{products[0].variant}}</small></span>
            <span class="status">运输中</span>
          </button>
          <Trace/>
        </article>
        <article class="card shortcuts">
          <h3>常用服务</h3>
          <button v-for="([icon,label,tab],i) in [[Van,'查物流',2],[ChatDotRound,'客服消息',3],[Wallet,'购物车结算',1]]" :key="label" @click="visit(tab,i===0?1:0)">
            <span><component :is="icon"/></span>{{label}}<ArrowRight/>
          </button>
        </article>
      </div>
    </template>

    <template v-else-if="page==='商城'">
      <div class="line title"><h1>商城</h1><button class="link" @click="refresh"><Refresh/>刷新好物</button></div>
      <div class="store" @touchstart="beginPull" @touchmove.passive="drag" @touchend="release" @touchcancel="startY=null;pull=0">
        <div v-if="loading||pull" class="loader" role="status"><XiaoYingMascot :style="{transform:enabled?'scaleY('+(1+pull/180)+')':''}"/>{{loading?'小应正在赶来…':pull>48?'松开刷新':'下拉刷新'}}</div>
        <div class="grid" :style="{transform:enabled?'translateY('+pull+'px)':''}">
          <article v-for="(p,i) in products" :key="p.id" class="card product enter" :style="{'--i':Math.min(i,6)}">
            <div v-if="loading" class="skeleton"></div>
            <template v-else>
              <div class="photo"><img :src="p.photo" :alt="p.name"></div>
              <small>{{shops[p.shop].name}}</small><strong>{{p.name}}</strong>
              <div class="line"><b class="price">¥{{Number(p.price)}}</b>
                <AddToCartBubble :aria-label="'加购'+p.name" @add="p.qty++;p.selected=true;notify('已加入购物车')"/>
              </div>
            </template>
          </article>
        </div>
      </div>
    </template>

    <template v-else-if="page==='购物车'">
      <div class="line title"><h1>购物车</h1><button class="link" @click="visit(0)">去商城<ArrowRight/></button></div>
      <TransitionGroup @before-leave="pinRow" name="list" tag="div" class="stack">
        <article v-for="p in items" :key="p.id" class="line card basket">
          <button class="check" role="checkbox" :aria-checked="p.selected" :aria-label="'选择'+p.name" @click="p.selected=!p.selected"><Check v-if="p.selected"/></button>
          <img :src="p.photo" alt="">
          <div class="grow"><strong>{{p.name}}</strong><small>{{p.variant}}</small><b class="price" :key="p.qty">¥{{p.qty*p.price}}</b></div>
          <div class="step">
            <button aria-label="删除" @click="remove($event,p)"><Delete/></button>
            <div class="line"><button aria-label="减少" :disabled="p.qty===1" @click="p.qty--"><Minus/></button><b :key="p.qty">{{p.qty}}</b><button aria-label="增加" @click="p.qty++"><Plus/></button></div>
          </div>
        </article>
      </TransitionGroup>
      <div v-if="items.length" class="line card checkout">
        <button @click="toggleAll()" class="all" role="checkbox" :aria-checked="selected.length===items.length"><i class="check" :data-all="selected.length===items.length"><Check v-if="selected.length===items.length"/></i>全选</button>
        <div class="grow"></div>合计<b class="price" :key="total">¥{{total}}</b>
        <button class="primary" :disabled="!total" @click="checkout">模拟结算</button>
      </div>
      <div v-else class="empty"><XiaoYingMascot/>这里暂时空空的，问问小应吧<button class="primary" @click="ask($event,products[0])">问问小应</button></div>
    </template>

    <template v-else-if="page==='我的订单'">
      <div class="line title"><h1>我的订单</h1>
        <div class="filters"><i class="slider" :style="{transform:'translateX('+filter*100+'%)'}"></i>
          <button v-for="(f,i) in filters" :key="f" :aria-pressed="i===filter" @click="filter=i">{{f}}</button>
        </div>
      </div>
      <TransitionGroup @before-leave="pinRow" name="list" tag="div" class="stack">
        <article v-for="(p,i) in visible" :key="p.id" class="card order">
          <div class="paper card"></div>
          <div class="enter" :style="{'--i':Math.min(i,6)}">
            <div class="line"><Shop/>{{shops[p.shop].name}}<small class="grow">{{p.id}}</small><span class="status">{{p.status}}</span></div>
            <div class="line info"><img :src="p.photo" alt=""><div class="grow"><strong>{{p.name}}</strong><small>{{p.variant}}</small></div>¥{{Number(p.price)}}</div>
            <Trace :signed="p.status==='已签收'"/>
            <div class="line actions"><button class="link" :aria-expanded="expanded===p.id" @click="showHistory($event,p.id)">{{expanded===p.id?'收起详情':'物流详情'}}<ArrowRight/></button>
              <button class="ask" @click="ask($event,p)"><span class="star">✦</span>问问有应</button></div>
            <Transition name="detail" :duration="{enter:enabled?280:0,leave:0}">
              <div v-if="expanded===p.id" class="history">
                <p v-for="(step,j) in [p.tracking,'商家已发货',p.day+' · 已下单']" :key="step" class="enter" :style="{'--i':j}">{{step}}</p>
              </div>
            </Transition>
          </div>
        </article>
      </TransitionGroup>
    </template>

    <template v-else-if="page==='客服消息'">
      <h1 class="title">客服消息</h1>
      <button v-for="(p,i) in shopsList" :key="p.id" class="line card message enter" :style="{'--i':i}" @click="ask($event,p)">
        <span class="shop-icon" :class="p.shop">{{shops[p.shop].monogram}}<i v-if="p.unread" class="dot"></i></span>
        <span class="grow"><strong>{{shops[p.shop].name}}</strong><small>{{p.messages.length?p.name+' · '+p.status:p.tracking}}</small></span><ArrowRight/>
      </button>
    </template>
    <template v-else>
      <div class="chat line"><button aria-label="返回" @click="visit(tabs.indexOf(previous),filter)"><ArrowLeft/></button>
        <span class="shop-icon" :class="active.shop">{{shops[active.shop].monogram}}</span>
        <div><h3>{{shops[active.shop].name}}</h3><small>小应 · 模拟客服</small></div>
      </div>
      <article class="card line info"><img :src="active.photo" alt=""><div><strong>{{active.name}}</strong><small>{{active.id}} · {{active.status}}</small></div></article>
      <div class="reply"><XiaoYingMascot/><p>你好，小林！{{active.tracking}}。想了解这笔订单的哪部分呢？</p></div>
      <template v-for="(msg,i) in active.messages" :key="i">
        <p class="mine">{{msg}}</p><div class="reply enter"><XiaoYingMascot/><p>这笔{{active.name}}订单的状态是「{{active.status}}」。这里只演示对话，不会发起售后操作。</p></div>
      </template>
      <form class="line card" @submit.prevent="send"><input v-model="draft" class="grow" placeholder="给小应发消息…" aria-label="消息"><button class="primary" :disabled="!draft.trim()" aria-label="发送"><Promotion/></button></form>
    </template>
  </PageTransition>
  <TabBar v-if="page!=='聊天'" :page="page" :count="count" :unread="shopsList.some(p=>p.unread)" @visit="visit"/>
  <Transition name="notice"><div v-if="toast" role="status" class="toast"><span>✦</span>{{toast}}</div></Transition>
</div>
</template>
