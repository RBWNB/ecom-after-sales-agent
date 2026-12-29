import React, {useEffect,useLayoutEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Icon, Person, Select, Tabs} from './Shared.jsx'
import {History} from './History.jsx'
import {Create, Assignment} from './Forms.jsx'
import './accounts.css'

const base = '/api/admin/accounts'
const size = 8
async function directory(request,signal) {
  const rows = []
  // 服务端按账号排序，每次最多返回 20 条。筛选与计数使用整个目录。
  while (!signal.aborted) {
    const page = await request(base+'?offset='+rows.length,{signal})
    rows.push(...page.items)
    if (!page.has_more || !page.items.length) return rows
  }
}

function Sheet({kind,row:account,close,save,busy,error,...props}) {
  const [metrics,update] = useState(null)
  const [unavailable,mark] = useState(false)
  const row = {...account,...metrics}
  useEffect(()=>{
    if(kind!=='shop' && kind!=='history') return
    const controller = new AbortController()
    const {signal} = controller
    let timer
    async function read() {
      try {
        const result = await props.request(base+'/'+encodeURIComponent(account.id)+'/activity',{signal})
        if(signal.aborted) return
        update(result)
        mark(false)
      } catch {
        if(signal.aborted) return
        update(null)
        mark(true)
      }
      timer=setTimeout(read,5000)
    }
    read()
    return ()=>{controller.abort(); clearTimeout(timer)}
  },[kind,account?.id,props.request])
  const changed = kind==='shop' && row.shop_id!==account.shop_id
  const ref = useRef(null)
  const title = {create:'新建账号',history:'会话记录',shop:row?.shop_id?'调整店铺':'分配店铺',status:row?.enabled?'停用账号':'启用账号'}[kind]
  useLayoutEffect(()=>{
    const node = ref.current
    node.showModal()
    return ()=>node.close()
  },[])
  return <dialog className={'account-sheet ac-'+kind} ref={ref} aria-labelledby="ac-title"
    onCancel={e=>{e.preventDefault(); if(!busy) close()}}>
    <header className="ac-head"><h2 id="ac-title">{title}</h2><button className="ac-x" aria-label="关闭" disabled={busy} onClick={close}><Icon name="close"/></button></header>
    {unavailable && <div role="alert">暂时无法读取统计，正在重试…</div>}
    {changed && <div role="alert">店铺归属已变化，请刷新页面后再调整。</div>}
    {kind==='history'? <History row={row} request={props.request}/> :
      <form onSubmit={e=>{e.preventDefault();save(Object.fromEntries(new FormData(e.currentTarget)))}}>
        <div className="ac-body">
          {kind==='create'? <Create {...props} busy={busy}/> : kind==='shop'? <Assignment {...props} busy={busy} row={row}/> :
            <><Person row={row}/><p>{row.enabled?'停用后，当前登录会失效，该账号将无法继续登录。':'启用后，该账号可以重新登录。'}</p></>}
        </div>
        {error && <div role="alert">{error}</div>}
        <footer><button type="button" disabled={busy} onClick={close}>取消</button>
          <button className="ac-main" disabled={busy || changed || (kind==='shop' && (!props.shop || props.shop===row.shop_id))}>
            {busy?'正在保存…':kind==='shop'?'保存分配':kind==='create'?'创建账号':row.enabled?'确认停用':'确认启用'}</button></footer>
      </form>}
  </dialog>
}

