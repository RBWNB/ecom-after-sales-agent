<script setup>
import { ChatDotRound, Tickets, Wallet, Location, Notebook, Goods } from '@element-plus/icons-vue'
import ThemeToggle from '../ThemeToggle.vue'
import AccountAvatar from '../AccountAvatar.vue'
import { vGlide } from '../motion.js'
import './desk.css'

defineProps({ profile:Object, avatarId:String, online:Boolean, rooms:Array, tab:String, demo:Boolean })
defineEmits(['avatar','logout','change'])
const tabs = [
  ['inbox','接待',ChatDotRound], ['ticket','工单',Tickets], ['review','退款审核',Wallet],
  ['address','改址审核',Location], ['knowledge','本店语料',Notebook], ['products','本店商品',Goods],
]
const count = (rooms, status) => rooms.filter(r => r.status === status).length
</script>
<template>
  <header class="seat-head">
    <div class="seat-brand"><img src="/project-logo-256.png" alt="">有应 <span>· 坐席工作台</span></div>
    <span class="seat-env">{{ demo ? '答辩演示 · 独立样例' : '演示环境 · 数据模拟' }}</span>
    <ThemeToggle/>
    <component :is="profile.media_enabled ? 'button' : 'div'" class="seat-person"
      :aria-label="profile.media_enabled ? '编辑我的头像' : undefined" @click="profile.media_enabled && $emit('avatar')">
      <AccountAvatar :id="avatarId"/>
      <span>{{ profile.display_name }}<small><i :class="{online}"/>{{ online ? '在线' : '连接中' }} · 接待中 {{ count(rooms,'ACTIVE') }}</small></span>
    </component>
    <button v-if="!demo" class="seat-exit" @click="$emit('logout')">退出登录</button>
    <slot/>
  </header>
  <nav v-glide="tab" class="staff-sections seat-tabs" aria-label="坐席工作区">
    <button v-for="[id,label,icon] in tabs.slice(0,profile.shop_mode ? 6 : 3)" :key="id"
      :aria-pressed="tab===id" @click="$emit('change',id)">
      <component :is="icon"/>{{ label }}
      <b v-if="id==='inbox' && count(rooms,'WAITING')" aria-hidden="true">{{ count(rooms,'WAITING') }}</b>
    </button>
    <span role="status" class="seat-sr">{{ count(rooms,'WAITING') }} 位客户等待接入</span>
  </nav>
</template>
