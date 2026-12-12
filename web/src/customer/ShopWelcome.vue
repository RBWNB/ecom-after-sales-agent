<script setup>
import { onMounted, ref } from 'vue'
import { portalRequest } from '../portalTransport.js'

const props = defineProps({ order: Object, shop: Object })
const guide = ref(null)
const selected = ref(-1)
let revision = 0
async function read(index = -1) {
  if (!props.order.shopRegistered) return
  const generation = ++revision
  const previous = guide.value?.topics?.[index]
  selected.value = -1
  try {
    const next = await portalRequest('/api/customer/orders/' + encodeURIComponent(props.order.id) + '/welcome')
    if (generation !== revision) return
    guide.value = next
    // 展开前重读当前版本，删除或排序变化时不展示旧答复。
    if (previous && next.topics?.[index]?.question === previous.question) selected.value = index
  } catch {
    if (generation === revision) guide.value = null
  }
}
onMounted(() => read())
</script>
<template>
  <section class="shop-guide" aria-label="本店服务指南">
    <p>{{ guide?.greeting || '您好，欢迎来到' + shop.name + '！' }}</p>
    <p>关于这款{{ order.name }}，您想了解什么？我可以帮您查订单、看物流，或了解售后服务。</p>
    <div v-if="guide?.topics?.length" class="questions">
      <small>本店常见问题 · 演示资料</small>
      <div v-for="(topic,index) in guide.topics" :key="topic.question + index">
        <button type="button" :aria-expanded="selected === index"
          @click="selected === index ? read() : read(index)">{{ topic.question }}<span aria-hidden="true">{{ selected === index ? '−' : '＋' }}</span></button>
        <p v-if="selected === index" class="answer">{{ topic.answer }}</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.shop-guide { max-width:36rem; overflow-wrap:anywhere; line-height:1.65; margin-top:4px;
  padding:10px 15px; background:var(--night-panel,white); border:1px solid var(--line); border-radius:3px 14px 14px }
.shop-guide p { margin:.3rem 0; border:0; padding:0; background:transparent }
.questions { margin-top:.65rem }
.questions button { background:transparent; border:0; border-top:1px solid var(--night-edge,#e6e7e2);
  color:var(--night-accent,#336556); font:inherit; text-align:left; display:flex; justify-content:space-between;
  width:100%; min-height:42px; padding:.55rem 0; gap:1rem; align-items:center }
.answer { white-space:pre-wrap; font-size:.94em }
</style>
