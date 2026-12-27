<script setup>
import { onBeforeUnmount, onMounted, ref, watchEffect } from 'vue'

const props=defineProps({panel:String,assets:Object,orders:Array,demo:Boolean,busy:Boolean,error:String})
const emit=defineEmits(['refresh','ask','use','cancel'])
const host=ref(null)
let root,stop
onMounted(async()=>{
  const {mount}=await import('./services/ServiceLedger.jsx')
  if (!host.value) return
  root=mount(host.value)
  stop=watchEffect(()=>{
    const byId=new Map(props.orders.map(p=>[p.id,p]))
    const rows=(props.assets?.orders||[]).map(o=>{
      const product=byId.get(o.source||o.order_id) || {name:o.item_name}
      return {...o,product,signed:o.signed || (o.state==='ready'?product.shipment?.last_event_at:null)}
    })
    const indexed=new Map(rows.map(o=>[o.order_id,o]))
    const cases=(props.assets?.cases||[]).map(c=>({
      ...indexed.get(c.order_id),product:byId.get(c.order_id)||{name:'店铺售后'},...c,
    }))
    root.render({panel:props.panel,rows,cases,demo:props.demo,loading:!props.assets,busy:props.busy,error:props.error,
      issue:(o,kind)=>emit('refresh',o?.order_id,kind),ask:(o,prompt)=>emit('ask',o.product,prompt),
      use:o=>emit('use',o.coupon),cancel:o=>emit('cancel',o.id)})
  })
})
onBeforeUnmount(()=>{stop?.();root?.unmount()})
</script>
<template><div ref="host"><p role="status">正在整理服务记录…</p></div></template>
