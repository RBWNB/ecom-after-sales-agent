<script setup>
import { Goods, ShoppingCart, Box, ChatDotRound, User } from '@element-plus/icons-vue'
import { center, particle } from './motion'
defineProps({page:String, count:Number, unread:Boolean})
const emit = defineEmits(['visit'])
const icons = [Goods,ShoppingCart,Box,ChatDotRound,User]
const labels = ['商城','购物车','我的订单','客服消息','我的']
function choose(event, index) {
  particle('ring',center(event.currentTarget.querySelector('svg')),[
    {transform:'scale(.12)',opacity:.8},{transform:'scale(1)',opacity:0}
  ],400)
  emit('visit',index)
}
</script>
<template>
  <nav class="tabs" aria-label="顾客导航">
    <i class="slider" :style="{transform:'translateX('+labels.indexOf(page)*100+'%)'}"></i>
    <button v-for="(name,i) in labels" :key="name" :aria-current="name===page?'page':null" @click="choose($event,i)">
      <component :is="icons[i]"/>{{ name }}
      <b v-if="i===1 && count" class="badge" :key="count">{{count}}</b>
      <i v-if="i===3 && unread" class="dot"></i>
    </button>
  </nav>
</template>
