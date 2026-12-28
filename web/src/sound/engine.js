const tau=2*Math.PI
export const rate=44100
// 先合成单声道 PCM，试听与缩略波形共用它。情景各层在同一采样时钟上对齐。
export function render(clip){
  const samples=new Float32Array(Math.ceil(rate*clip.ms/1000))
  for(const {at,kind,from,to,ms,level} of clip.layers){
    const offset=Math.round(at*rate/1000), length=Math.floor(ms*rate/1000)
    let phase=0,seed=731,low=0,slow=0
    for(let i=0;i<length;i++){
      const t=i/rate,x=i/(length-1),p=tau*from*t
      const env=Math.min(1,t/.003)*Math.exp(-5*x)*Math.min(1,(1-x)*14)
      let value
      if(kind==='air'){
        seed=(Math.imul(seed,1664525)+1013904223)>>>0
        const noise=seed/2147483648-1
        const cutoff=tau*(from+(to-from)*x)/rate
        low+=cutoff*(noise-low)
        slow+=cutoff*.31*(low-slow)
        value=2.7*(low-slow)*Math.sin(Math.PI*x)**2
      }else if(kind==='wood'){
        value=env*(Math.sin(p)+.39*Math.sin(1.57*p)+.25*Math.sin(2.38*p))
      }else if(kind==='bell'){
        value=env*(Math.sin(p)+Math.exp(-5*x)*(.25*Math.sin(2.006*p)+.1*Math.sin(3.98*p)))
      }else{
        phase+=tau*(from+(to-from)*(1-Math.exp(-6*x)))/rate
        value=env*(Math.sin(phase)+.12*Math.sin(phase*2))
      }
      samples[offset+i]+=level*value
    }
  }
  return samples
}

export function waveform(samples,count){
  return Array.from({length:count},(_,i)=>{
    let peak=0
    for(let j=Math.floor(i*samples.length/count);j<(i+1)*samples.length/count;j++) peak=Math.max(peak,Math.abs(samples[j]))
    return Math.max(3,Math.round(40*Math.sqrt(peak)))
  })
}

export function createPlayer(){
  let context,output,active,revision=0
  function volume(value){
    if(output) output.gain.setTargetAtTime(value/100,context.currentTime,.008)
  }
  function stop(){
    revision++
    if(!active)return
    const {source,gain}=active
    active=null
    gain.gain.setTargetAtTime(0,context.currentTime,.002)
    source.stop(context.currentTime+.012)
  }
  async function unlock(level){
    if(!context){
      const Audio=window.AudioContext||window.webkitAudioContext
      context=new Audio()
      output=context.createGain()
      output.gain.value=level/100
      output.connect(context.destination)
    }
    if(context.state!=='running')await context.resume()
  }
  async function start(samples,level,onStart,onEnd){
    stop()
    const token=revision
    await unlock(level)
    if(token!==revision)return
    volume(level)
    const buffer=context.createBuffer(1,samples.length,rate)
    buffer.copyToChannel(samples,0)
    const source=context.createBufferSource(),gain=context.createGain()
    source.buffer=buffer
    source.connect(gain).connect(output)
    active={source,gain}
    source.onended=()=>{
      source.disconnect()
      gain.disconnect()
      if(token!==revision)return
      active=null
      onEnd?.()
    }
    const at=context.currentTime
    source.start(at)
    onStart?.(()=>1000*(context.currentTime-at))
  }
  return {unlock,start,stop,volume,dispose(){stop();context?.close()}}
}
