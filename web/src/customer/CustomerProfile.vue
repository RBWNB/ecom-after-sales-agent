<script setup>
import { sound, configure, playSound } from '../sound/feedback.js'
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { ArrowRight, Headset, Bell, MagicStick, CircleCheckFilled, Close, Document, Location, Lock, Service, SwitchButton, Tickets, Wallet, Medal, Present, ChatDotRound } from '@element-plus/icons-vue'
import AddressBook from './AddressBook.vue'
import CustomerAssets from './CustomerAssets.vue'
import { portalRequest } from '../portalTransport.js'
import RollingValue from './RollingValue.vue'
import { rememberChat } from './echo.js'
import { vAmount } from '../motion.js'
import AccountAvatar from '../AccountAvatar.vue'
import ManagedImage from '../ManagedImage.vue'
import CustomerFace from './CustomerFace.vue'
import Xiaoying from './Xiaoying.vue'
import { serviceSteps } from './serviceGuide.js'

const props = defineProps({
  motionEnabled:Boolean, account:Object, orders:Array, history:Array, balance:[String,Number], failed:Boolean, warning:String, demo:Object,
})
const emit = defineEmits(['use','ask','choose','logout','avatar','retry','refresh','toggle-motion'])
const dialog = ref(null)
const panel = ref('')
const prefKey = props.demo ? 'profile-demo:reminders' : 'customer:reminders'
function getPreference() {
  try { return localStorage.getItem(prefKey)!=='off' } catch { return true }
}
const reminders = ref(getPreference())
const temporary = ref(false)
function toggle() {
  reminders.value=!reminders.value
  try { localStorage.setItem(prefKey,reminders.value?'on':'off') } catch { temporary.value=true }
}
const assets = ref(props.demo?.samples||null), error = ref(''), busy = ref(false)
const controller = new AbortController()
let background
// 静默读取不占用表单的 busy，用户主动操作优先，旧响应不能覆盖提交后的状态。
async function syncCases() {
  if (props.demo || document.hidden || !assets.value || busy.value || background) return
  const request=background=new AbortController()
  try {
    const data=await portalRequest('/api/customer/assets',{signal:request.signal})
    if (!request.signal.aborted) assets.value=data
  } catch {
    // 网络暂时中断时保留现有记录，下一轮再读。
  } finally {
    if (request===background) background=null
  }
}
function stopSync() {
  background?.abort()
  background=null
}
watch(panel,(name,_,cleanup)=>{
  if (props.demo || name!=='售后进度与工单') return
  syncCases()
  const timer=setInterval(syncCases,5000)
  document.addEventListener('visibilitychange',syncCases)
  cleanup(()=>{
    clearInterval(timer)
    document.removeEventListener('visibilitychange',syncCases)
    stopSync()
  })
})
async function refresh(order,kind) {
  if (busy.value) return
  if (props.demo) {
    const row=assets.value?.orders.find(o=>o.order_id===order)
    if (row && !row[kind]) Object.assign(row,kind==='coupon' ? {
      coupon:'CP-'+order,valid_coupon:true,coupon_end:new Date(Date.now()+30*86400000).toISOString()
    } : {invoice:'INV-'+order,invoice_date:new Date().toISOString()})
    return
  }
  stopSync()
  busy.value=true
  error.value=''
  const signal=controller.signal
  try {
    if (order) {
      await portalRequest('/api/customer/assets/'+encodeURIComponent(order)+'/'+kind,{method:'POST',signal})
      if (!signal.aborted) playSound('success')
    }
    assets.value=await portalRequest('/api/customer/assets',{signal})
  } catch (e) {
    if (signal.aborted) return
    if (order) playSound('retry')
    assets.value=null
    error.value=e.status===409?'订单状态已变化，请刷新后核对。':'暂时无法读取服务记录，请重新查询。'
  } finally { busy.value=false }
}
onMounted(()=>refresh())
onBeforeUnmount(()=>controller.abort())
const active = computed(()=>assets.value?.cases.filter(c=>['PENDING','PROCESSING'].includes(c.status)) || [])
const pending = computed(()=>props.orders.filter(o=>active.value.some(c=>c.order_id===o.id)))
const count = computed(()=>assets.value?active.value.length:null)
const covered = computed(()=>assets.value?.orders.filter(o=>o.covered && o.state!=='refunded').length)
const coupons = computed(()=>assets.value?.orders.filter(o=>o.valid_coupon && o.state==='ready').length)
const claimable = computed(()=>assets.value?.orders.filter(o=>!o.coupon && o.state==='ready').length)
const fallback = computed(()=>error.value?'重新查询':'读取中')
const signed = computed(()=>props.orders.filter(o=>o.status==='已签收'))
const shipping = computed(()=>props.orders.filter(o=>['待收货','待发货','运输中'].includes(o.status)))
const records = computed(()=>props.history.map(row=>({...row,order:props.orders.find(o=>o.id===row.order_id)})).filter(row=>row.order))
const focusOrder = computed(()=>pending.value[0] || shipping.value[0] || records.value[0]?.order || signed.value[0] || props.orders[0])
const payments = computed(()=>props.orders.filter(o=>o.simulated || props.demo))
const channels = [
  ['actions','操作反馈','登录、切换页面、加购和结算'],
  ['messages','消息收发','发送消息、收到回复和审核通知'],
  ['mascot','小应互动','打招呼、咨询和等待回复'],
]
function toggleSound(field) {
  configure(field,!sound[field])
  if (sound[field]) playSound('switch',true)
}
const services = computed(()=>[
  ['售后进度与工单',Tickets,count.value==null?fallback.value:count.value?count.value+' 件进行中':'查看记录'],
  ['收货与取件地址',Location,assets.value?.book?.length?assets.value.book.length+' 个地址':'地址管理'],
  ['发票与保修卡',Document,covered.value==null?fallback.value:covered.value+' 件保修中'],
  ['服务通知设置',Bell,reminders.value?'已开启':'已关闭'],
  ...(props.demo ? [] : [['声音设置',Headset,sound.enabled && sound.volume ? sound.volume+'%' : '静音']]),
  ['账号与安全',Lock,'已登录'],
])
const cards = computed(()=>[
  ['账户余额（演示）',Wallet,props.balance!=null?'¥'+props.balance:props.failed?'重新读取':'读取中','clay'],
  ['售后进行中',Service,count.value==null?fallback.value:count.value+' 件','sage'],
  ['保修与换货',Medal,covered.value==null?fallback.value:covered.value+' 件保修中','honey'],
  ['优惠券',Present,coupons.value==null?fallback.value:!coupons.value && claimable.value?claimable.value+' 张可领':coupons.value+' 张可用','peach'],
])
const prompts = {
  收货与取件地址:'我想核对这笔订单的收货或取件地址，该怎么操作？',
  发票与保修卡:'这笔订单如何申请发票和查询保修凭证？',
  保修与换货:'请帮我查询这件商品的保修期限和换货条件。',
  优惠券:'请帮我查询这件商品是否有可用的优惠券或售后补偿政策。',
  售后进度与工单:'请帮我查询这笔订单的售后和工单进度。',
}
const choices = computed(()=>[...shipping.value,...props.orders.filter(o=>!shipping.value.includes(o))])
function show(name) {
  if (name===cards.value[0][0] && props.failed) { emit('refresh'); return }
  if (name==='售后进行中') name='售后进度与工单'
  panel.value=name
  dialog.value.showModal()
}
const ledger=computed(()=>['售后进度与工单','优惠券','保修与换货','发票与保修卡'].includes(panel.value))
function cancelSample(id) {
  const c=props.demo?.samples.cases.find(c=>c.id===id && c.kind==='退款' && c.status==='PENDING')
  if (c) c.status='CANCELLED'
}
function consult(order,question) {
  dialog.value.close()
  emit('ask',order,question||prompts[panel.value])
}
</script>

