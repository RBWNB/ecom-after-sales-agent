<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { ChatLineRound, Box, MagicStick, Clock, ArrowLeft, User, Connection } from '@element-plus/icons-vue'
import Xiaoying from '../customer/Xiaoying.vue'
import StaffRoom from './StaffRoom.vue'
import { brief, waitLabel } from './desk.js'

const props = defineProps({
  rooms:Array, activeId:String, busy:Boolean, context:Array, messages:Array, online:Boolean,
  connected:Boolean, sending:Boolean, shop:Boolean, media:Boolean, mobileDetail:Boolean,
})
defineEmits(['claim','back','end','details','ticket','change','send'])
const draft = defineModel('draft',{default:''})
const now = ref(Date.now())
const timer = setInterval(() => { now.value = Date.now() }, 15000)
onBeforeUnmount(() => clearInterval(timer))
const waiting = computed(() => props.rooms.filter(r => r.status === 'WAITING'))
const mine = computed(() => props.rooms.filter(r => r.status === 'ACTIVE'))
const current = computed(() => mine.value.find(r => r.id === props.activeId))
const expanded = ref('')
const features = [
  [ChatLineRound,'对话与轨迹同步','回看关联咨询、处理步骤和工具结果'],
  [Box,'订单与售后','核对商品、物流进度和退款信息'],
  [MagicStick,'AI 辅助接待','选用回复话术，跟进关联工单'],
]
</script>
<template>
  <section class="seat-desk" :class="{ 'show-room':current && mobileDetail }">
    <aside class="handoff-queue">
      <header><h2>接待队列</h2><span>{{ !online ? '正在连接队列…' : waiting.length + ' 位客户等待接入' }}</span></header>
      <div class="seat-cards">
        <template v-for="(group,index) in [waiting,mine]" :key="index">
          <h3 v-if="index && group.length">我的接待 · {{ group.length }}</h3>
          <article v-for="r in group" :key="r.id" :class="{ selected:current?.id===r.id }">
            <div class="seat-identity">
              <b>{{ r.customer_name?.slice(-1) || '客' }}</b>
              <strong>{{ r.customer_name || '顾客' }}</strong>
              <span class="seat-tag" :class="{sage:index}">{{ index ? '接待中' : '人工请求' }}</span>
            </div>
            <div class="seat-product"><Box/>{{ r.item_name || '订单咨询' }}</div>
            <small v-if="r.order_id">订单 {{ r.order_id }}</small>
            <div class="seat-note" :class="{expanded:expanded===r.id}">
              <strong><Xiaoying small/>小应交接摘要</strong>
              <p>{{ brief(r) }}</p>
              <template v-if="expanded===r.id">
                <p v-if="r.latest_note">客户诉求 · {{ r.goals.join('、') }}</p>
                <p v-if="r.variant">{{ r.variant }} × {{ r.quantity }}</p>
                <p v-if="r.last_event_summary">{{ r.last_event_summary }}</p>
                <p>关联工单 · {{ r.ticket_id }}</p>
              </template>
            </div>
            <div class="seat-time"><Clock/><time :datetime="r.created_at" :title="new Date(r.created_at).toLocaleString()">{{ index ? '已接入' : waitLabel(r.created_at,now) }}</time>
              <span v-if="r.issue_type && r.issue_type!=='人工协助'"> · {{ r.issue_type }}</span>
            </div>
            <footer>
              <button class="primary-button" :disabled="busy || !online" @click="expanded=''; $emit('claim',r.id)">{{ index ? '打开聊天' : '接入' }}</button>
              <button class="seat-link" :aria-expanded="expanded===r.id" @click="expanded=expanded===r.id?'':r.id">{{ expanded===r.id?'收起摘要':'查看摘要' }}</button>
            </footer>
          </article>
        </template>
        <p v-if="online && !rooms.length" class="seat-none"><User/>暂无等待接入的客户</p>
      </div>
      <div class="seat-foot"><Connection/>{{ online ? '队列实时同步' : '队列重新连接中' }}</div>
    </aside>
    <div v-if="!current" class="seat-welcome">
      <div class="seat-intro">
        <div class="seat-orbit"><Xiaoying entering/></div>
        <h1>{{ waiting.length ? '从队列选择客户接入' : mine.length ? '打开会话，继续接待' : '小应正在值守' }}<br>小应将同步交接上下文</h1>
        <p>接入后可查看关联咨询记录、小应的处理轨迹与订单售后信息。</p>
      </div>
      <div class="seat-features">
        <section v-for="[icon,title,body] in features" :key="title">
          <component :is="icon"/><div><h3>{{ title }}</h3><p>{{ body }}</p></div>
        </section>
      </div>
      <div class="seat-metrics"><span>待接入 <b>{{ waiting.length }}</b></span><span>我接待中 <b>{{ mine.length }}</b></span></div>
    </div>
    <div v-else class="seat-active">
      <button class="seat-link seat-back" @click="$emit('back')"><ArrowLeft/>返回接待队列</button>
      <StaffRoom v-model:draft="draft" :key="current.id" :room="current" :context="context" :messages="messages" :connected="connected"
        :shop="shop" :media="media" :busy="busy" :sending="sending" @send="$emit('send',$event)"
        @details="$emit('details')" @end="$emit('end')" @ticket="$emit('ticket',$event)" @change="$emit('change',$event)">
        <slot/>
      </StaffRoom>
    </div>
  </section>
</template>