function Directory({request,shopMode}) {
  const [rows,setRows] = useState([])
  const [shops,setShops] = useState([])
  const [profiles,setProfiles] = useState([])
  const [query,search] = useState('')
  const [filter,choose] = useState('')
  const [scope,scopeTo] = useState('')
  const [page,go] = useState(1)
  const [modal,show] = useState(null)
  const [shop,setShop] = useState(null)
  const [error,fail] = useState('')
  const [loading,load] = useState(true)
  const [busy,lock] = useState(false)
  const [notice,notify] = useState('')
  useEffect(()=>{
    const controller = new AbortController()
    const {signal} = controller
    Promise.all([directory(request,signal),request('/api/admin/customers/unbound',{signal}),
      shopMode?request('/api/admin/shops',{signal}):[]]).then(([accounts,people,stores])=>{
      if(signal.aborted) return
      setRows(accounts)
      setProfiles(people)
      setShops(stores.map(s=>({value:s.shop_id,label:s.display_name})))
    }).catch(e=>{if(!signal.aborted) fail(e.message)}).finally(()=>load(false))
    return ()=>controller.abort()
  },[request,shopMode])
  useEffect(()=>{
    if(!notice) return
    const timer=setTimeout(()=>notify(''),3200)
    return ()=>clearTimeout(timer)
  },[notice])
  function open(kind,row) {
    fail(''); notify(''); setShop(row?.shop_id || null)
    show(kind?{kind,row}:null)
  }
  async function save(data) {
    if(busy) return
    const {row,kind} = modal
    if(kind==='create' && data.role==='AGENT' && shopMode && !data.shop_id) return fail('请选择负责店铺')
    lock(true); fail('')
    try {
      if(kind==='create') {
        const body = {...data,username:data.username.trim().toLowerCase(),display_name:data.display_name.trim(),
          customer_id:data.customer_id || null,shop_id:data.shop_id || null}
        const account = await request(base,{method:'POST',body})
        setRows([account,...rows])
        setProfiles(profiles.filter(p=>p.customer_id!==body.customer_id))
        choose('');scopeTo('');search('');go(1)
        notify('账号已创建')
      } else {
        const assign = kind==='shop'
        const body = assign?{shop_id:shop}:{enabled:!row.enabled}
        await request(base+'/'+encodeURIComponent(row.id)+(assign?'/shop':''),{method:'PATCH',body})
        setRows(rows.map(r=>r.id===row.id?{...r,...body}:r))
        notify(assign?'店铺分配已保存':row.enabled?'账号已停用':'账号已启用')
      }
      show(null)
    } catch(e) {fail(e.message)} finally {lock(false)}
  }
  const matches = rows.filter(r=>(!scope || r.shop_id===scope) &&
    (r.display_name+' '+r.username).toLowerCase().includes(query.trim().toLowerCase()))
  const by = key=>matches.filter(r=>key==='off'?!r.enabled:!key || r.role===key)
  const filtered = by(filter)
  const last = Math.max(1,Math.ceil(filtered.length/size))
  const current = Math.min(page,last)
  const tabs = [['','全部'],['CUSTOMER','客户'],['AGENT','坐席'],['off','已停用']]
  return <section className="ac" aria-label="账号管理">
    <header className="ac-head"><h2>账号管理</h2>
      <button className="ac-main" disabled={loading || !!(error && !modal)} onClick={()=>open('create')}><Icon name="plus"/>新建账号</button></header>
    <div className="ac-tools">
      <Tabs label="账号分类" items={tabs.map(([k,t])=>[k,t,by(k).length])} value={filter} change={k=>{choose(k);go(1)}}/>
      <div className="ac-fields"><label className="ac-search"><Icon name="search"/><input aria-label="搜索名称或账号" placeholder="搜索名称或账号" value={query} onChange={e=>{search(e.target.value);go(1)}}/></label>
        {shopMode && <Select label="按店铺筛选" value={scope} change={k=>{scopeTo(k);go(1)}} options={[{value:'',label:'全部店铺'},...shops]}/>}</div>
    </div>
    <div className="ac-row ac-label" aria-hidden="true"><span>名称与账号</span><span>角色与归属</span><span>状态</span><span>操作</span></div>
    {error && !modal?<div role="alert">{error}</div>:loading?<p role="status">正在读取账号…</p>:!filtered.length?<p>没有符合条件的账号</p>:
    <ul>{filtered.slice((current-1)*size,current*size).map(r=>
      <li key={r.id} className="ac-row">
        <Person row={r}/>
        <div className="ac-role">{r.role==='AGENT'?<><span className="ac-tag gold">坐席</span>
          {shopMode && <span className="ac-tag">{shops.find(s=>s.value===r.shop_id)?.label || '待分配店铺'}</span>}</>:<span className="ac-tag sage">客户</span>}</div>
        <span className={'ac-tag ac-dot '+(r.enabled?'sage':'')}>{r.enabled?'已启用':'已停用'}</span>
        <div className="ac-actions">
          {r.customer_id && <button onClick={()=>open('history',r)}><Icon name="chat"/>查看对话</button>}
          {r.role==='AGENT' && shopMode && <button onClick={()=>open('shop',r)}><Icon name="shop"/>{r.shop_id?'调整店铺':'分配店铺'}</button>}
          <button className="ac-secondary" onClick={()=>open('status',r)}>{r.enabled?'停用':'启用'}</button>
        </div>
      </li>)}</ul>}
    <footer><span>共 {filtered.length} 个账号</span>
      <button aria-label="上一页" disabled={current===1} onClick={()=>go(current-1)}><Icon name="left"/></button>{current} / {last}
      <button aria-label="下一页" disabled={current===last} onClick={()=>go(current+1)}><Icon name="right"/></button></footer>
    {notice && <div className="ac-toast" role="status">{notice}</div>}
    {modal && <Sheet {...modal} {...{request,shopMode,shops,profiles,rows,shop,setShop,save,busy,error}} close={()=>open(null)}/>}
  </section>
}
export function mount(node,request,shopMode) {
  const root=createRoot(node)
  root.render(<Directory request={request} shopMode={shopMode}/>)
  return root
}