<template>
  <main class="workspace personal">
    <div class="title-row"><h1>我的</h1><button class="exit" @click="$emit('logout')"><SwitchButton/>{{ demo?'退出模拟体验':'退出登录' }}</button></div>
    <p v-if="warning" role="alert">{{ warning }} <button @click="$emit('retry')">重新读取</button></p>
    <section class="identity panel" aria-label="个人信息">
      <div class="profile-media">
        <AccountAvatar :id="account.avatar_id" :editable="account.media_enabled" @updated="$emit('avatar',$event)">
          <CustomerFace/>
        </AccountAvatar>
        <div class="name"><h2>{{ account.display_name }}</h2><span class="badge"><CircleCheckFilled/>有应用户</span></div>
      </div>
      <div class="totals">
        <a href="#orders"><b><RollingValue :value="orders.length"/></b>累计订单</a>
        <button @click="show('售后进度与工单')"><b><RollingValue v-if="count!=null" :value="count"/><template v-else>—</template></b>售后进行中</button>
        <button @click="show('保修与换货')"><b><RollingValue v-if="covered!=null" :value="covered"/><template v-else>—</template></b>保修中</button>
      </div>
    </section>

    <section class="assets" aria-label="售后资产">
      <button v-for="[label,icon,value,tone] in cards" :key="label" class="panel asset" :class="tone" @click="show(label)">
        <span><component :is="icon"/>{{ label }}</span><strong v-if="tone==='clay' && balance!=null" v-amount="balance">¥<RollingValue :value="balance"/></strong><strong v-else>{{ value }}</strong><ArrowRight/>
      </button>
    </section>

    <div class="service-grid">
      <section class="panel menu">
        <h2>我的服务</h2>
        <button v-for="([label,icon,hint],i) in services" :key="label" @click="show(label)">
          <component :is="icon"/>{{ label }}<small :class="{badge:(i===3 && reminders) || (i===0 && count)}">{{ hint }}</small><ArrowRight/>
        </button>
        <button v-if="!demo" class="motion-setting" role="switch" :aria-checked="motionEnabled" @click="$emit('toggle-motion')">
          <MagicStick aria-hidden="true"/>界面动效<i aria-hidden="true"/>
        </button>
      </section>
      <section class="panel assistant">
        <div class="intro"><Xiaoying entering/><div><h2>小应服务摘要</h2>
          <p v-if="!orders.length">订单生成后，我会在这里帮你跟进。</p>
          <p v-else-if="reminders && count">有 {{ count }} 件售后正在处理，我可以帮你查进度。</p>
          <p v-else-if="reminders && shipping.length">还有 {{ shipping.length }} 笔订单待收货，需要我查查物流吗？</p>
          <p v-else>已关联 {{ orders.length }} 笔订单，使用和售后问题都可以问我。</p>
        </div></div>
        <button v-if="focusOrder" class="item" @click="$emit('choose',focusOrder)">
          <ManagedImage :src="focusOrder.photo" :fallback="focusOrder.photoFallback" alt=""><Tickets/></ManagedImage>
          <span><strong>{{ focusOrder.name }}</strong><small>{{ pending.includes(focusOrder)?'售后处理中':serviceSteps(focusOrder).at(-1) }} · {{ focusOrder.variant || focusOrder.date }}</small></span><ArrowRight/>
        </button>
        <div class="actions">
          <button v-if="focusOrder" class="ask" @click="rememberChat($event.currentTarget,focusOrder.id); $emit('ask',focusOrder,pending.length?prompts['售后进度与工单']:undefined)"><ChatDotRound/>问问小应</button>
          <a v-else class="ask" href="#orders">查看订单</a>
          <button @click="show('服务记录')">查看服务记录</button>
        </div>
      </section>
    </div>
    <slot/>
    <dialog :class="{ledger}" ref="dialog" @close="panel=''" aria-labelledby="personal-heading" @click.self="dialog.close()">
      <section>
        <header><h2 id="personal-heading">{{ panel==='发票与保修卡'?'保修与换货':panel }} <small v-if="ledger">演示数据</small></h2><button aria-label="关闭" @click="dialog.close()"><Close/></button></header>
        <div v-if="panel==='声音设置'" class="sound-settings" data-silent>
          <button class="entry" role="switch" :aria-checked="sound.enabled" @click="toggleSound('enabled')">
            <span><b>界面音效</b><small>在此浏览器的登录页和用户端生效</small></span><i/>
          </button>
          <div class="volume">
            <label for="sound-volume">音量 <output>{{ sound.volume }}%</output></label>
            <input id="sound-volume" type="range" min="0" max="100" :disabled="!sound.enabled"
              :value="sound.volume" @input="configure('volume',Number($event.target.value))" @change="playSound('tab',true)">
          </div>
          <button v-for="[field,title,hint] in channels" :key="field" class="entry" role="switch"
            :aria-checked="sound[field]" :disabled="!sound.enabled" @click="toggleSound(field)">
            <span>{{ title }}<small>{{ hint }}</small></span><i/>
          </button>
          <button class="listen" :disabled="!sound.enabled || !sound.volume" @click="playSound('hello',true)">
            <Headset/>试听小应回应
          </button>
        </div>
        <template v-else-if="panel===cards[0][0]">
          <strong class="amount">¥{{ balance ?? '—' }}</strong>
          <p>余额仅用于模拟购物。以下按订单列出模拟支付和退款。</p>
          <p v-if="!payments.length">暂无模拟交易记录</p>
          <div v-for="o in payments" :key="o.id" class="entry"><span>{{ o.name }}<small>{{ o.date }} · {{ o.id }}</small></span><span>−¥{{ o.price }}<small v-if="o.returned">已退回 +¥{{ o.price }}</small></span></div>
        </template>
        <template v-else-if="panel==='服务记录'">
          <p v-if="!records.length">暂无咨询记录。选择订单后就能联系小应。</p>
          <button v-for="r in records" :key="r.thread_id||r.order_id" class="entry" @click="$emit('choose',r.order,r.thread_id)"><span>{{ r.order.name }}<small>{{ r.title || r.order.date }}</small></span><ArrowRight/></button>
          <a href="#orders">查看订单</a>
        </template>
        <template v-else-if="panel==='服务通知设置'">
          <button class="entry" role="switch" :aria-checked="reminders" @click="toggle">个人中心进度提醒<i/></button>
          <p>开启后，小应会在本页摘要中提示待收货、工单和退款审核进度。{{ temporary?'当前设置仅本次有效。':'设置保存在此浏览器。' }}</p>
        </template>
        <template v-else-if="panel==='账号与安全'">
          <p>{{ account.display_name }} · 已登录</p><p>使用公共设备后，请退出当前账号。</p>
          <button class="exit" @click="dialog.close();$emit('logout')"><SwitchButton/>{{ demo?'退出模拟体验':'退出登录' }}</button>
        </template>
        <CustomerAssets v-else-if="ledger" :key="panel" :panel="panel" :orders="orders" :demo="!!demo" :assets="assets" :busy="busy" :error="error"
          @refresh="refresh" @ask="consult" @cancel="cancelSample" @use="dialog.close();$emit('use',$event)"/>
        <template v-else-if="!demo">
          <p v-if="error" role="alert">{{ error }} <button @click="refresh()">重新查询</button></p>
          <p v-else-if="!assets">正在读取…</p>
          <AddressBook v-else :entries="assets.book || []" @refresh="refresh()"/>
        </template>
        <template v-else>
          <p>选择订单咨询收货或取件地址。配送中的订单可在会话里查物流，核对是否支持改址。</p>
          <p v-if="!orders.length">暂无可关联的订单。</p>
          <button v-for="o in choices" :key="o.id" class="entry" @click="consult(o)">
            <span>{{ o.name }}<small>{{ o.date }} · {{ o.id }}</small></span>
            <small>{{ serviceSteps(o).at(-1) }}</small><ArrowRight/>
          </button>
        </template>
      </section>
    </dialog>
  </main>
</template>
<style scoped src="./profile.css"></style>
