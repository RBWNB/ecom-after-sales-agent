<script setup>
import { center, particle, play, enabled } from './motion'
import { Plus } from '@element-plus/icons-vue'
const emit = defineEmits(['add'])
function add(event) {
  emit('add')
  const source = event.currentTarget
  const cart = document.querySelector('.tabs button:nth-of-type(2) svg')
  if (!enabled.value || !cart) return
  play(source,{transform:['scale(.9)','scale(1.08)','scale(1)']})
  particle('one',center(source.previousElementSibling),[
    {transform:'translate(26px,0)',opacity:1},{transform:'translate(32px,-58px)',opacity:0}
  ],1000,{},'+1')
  const start = center(source), end = center(cart)
  for (let i=0;i<3;i++) {
    const frames = Array.from({length:21},(_,j)=>{
      const t = j/20
      const arc = 4*t*(1-t)
      const x = (end.x-start.x)*t + (i-1)*24*arc
      const y = (end.y-start.y)*t - (88+i*13)*arc
      return {transform:'translate('+x+'px,'+y+'px) scale('+(1-i*.16-t*.32)+')',opacity:j===20?0:1}
    })
    particle('seed',start,frames,380,{delay:32*i,easing:'linear'})
  }
}
</script>
<template><button class="primary plus" @click="add"><Plus/></button></template>
