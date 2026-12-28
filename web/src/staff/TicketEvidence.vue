<script setup>
import {ref,onMounted,onBeforeUnmount,watch} from 'vue'
import {portalRequest} from '../portalTransport.js'
import '../caseEvidence.css'
const props=defineProps({id:String,updated:String})
const rows=ref([])
const path=()=>'/api/tickets/evidence/ticket/'+encodeURIComponent(props.id)
let controller
async function load(){
  controller?.abort()
  controller=new AbortController()
  const {signal}=controller
  rows.value=[]
  try{
    const data=await portalRequest(path(),{signal})
    if(!signal.aborted) rows.value=data
  }catch{if(!signal.aborted)rows.value=null}
}
onMounted(load)
watch(()=>[props.id,props.updated],load)
onBeforeUnmount(()=>controller?.abort())
</script>
<template>
  <button v-if="!rows" @click="load">重新读取凭证</button>
  <section v-else-if="rows.length" class="case-proof">
    <h2>顾客补充凭证 · {{ rows.length }}</h2>
    <div v-for="(row,i) in rows" :key="i">
      <small>{{ new Date(row.created).toLocaleString() }}</small><p>{{ row.note }}</p>
      <a v-if="row.photo" :href="path()+'/'+row.photo" target="_blank" rel="noreferrer"><img :src="path()+'/'+row.photo" alt="查看凭证原图"></a>
    </div>
  </section>
</template>
