<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import KnowledgeLibrary from '../../src/KnowledgeLibrary.vue'
import { createDocumentDemo } from './documents.js'
import ReviewDesk from '../../src/staff/reviews/ReviewDesk.vue'
import StaffBar from '../../src/staff/StaffBar.vue'
import StaffInbox from '../../src/staff/StaffInbox.vue'

// 独立答辩样例，不初始化登录、WebSocket、退款或工单写入。
const profile = { display_name:'木川坐席', shop_mode:true }
const reviewSession = new Map()
const review = ref(['#review','#address'].includes(location.hash) ? location.hash.slice(1) : '')
const documents = ref(location.hash==='#documents')
const demoApi = createDocumentDemo()
const active = ref(location.hash === '#active')
const detail = ref(active.value)
const draft = ref('')
const replies = ref([])
const dialog = ref(null)
const title = ref('')
const room = {
  id:'demo', customer_name:'小周', ticket_id:'TK-DEMO-01', order_id:'MC12010999',
  item_name:'林间 LED 阅读台灯', variant:'鼠尾草绿 · 可调光', quantity:1, amount:'219.00', photo_key:'lamp',
  order_status:'DELIVERED', logistics_status:'DELIVERED', last_event_summary:'包裹已签收',
  created_at:new Date(Date.now()-120000).toISOString(), issue_type:'售后排查',
  goals:['台灯调光失灵，已尝试重新通电，客户希望转人工确认能否换货。'],
}
const rooms = computed(() => [{ ...room, status:active.value?'ACTIVE':'WAITING' }])
const context = [{
  ...room, completed_actions:'已核对订单和签收状态。', next_action:'请客户补充调光按键的照片，再核对换货条件。',
  conversation:[
    {role:'客户',content:'台灯能亮，但是长按没法调光。重新通电也没用，可以换货吗？'},
    {role:'售后助手',content:'我查到这盏台灯已签收。您试过重新通电了，我把情况一起交给店铺坐席，帮您确认换货条件。',
      steps:[{tool:'query_order',ok:true,duration_ms:72},{tool:'query_logistics',ok:true,duration_ms:85}]},
  ],
}]
const events = [
  {key:'transfer',sender_role:'SYSTEM',content:'小应已转交咨询 · 木川坐席已接入'},
  {key:'hello',sender_role:'AGENT',sender_name:'木川坐席',content:'小周您好，我来跟进台灯的调光问题。'},
  {key:'question',sender_role:'CUSTOMER',sender_name:'小周',content:'好的，需要我拍哪里？'},
]
function toggle(value) {
  active.value = detail.value = value
  replies.value = []
  draft.value = ''
  history.replaceState(null,'',value?'#active':'#waiting')
}
function send(text) {
  replies.value.push({key:replies.value.length, sender_role:'AGENT',sender_name:'木川坐席',content:text.trim()})
  draft.value = ''
}
function syncReview() {
  const id = location.hash.slice(1)
  if (id==='review' || id==='address') show(id)
}
onMounted(()=>window.addEventListener('hashchange',syncReview))
onBeforeUnmount(()=>window.removeEventListener('hashchange',syncReview))
function show(id) {
  if (id==='review' || id==='address') {
    review.value=id
    documents.value=false
    history.replaceState(null,'','#'+id)
    return
  }
  if (id==='inbox' || id==='knowledge') {
    review.value=''
    documents.value=id==='knowledge'
    detail.value=active.value
    history.replaceState(null,'',documents.value?'#documents':active.value?'#active':'#waiting')
    return
  }
  title.value = {ticket:'关联工单',products:'本店商品',details:'会话详情'}[id]
  dialog.value.showModal()
}
</script>
<template>
  <main class="page-shell staff-shell" :class="{'staff-inbox':!documents && !review}">
    <StaffBar :profile="profile" online :rooms="rooms" :tab="review || (documents?'knowledge':'inbox')" demo @change="show">
      <button v-if="!documents && !review" class="quiet-button" @click="toggle(!active)">{{ active?'重置演示':'演示接入' }}</button>
    </StaffBar>
    <ReviewDesk v-if="review" :key="review" :kind="review" :session="reviewSession" preview/>
    <KnowledgeLibrary v-else-if="documents" staff :demo-api="demoApi"/>
    <StaffInbox v-else :rooms="rooms" :active-id="active?'demo':''" :mobile-detail="detail" v-model:draft="draft"
      :context="context" :messages="[...events,...replies]" online connected shop
      @claim="toggle(true)" @end="toggle(false)" @back="detail=false" @change="show"
      @ticket="show('ticket')" @details="show('details')" @send="send"/>
    <dialog ref="dialog" aria-label="演示说明">
      <h2>{{ title }} · 接待演示</h2><p>{{ room.ticket_id }} · {{ room.order_id }}</p>
      <p>{{ room.goals[0] }}</p><p>样例数据仅用于接待演示。业务操作请使用登录后的工作台。</p>
      <button class="quiet-button" @click="dialog.close()">关闭</button>
    </dialog>
  </main>
</template>
<style scoped>
dialog { width:min(420px,92vw); border:1px solid var(--edge); color:inherit; background:var(--paper); border-radius:18px; padding:22px; }
dialog::backdrop { background:#211a1438; }
</style>
