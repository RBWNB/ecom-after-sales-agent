<script setup>
// 文本节点始终是完整原值。装饰性数字列只在首次挂载时滚动，不插值业务数据。
defineProps({ value:[String,Number] })
const reel = digit => '0123456789'.slice(0,Number(digit)+1).split('').join('\n')
</script>
<template>
  <span class="rolling">
    <span class="original">{{ value }}</span>
    <span class="digits" aria-hidden="true">
      <span v-for="(char,i) in String(value)" :key="i" class="cell"
        :data-reel="Number(char)>0 ? reel(char) : char"
        :style="{'--start':Number(char)>0 ? '-'+char+'em' : '0em'}"></span>
    </span>
  </span>
</template>
<style scoped>
.rolling {display:inline-block;font-variant-numeric:tabular-nums}
.digits {display:none}
@media(prefers-reduced-motion:no-preference) {
  .original {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  .digits {display:inline-flex;user-select:none;line-height:1}
  .cell {overflow:hidden;height:1em}
  .cell::before {
    content:attr(data-reel);display:block;white-space:pre;transform:translateY(var(--start));
    animation:roll 600ms cubic-bezier(.22,1,.36,1);
  }
  @keyframes roll {from {transform:translateY(0)}}
}
</style>
