import React, {useEffect,useState} from 'react'
import {fromPage,intents} from '../logPresentation.js'
import {Copy,Person,Tabs} from './Shared.jsx'

const names={user:'客户',operator:'人工坐席',assistant:'小应 AI',system:'系统'}
const date=value=>value?new Date(value).toLocaleString('zh-CN',{month:'numeric',day:'numeric',year:'numeric',hour:'2-digit',minute:'2-digit'}):''
function Empty({children}) {
  return <p className="ac-empty"><span aria-hidden="true">•‿•</span>{children}</p>
}

function Messages({path,request,session}) {
  const [messages,set]=useState([])
  const [runs,attach]=useState([])
  const [more,next]=useState(null)
  const [offset,page]=useState(0)
  const [busy,load]=useState(true)
  const [error,fail]=useState('')
  const [query,find]=useState('')
  const [role,choose]=useState('')
  const thread=session.thread_id
  useEffect(()=>{
    const controller=new AbortController()
    const {signal}=controller
    load(true)
    request(path+'/'+encodeURIComponent(thread)+'?after_sequence='+offset,{signal}).then(res=>{
      if(signal.aborted) return
      set(prev=>[...prev,...res.messages])
      next(res.has_more?res.next_sequence:null)
    }).catch(e=>{if(!signal.aborted) fail(e.message)}).finally(()=>{if(!signal.aborted) load(false)})
    return ()=>controller.abort()
  },[path,thread,request,offset])
  useEffect(()=>{
    const controller=new AbortController()
    const {signal}=controller
    // 最近的运行日志只作补充，日志缺失不阻断公开消息读取。
    request('/api/admin/logs/agent-runs?limit=100&thread_id='+encodeURIComponent(thread),{signal})
      .then(res=>{if(!signal.aborted) attach(fromPage(res))}).catch(()=>attach([]))
    return ()=>controller.abort()
  },[thread,request])
  const visible=messages.filter(m=>(!role || m.role===role) && (m.text || '').toLowerCase().includes(query.trim().toLowerCase()))
  return <section aria-label="会话消息">
    <div className="tw:flex tw:flex-wrap tw:gap-2">
      {session.order_id && <Copy label="订单" id={session.order_id}/>}<Copy label="会话" id={thread}/>
    </div>
    <input aria-label="搜索已加载消息" value={query} onChange={e=>find(e.target.value)} placeholder="搜索已加载消息"/>
    <Tabs label="按发言人筛选" items={[['','全部'],['user','客户'],['assistant','小应'],['operator','坐席']]} value={role} change={choose}/>
    {visible.map(m=>{
      const run=m.role==='assistant' && m.turn_id && runs.find(r=>r.thread_id===thread && r.turn_id===m.turn_id)
      return <article key={m.id} className={'ac-msg '+m.role}>
        <small>{names[m.role]} {m.sender_name}　{date(m.timestamp)}</small>
        <p>{m.text}</p>
        {run && <small>{intents[run.intent] && <span className="ac-tag gold">{intents[run.intent]}</span>} {run.tool_count!=null && '调用工具 '+run.tool_count+' 次'} {run.summary}</small>}
        {!!m.citations?.length && <details><summary>引用资料 · {m.citations.length} 条</summary>
          {m.citations.map((c,i)=><p key={i}>{c.title || c.source_title || '参考资料'}　{c.quote}</p>)}</details>}
      </article>
    })}
    {!busy && !visible.length && !error && <Empty>没有符合条件的消息</Empty>}
    {error?<p role="alert">{error}</p>:busy?<p>正在读取消息…</p>:more!=null && <button onClick={()=>page(more)}>更多消息</button>}
  </section>
}

export function History({row,request}) {
  const [sessions,set]=useState([])
  const [selected,pick]=useState(null)
  const [query,find]=useState('')
  const [cursor,page]=useState('')
  const [more,next]=useState(null)
  const [busy,load]=useState(true)
  const [error,fail]=useState('')
  const path='/api/admin/customers/'+encodeURIComponent(row.customer_id)+'/sessions'
  useEffect(()=>{
    const controller=new AbortController()
    const {signal}=controller
    load(true)
    request(path+(cursor?'?cursor='+encodeURIComponent(cursor):''),{signal}).then(res=>{
      if(signal.aborted) return
      set(prev=>[...prev,...res.items])
      next(res.next_cursor)
      if(!cursor) pick(res.items[0])
    }).catch(e=>{if(!signal.aborted) fail(e.message)}).finally(()=>{if(!signal.aborted) load(false)})
    return ()=>controller.abort()
  },[path,cursor,request])
  const results=sessions.filter(s=>[s.title,s.order_id,s.thread_id].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const active=results.includes(selected)?selected:results[0]
  return <div className="ac-body">
    <div className="ac-summary"><Person row={row}/><small>{more?'已加载 ':''}{sessions.length} 个会话 · {new Set(sessions.map(s=>s.order_id).filter(Boolean)).size} 笔关联订单 · 累计售后 {row.cases??'—'} 件</small></div>
    {error && <p role="alert">{error}</p>}
    {sessions.length>0?<div className="ac-columns"><aside>
      <input aria-label="搜索会话或订单" placeholder="搜索会话或订单" value={query} onChange={e=>find(e.target.value)}/>
      {results.map(s=><button key={s.thread_id} className="session-pick" aria-pressed={active===s} onClick={()=>pick(s)}>
        <strong>{s.title || '售后咨询'}</strong><small>{date(s.last_activity_at || s.created_at)}</small>
        {s.order_id && <small>订单尾号 {s.order_id.slice(-6)}</small>}</button>)}
      {more && <button disabled={busy} onClick={()=>page(more)}>更多对话</button>}
    </aside>
    {active?<Messages key={active.thread_id} session={active} path={path} request={request}/>:<Empty>未找到相关会话</Empty>}</div>:
    !error && <Empty>{busy?'正在读取对话…':'这位客户还没有和小应聊过'}</Empty>}
  </div>
}
