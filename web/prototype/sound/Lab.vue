<script setup>
import {computed,ref,onUnmounted,watch} from 'vue'
import {ShoppingCart,ChatDotRound,Unlock,Headset} from '@element-plus/icons-vue'
import {sounds,scenes} from '../../src/sound/presets.js'
import {render,waveform,createPlayer} from '../../src/sound/engine.js'
import Listener from './Listener.vue'

const player=createPlayer()
const icons=[ShoppingCart,ChatDotRound,Unlock]
const groups=['全部','气泡','轻触','暖铃','回声']
const group=ref('全部')
const clips=[...sounds,...scenes].map(clip=>{
  const samples=render(clip)
  return {...clip,samples,short:waveform(samples,32),long:waveform(samples,72)}
})
const library=computed(()=>clips.filter(s=>!s.steps && (group.value==='全部'||s.group===group.value)))
const selected=ref(clips[0].id)
const current=computed(()=>clips.find(c=>c.id===selected.value))
const playing=ref(false),elapsed=ref(0),level=ref(30),muted=ref(false),error=ref('')
try {
  const pref=JSON.parse(localStorage.getItem('youying-lab-volume'))
  if(pref?.level>0 && pref.level<=100)level.value=pref.level
  muted.value=pref?.muted===true
}catch{}
const output=computed(()=>muted.value?0:level.value)
watch([level,muted],()=>{
  player.volume(output.value)
  try{localStorage.setItem('youying-lab-volume',JSON.stringify({level:level.value,muted:muted.value}))}catch{}
})
function adjust(e){
  const value=Number(e.target.value)
  if(value)level.value=value
  muted.value=!value
}
let frame
function reset(){
  cancelAnimationFrame(frame)
  playing.value=false
  elapsed.value=0
}
function stop(){player.stop();reset()}
async function play(id){
  if(playing.value && selected.value===id){stop();return}
  reset()
  error.value=''
  selected.value=id
  if(muted.value){error.value='已静音，点击音量图标恢复声音。';return}
  const clip=current.value
  try{
    await player.start(clip.samples,level.value,clock=>{
      playing.value=true
      function update(){elapsed.value=clock();frame=requestAnimationFrame(update)}
      update()
    },reset)
  }catch{reset();error.value='音频未能启动，请在浏览器中允许播放声音后重试。'}
}
watch(muted,m=>{error.value='';if(m)stop()})
const active=id=>playing.value&&id===selected.value
const seconds=ms=>(Math.round(ms/10)/100).toFixed(2)+' s'
const cue=computed(()=>playing.value?current.value.steps?.findLast(([at])=>at<=elapsed.value)?.[1]:null)
const lit=(clip,i,n)=>active(clip.id)&&elapsed.value/clip.ms>=i/n
function hide(){if(document.hidden)stop()}
document.addEventListener('visibilitychange',hide)
onUnmounted(()=>{document.removeEventListener('visibilitychange',hide);reset();player.dispose()})
</script>
<template>
<header><div class="wrap top">
  <img src="/project-logo-256.png" width="35" height="35" alt=""><b>有应</b><span class="divider"></span><h1>声音实验室</h1>
  <div class="volume">
    <button :aria-label="muted?'取消静音':'静音'" :title="muted?'取消静音':'静音'" @click="muted=!muted">
      <svg viewBox="0 0 24 24" width="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M3 9h4l5-4v14l-5-4H3z"/><path :d="muted?'M16 9l6 6m0-6-6 6':'M16 8q4 4 0 8m3-11q7 7 0 14'"/>
      </svg>
    </button>
    <input type="range" aria-label="试听音量" :value="output" @input="adjust" :style="{'--v':output+'%'}"><span>{{output}}%</span>
  </div>
</div></header>
<main class="wrap">
  <section class="hero" :class="{playing}" data-enter>
    <div class="copy">
      <div class="eyebrow"><Headset/>{{current.steps?'情景试听':'音效试听'}}<i></i>{{seconds(current.ms)}}</div>
      <h2 aria-live="polite">{{current.name}}</h2>
      <p v-if="!current.steps">{{current.description}}</p>
      <div v-else class="steps"><span v-for="([at,key,text],i) in current.steps" :key="key" :class="{on:playing&&elapsed>=at}">{{i?' → ':''}}{{text}}</span></div>
      <div class="controls">
        <button class="play" @click="play(selected)"><i :class="playing?'stop':'triangle'"></i>{{playing?'停止':'试听'}}</button>
        <div class="wave big" aria-hidden="true"><i v-for="(h,i) in current.long" :key="i" :style="{height:h+'px'}" :class="{lit:lit(current,i,72)}"></i></div>
      </div>
    </div>
    <button class="art" aria-label="试听小应回应" @click="play('hello')"><Listener/></button>
  </section>
  <div role="status" class="alert" v-if="error">{{error}}</div>
  <h2 class="heading">情景试听</h2>
  <div class="grid scenarios">
    <button v-for="(clip,i) in clips.filter(c=>c.steps)" :key="clip.id" :class="['card','scene'+i,{chosen:selected===clip.id}]" @click="play(clip.id)">
      <span class="tile" :class="active(clip.id)?cue:null">
        <component :is="icons[i]"/>
        <span v-if="active(clip.id)" aria-hidden="true" class="effect">{{({cart:'+1',think:'•••',reply:'!',verify:'✓',success:'✦'})[cue]}}</span>
      </span>
      <span class="words"><strong>{{clip.name}}</strong><small><span v-for="([at,key,label],n) in clip.steps" :key="key" :class="{on:active(clip.id)&&elapsed>=at}">{{n?' · ':''}}{{label}}</span></small></span>
      <span class="disc"><i :class="active(clip.id)?'stop':'triangle'"></i></span>
    </button>
  </div>
  <div class="library">
    <h2 class="heading">音效库 <small>{{library.length}}</small></h2>
    <div class="filters"><button v-for="g in groups" :key="g" :aria-pressed="group===g" @click="group=g">{{g}}</button></div>
  </div>
  <div class="grid sounds">
    <button v-for="clip in library" :key="clip.id" :class="['card',{chosen:selected===clip.id}]" :data-group="clip.group" @click="play(clip.id)">
      <span class="disc"><i :class="active(clip.id)?'stop':'triangle'"></i></span>
      <span class="words"><strong>{{clip.name}}</strong><small>{{clip.group}} · {{seconds(clip.ms)}}</small></span>
      <span class="wave" aria-hidden="true"><i v-for="(h,i) in clip.short" :key="i" :style="{height:h+'px'}" :class="{lit:lit(clip,i,32)}"></i></span>
    </button>
  </div>
</main>
</template>
