import {test} from 'node:test'
import assert from 'node:assert/strict'
import {sounds,scenes} from '../src/sound/presets.js'
import {rate,render,waveform} from '../src/sound/engine.js'

test('all sound previews have finite, unclipped audio and quiet boundaries',()=>{
  const library=[...sounds,...scenes]
  assert.equal(new Set(library.map(c=>c.id)).size,21)
  for(const clip of library){
    const samples=render(clip)
    const peak=samples.reduce((max,x)=>Math.max(max,Math.abs(x)),0)
    assert.ok(peak>.08 && peak<.95,clip.name)
    assert.ok(Math.abs(samples[0])<1e-5 && Math.abs(samples.at(-1))<1e-5)
    assert.equal(waveform(samples,32).length,32)
  }
})

test('scene cues align with the rendered audio clock',()=>{
  for(const scene of scenes){
    const samples=render(scene)
    for(const [at,key] of scene.steps){
      const i=Math.round(at*rate/1000)
      assert.ok(sounds.some(s=>s.id===key))
      assert.ok(samples.subarray(i,i+rate*.09).some(s=>Math.abs(s)>.01),key)
    }
  }
})
