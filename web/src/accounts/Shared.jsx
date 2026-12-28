import React, {useLayoutEffect, useRef, useState} from 'react'
import {h, render} from 'vue'
import PortalSelect from '../PortalSelect.vue'

const icons = {
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12M6 18L18 6',
  search:'M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0',
  chat:'M4 16a9 8 0 1 1 5 3l-6 2zM8 11h.1m4 0h.1m4 0h.1',
  shop:'M4 10v11h16V10M5 3h14l3 6q-3 5-7 1-3 4-6 0-4 4-7-1zM9 21v-6h6v6',
  user:'M4 21a8 7 0 0 1 16 0M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  warn:'M12 3L2 21h20zM12 10v4m0 3v.2',
  copy:'M9 8h11v13H9zM5 16H3V3h11v2',
  eye:'M2 12Q12-3 22 12 12 27 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  hide:'M3 3l18 18M4 9l-2 3q5 8 13 7M9 5q8-1 13 7l-2 3',
  left:'M15 6l-6 6 6 6', right:'M9 6l6 6-6 6'
}
export function Icon({name}) {
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[name]}/></svg>
}

// 在 React 页面复用站内选择器，浮层随原生 dialog 一起进入顶层。
export function Select({value, change, ...props}) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const node = ref.current
    return () => render(null,node)
  },[])
  useLayoutEffect(() => {
    render(h(PortalSelect,{...props,modelValue:value,'onUpdate:modelValue':change,
      appendTo:ref.current.closest('dialog') || undefined}),ref.current)
  })
  return <div ref={ref}/>
}
export function Person({row}) {
  return <div className="ac-person"><span className={'ac-avatar '+row.role} aria-hidden="true">{Array.from(row.display_name)[0]}</span>
    <div><strong>{row.display_name}</strong><small>{row.username}</small></div></div>
}
export function Copy({label,id}) {
  const [status,set] = useState('')
  return <button type="button" className="ac-code" title={id} aria-label={'复制'+label+' '+id}
    onClick={async()=>{try {await navigator.clipboard.writeText(id);set('已复制')} catch {set(id)}}}>
    {status || label+' '+(id.length>13?'…'+id.slice(-8):id)}<Icon name="copy"/></button>
}
export function Tabs({items,value,change,label}) {
  return <div className="ac-tabs" role="group" aria-label={label}>{items.map(([key,text,count])=>
    <button type="button" key={key} aria-pressed={key===value} onClick={()=>change(key)}>{text}{count!=null && <b>{count}</b>}</button>)}</div>
}
