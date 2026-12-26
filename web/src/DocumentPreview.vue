<script setup>
import { computed, ref } from 'vue'
import { previewMarkdown } from './knowledgeTransport.js'

const props=defineProps({snapshot:{type:Object,required:true}})
const mode=ref(0)
const limit=ref(40)
const source=computed(()=>props.snapshot.blocks.map(block=>block.text).join('\n\n'))
// 仅解释常用排版标记。所有上传内容都由 Vue 转义，禁止执行 HTML 或加载外部图片。
const lines=computed(()=>previewMarkdown(props.snapshot).split('\n').map(text=>{
  const heading=text.match(/^#{1,6}\s+/)
  const tag=heading?'h4':text.startsWith('> ')?'blockquote':'p'
  const body=text.replace(/^(#{1,6}|>)\s+/,'').replace(/^[-*+]\s+/,'• ')
  return {tag,parts:body.split(/\*\*(.+?)\*\*/g)}
}))
</script>
<template>
  <section>
    <h3>正文预览 <small>{{ snapshot.blocks.length }} 块 · {{ source.length }} 字符</small></h3>
    <div class="segments">
      <button v-for="(label,i) in ['原文内容','分块预览','Markdown 渲染']" :key="label" :aria-pressed="mode===i" @click="mode=i">{{ label }}</button>
    </div>
    <div class="knowledge-preview" aria-label="解析预览" role="region" :key="mode">
      <pre v-if="mode===0">{{ source }}</pre>
      <template v-else-if="mode===1">
        <article v-for="(block,i) in snapshot.blocks.slice(0,limit)" :key="block.ordinal">
          <small>第 {{ i+1 }} 块 · {{ block.text.length }} 字符 {{ block.heading_path.join(' / ') }} {{ block.locator?.page?'第 '+block.locator.page+' 页':'' }}</small>
          <pre>{{ block.text }}</pre>
        </article>
        <button v-if="limit<snapshot.blocks.length" @click="limit+=40">查看更多分块</button>
      </template>
      <template v-else>
        <component v-for="(line,i) in lines.slice(0,limit)" :is="line.tag" :key="i">
          <template v-for="(part,j) in line.parts" :key="j"><strong v-if="j%2">{{ part }}</strong><template v-else>{{ part }}</template></template>
        </component>
        <button v-if="limit<lines.length" @click="limit+=40">继续阅读</button>
      </template>
    </div>
  </section>
</template>
<style scoped>
.knowledge-preview {background:var(--wash);padding:16px;border-radius:14px;max-height:360px;overflow:auto;font-size:14px;line-height:1.85}
pre,p,h4,blockquote {margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
pre {font:inherit}
h4 {font-size:17px;margin-bottom:6px}
p:empty {height:10px}
blockquote {color:var(--text-2);padding:8px}
article+article {margin-top:14px;padding-top:12px;border-top:1px dashed var(--edge)}
</style>
