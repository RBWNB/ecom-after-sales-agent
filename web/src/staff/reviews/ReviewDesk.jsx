import {Evidence} from '../../customer/services/CaseActions.jsx'
import '../../caseEvidence.css'
import React, {useState, useEffect, useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {reviewStatus} from '../../refundReviewTransport.js'
import {sample, actions, advice, transition} from './samples.js'
import {summary, shopQueue, detail, writeShop, suggest, snapshotRows, dateLabel, orderLabels, logisticsLabels} from './shop.js'
import lamp from '../../../prototype/customer/photos/lamp.jpg'
import earbuds from '../../../prototype/customer/photos/earbuds.jpg'
import keyboard from '../../../prototype/customer/photos/keyboard.jpg'
import './reviews.css'

const photos = {lamp, earbuds, keyboard}
const source = {AI:'智能客服', STAFF:'人工表单', LEGACY:'历史申请'}
const labels = {cancelled:'已撤销',waiting:'待领取',active:'审核中',approved:'已通过',rejected:'已驳回',info:'待补证'}
const done = row => ['approved','rejected','cancelled'].includes(row.state)
const paths = {
  refresh:'M20 11a8 8 0 1 0-2 6M20 4v7h-7',
  clock:'M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18M12 7v5l3 2',
  check:'M4 12l5 5L20 6', close:'M6 6l12 12M6 18 18 6',
  inbox:'M3 13l3-9h12l3 9v6H3zM3 13h6l1 2h4l1-2h6',
  file:'M6 3h12v18H6zM9 8h6M9 12h6M9 16h3',
  pin:'M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0M12 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6',
  arrow:'M4 12h16m-6-6 6 6-6 6', back:'M20 12H4m6-6-6 6 6 6',
}
function Icon({name}) {
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>
}
function Friend() {
  return <span className="rv-friend" aria-hidden="true"><i/></span>
}
function Status({row}) {
  return <span className={'rv-badge '+row.state}>{labels[row.state]}</span>
}
function waitTime(row,now) {
  if (!row.created || done(row)) return ''
  const min=Math.max(0,Math.floor((now-new Date(row.created).getTime())/60000))
  return min>=1440?Math.floor(min/1440)+' 天':min>=60?Math.floor(min/60)+' 小时':min?min+' 分钟':'刚刚'
}
function QueueCard({row,selected,open,now,disabled}) {
  const wait=waitTime(row,now)
  const action=!row.demo ? row.assigned?'查看审核':'领取审核':undefined
  return <li><button className="rv-row" aria-label={action} aria-description={action?row.id:undefined} aria-current={selected?'true':undefined} disabled={disabled} onClick={open}>
    <span className="rv-line">
      {row.name && <span className={'rv-avatar '+row.photo}>{row.name.slice(-1)}</span>}
      <strong>{row.name || (row.kind==='review'?reviewStatus(row.status)+' · '+source[row.source]:row.item)}</strong>
      <Status row={row}/>
    </span>
    <span className="tw:flex tw:items-center tw:gap-2">
      {row.photo && <img className="rv-thumb" src={photos[row.photo]} alt=""/>}
      <span className="tw:min-w-0">
        {row.item && <b className="tw:block tw:truncate">{row.item}</b>}
        <small>{row.order || row.id}</small>
        {!row.demo && row.kind==='review' && row.order && <small className="tw:block tw:truncate">{row.id}</small>}
        {!row.demo && row.kind==='review' && <small>{reviewStatus(row.status)} · {source[row.source]}</small>}
      </span>
    </span>
    {row.kind==='address' ? <span className="rv-route">{row.from.split(' · ').at(-1)} → {row.to.split(' · ').at(-1)}</span>
      : row.amount && <span className="rv-line"><span className="tw:truncate">{row.reason}</span><b className="rv-money">¥{row.amount}</b></span>}
    {!row.demo && row.rule_tag && !done(row) && <span className="rv-tag">{row.rule_tag}</span>}
    {row.demo && <span className={'rv-tag '+(advice(row).warn?'warn':'')}>{advice(row).tag}</span>}
    <span className="rv-line rv-sub">
      {wait && <><Icon name="clock"/>{wait}</>}
      {action && <span className="rv-link">{action}</span>}
      {row.demo && row.kind==='address' && <span>{row.shipping.split(' · ')[0]}</span>}
    </span>
  </button></li>
}

function Proof({row}) {
  const dialog=useRef()
  return <div className="rv-line">
    <span>用户凭证</span>
    {row.proof ? <>
      <button className="rv-proof" onClick={()=>dialog.current.showModal()}>
        <svg className="rv-paper" viewBox="0 0 40 40" aria-hidden="true">
          <rect x="5" y="3" width="30" height="34" rx="3" fill="white"/>
          <path d="M10 10h19M11 16v14" stroke="#649577" strokeWidth="2"/>
          <path d="M16 17h14m-14 6h11m-11 6h14" stroke="#c7b495" strokeWidth="2"/>
          {[17,23,29].map(y=><circle key={y} cx="11" cy={y} r="2.3" fill="#649577"/>)}
        </svg>物流记录 · 1 张
      </button>
      <dialog ref={dialog} className="rv-dialog" onClick={e=>{if(e.target===dialog.current)dialog.current.close()}}>
        <header className="rv-line"><strong>物流凭证 · 演示样例</strong><button aria-label="关闭凭证" onClick={()=>dialog.current.close()}><Icon name="close"/></button></header>
        <div className="rv-slip"><h3>{row.item}</h3><p>{row.order}</p><hr/><b>{row.shipping}</b><p>包裹已离开分拨中心，暂无新的扫描记录。</p></div>
      </dialog>
    </> : <small>暂未提供</small>}
  </div>
}
function Facts({row,assistance,runAssist,busy,apply}) {
  const c=row.checks
  if (!c) return null
  return <>
    <div className="rv-ai">
      <div className="rv-line"><Friend/><strong>小应核验</strong>{!done(row) && <button disabled={busy || assistance?.loading} onClick={runAssist}>刷新预审</button>}</div>
      <p>{c.decision_message}</p>
      <p>{orderLabels[c.order_status] || c.order_status} · {logisticsLabels[c.logistics_status] || c.logistics_status} · {dateLabel(c.last_event_at)}</p>
      <p>{c.rule}（{c.rule_version}）</p>
      {row.kind==='review' && <p>{c.customer_confirmed?'顾客已确认':'缺少确认依据'}，金额{c.amount_matches?'一致':'待核对'}，规则{c.rule_matches?'一致':'待核对'}</p>}
      {row.tickets?.length>0 && <p>关联工单 {row.tickets.join('、')}</p>}
      {assistance?.loading && <p>小应正在核对…</p>}
      {assistance?.summary && <div><strong>{({mock:'模拟辅助建议',rules:'规则提示'})[assistance.provider] || '小应预审 · 仅供参考'}</strong>
        <p>{assistance.risk}</p><p>{assistance.summary}</p>{assistance.gaps?.map((gap,i)=><p key={i}>{gap}</p>)}
        {assistance.reply && <p>{assistance.reply} {apply && <button onClick={()=>apply(assistance.reply)}>填入回复</button>}</p>}
        {assistance.basis?.quote && assistance.basis.quote!==c.rule && <p>{assistance.basis.rule_version} · {assistance.basis.quote}</p>}</div>}
    </div>
    {row.submissions && <details><summary>提交时的依据与资料版本</summary>
      {row.submissions?.map(s=><div key={s.revision} className="submission-record">
        <b>资料版本 {s.revision} · ¥{Number(s.amount).toFixed(2)}</b>
        <p>{s.reason} {s.notes}</p>
        {snapshotRows(s.confirmation_snapshot).map(([key,value])=><div className="rv-line" key={key}>{key}<span>{value}</span></div>)}
      </div>)}
    </details>}
  </>
}
function ReviewDetail({row,act,busy,back,refresh,assistance,runAssist}) {
  const [note,setNote]=useState('')
  const [rejecting,setRejecting]=useState(false)
  const refund=row.kind==='review'
  const realRefund=refund && !row.demo
  const needsClaim=row.demo ? row.state==='waiting':refund && !row.assigned
  const tip=row.demo && advice(row)
  const send=action=>act(action,note.trim())
  const needsNote=realRefund && !note.trim()
  return <article className={'rv-detail '+(realRefund?'refund-review-detail':'')}>
    <header className="rv-line">
      <button className="rv-back" onClick={back}><Icon name="back"/>队列</button>
      <h3>{realRefund?reviewStatus(row.status):refund?'退款申请详情':'改址申请详情'}</h3>
      <Status row={row}/>
      {!row.demo && row.assigned && <button onClick={refresh} disabled={busy}>刷新核验</button>}
    </header>
    <div className="rv-body">
      <div className="rv-item rv-line">
        {row.photo && <img src={photos[row.photo]} alt={row.item}/>}
        <div><strong>{row.item || row.order || '退款申请'}</strong>
          {row.variant && <small>{row.variant}{row.demo && ' × 1'}</small>}<small>{row.name && row.name+' · '}{row.item?'订单 '+row.order:row.id}</small>
        </div>
        {row.amount!=null && <div className="rv-price"><small>退款金额</small><b>¥{Number(row.amount).toFixed(2)}</b></div>}
      </div>
      {refund ? <>
        {row.reason && <div><b>退款原因</b>　{row.reason}{row.notes && <p>{row.notes}</p>}</div>}
        {realRefund && row.assigned && <Evidence staff id={row.id} version={row.version} kind="refund"/>}
        {row.demo && <Proof row={row}/>}
      </> : <>
        <div className="rv-compare">
          <div><small>原收货点</small><strong>{row.from}</strong></div><Icon name="arrow"/>
          <div><small>新收货点</small><strong>{row.to}</strong></div>
        </div>
        {!row.demo && <div className="rv-ai"><b>改址核对</b><p>请先核对收货点。提交时系统将复核配送进度，费用信息请向承运方确认。</p></div>}
      </>}
      {tip && <div className="rv-ai">
        <div className="rv-line"><Friend/><strong>小应预审</strong><b className={'rv-tag '+(tip.warn?'warn':'')}>{tip.tag}</b></div>
        <p>{tip.text}</p>
        <div className="rv-checks"><Icon name="check"/>订单核对 <Icon name="check"/>{row.shipping}<Icon name="check"/>模拟知识库</div>
      </div>}
      {!row.demo && <Facts {...{row,assistance,runAssist,busy}} apply={!note && !done(row)?setNote:null}/>}
      {needsClaim && <button className="rv-primary" disabled={busy} onClick={()=>send('claim')}>领取审核</button>}
      {!needsClaim && !done(row) && <>
        <label className="rv-notes">{!row.demo?'顾客可见的审核意见':'处理备注'}
          <textarea disabled={busy} value={note} maxLength={refund?500:300} rows="2" onChange={e=>setNote(e.target.value)}
            placeholder={realRefund?'请填写审核依据，顾客可见':'驳回或要求补证时，请说明原因'}/>
        </label>
        <div className="rv-actions">
          {row.state==='info' ? row.demo && <button className="rv-primary" disabled={busy} onClick={()=>send('supplement')}>模拟顾客补证</button> :
            <>
              <button className="rv-primary" disabled={busy || needsNote || (!row.demo && !row.checks?.eligible)} onClick={()=>send('approve')}>
                <Icon name="check"/>{refund?realRefund?'通过模拟申请':'同意退款':'同意改址'}</button>
              {refund && <button disabled={busy || !note.trim()} onClick={()=>send('request_info')}>{row.demo?'要求补证':'退回补充'}</button>}
            </>}
          {!row.demo && <button disabled={busy} onClick={()=>send('release')}>释放领取</button>}
          {rejecting && <button onClick={()=>setRejecting(false)}>取消</button>}
          <button className="rv-danger" disabled={busy || !note.trim()} onClick={()=>!refund && !row.demo && !rejecting?setRejecting(true):send('reject')}>{rejecting?'确认驳回':realRefund?'驳回申请':'驳回'}</button>
        </div>
      </>}
      {row.history?.length>0 && <section className="rv-history"><h4>处理时间线</h4>
        {[...row.history].reverse().map((event,i)=><div key={i}>
          <span>{event.text}</span><small>{typeof event.at==='number'?new Date(event.at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'}):dateLabel(event.at)}</small>
          {event.note && <p>{event.note}</p>}
        </div>)}
      </section>}
    </div>
  </article>
}

function Desk({kind,store,preview}) {
  const refund=kind==='review'
  const title=refund?'退款':'改址'
  const [demo,setDemo]=useState(preview)
  const [rows,setRows]=useState(preview?store.samples:[])
  const [filter,setFilter]=useState('open')
  const [id,select]=useState(null)
  const [mobile,showDetail]=useState(false)
  const [busy,setBusy]=useState(!preview)
  const [error,setError]=useState('')
  const [toast,setToast]=useState('')
  const [empty,setEmpty]=useState(false)
  const [more,setMore]=useState(false)
  const [cursor,setCursor]=useState(null)
  const [counts,setCounts]=useState({})
  const [refreshKey,retryAssist]=useState(0)
  const forceAssist=useRef(false)
  const [assistance,setAssistance]=useState(null)
  const [now,setNow]=useState(Date.now)
  const timer=useRef()
  const locked=useRef(false)
  const notify=text=>{
    setToast(text)
    clearTimeout(timer.current)
    timer.current=setTimeout(()=>setToast(''),2300)
  }
  async function run(task) {
    if (locked.current) return
    locked.current=true
    setBusy(true)
    setError('')
    try {await task()} catch(e) {
      setError(e.status===409?'物流或审核状态已变化，请刷新队列。':e.message)
    } finally {setBusy(false);locked.current=false}
  }
  function changeFilter(value) {
    if (!demo) return run(()=>load(value))
    reset(value)
  }
  function reset(value) {
    setFilter(value)
    select(null)
    showDetail(false)
    setAssistance(null)
  }
  function showSamples() {
    setDemo(true)
    setRows(store.samples)
    setEmpty(false)
    setMore(false)
    setError('')
    reset('open')
  }
  async function load(value=filter,before=null,selected=null) {
    const [list,stats]=await Promise.all([shopQueue(kind,before,value),summary(kind)])
    setCounts(stats)
    window.dispatchEvent(new CustomEvent('review-summary',{detail:{kind,stats}}))
    setMore(list.length===50)
    setCursor(list.at(-1)?.id)
    setDemo(false)
    setEmpty(false)
    const merged=before?[...rows,...list.filter(item=>!rows.some(row=>row.id===item.id))]:list
    if(selected && !merged.some(row=>row.id===selected.id)) merged.unshift(selected)
    setRows(merged.map(row=>row.id===selected?.id?{...row,...selected}:row))
    if (!before) {
      reset(value)
      if(selected) {select(selected.id);showDetail(true)}
    }
  }
  useEffect(()=>{
    if (!preview) run(()=>load())
    const tick=setInterval(()=>setNow(Date.now()),30000)
    return ()=>{clearInterval(timer.current);clearInterval(tick)}
  },[])
  function refresh() {
    run(async()=>{
      if (demo) {
        setRows(store.samples)
        setNow(Date.now())
      } else await load()
      notify('队列已刷新')
    })
  }
  const list=empty?[]:rows
  const groups={
    open:list.filter(r=>!done(r)),waiting:list.filter(r=>r.state==='waiting'),
    active:list.filter(r=>r.state==='active'),info:list.filter(r=>r.state==='info'),
    history:list.filter(done),approved:list.filter(r=>r.state==='approved'),rejected:list.filter(r=>r.state==='rejected'),
  }
  const visible=groups[filter]
  const current=visible.find(r=>r.id===id) || visible[0]
  const ready=current && (demo || current.checks)
  async function inspect(key) {
    const updated=await detail(kind,key)
    setRows(old=>old.map(r=>r.id===key?{...r,...updated}:r))
    setAssistance(null)
    return updated
  }
  function open(row) {
    run(async()=>{
      if (!demo) {
        if (!row.assigned) {
          await writeShop(row,'claim','',store.retry)
          notify('已领取审核')
        }
        const updated=await inspect(row.id)
        if(!row.assigned) await load('open',null,updated)
      }
      select(row.id)
      showDetail(true)
    })
  }
  function act(action,note) {
    run(async()=>{
      let next
      if (demo) {
        next=transition(current,action,note)
        store.samples=store.samples.map(r=>r.id===next.id?next:r)
        setRows(store.samples)
      } else {
        await writeShop(current,action,note,store.retry)
        if(action==='release') {
          await load('open')
          notify('已释放领取')
          return
        }
        next=await detail(kind,current.id)
        await load(done(next)?'history':'open',null,next)
      }
      select(next.id)
      setFilter(done(next)?'history':'open')
      notify(actions[action]+(demo?' · 演示':''))
    })
  }
  function addSample() {
    const next=sample(kind,store.serial++)
    store.samples=[next,...store.samples]
    showSamples()
    notify('已新增模拟申请')
  }
  useEffect(()=>{
    let cancelled=false
    if(!demo && current?.checks && !done(current)) {
      setAssistance({loading:true})
      const force=forceAssist.current
      forceAssist.current=false
      suggest(current,force).then(result=>{
        if(!cancelled && result.fingerprint===current.checks.fingerprint && result.version===current.version)
          setAssistance(result)
        else if(!cancelled) setAssistance({provider:'rules',summary:'依据已变化，请刷新核验。'})
      }).catch(()=>{if(!cancelled)setAssistance({provider:'rules',summary:'预审暂不可用，请按上方核验结果人工处理。'})})
    } else setAssistance(null)
    return ()=>{cancelled=true}
  },[demo,current?.id,current?.checks,refreshKey])
  const total=key=>demo?groups[key].length:counts[key==='open'?'open_count':key]??groups[key].length
  const metrics=['waiting','active','history']
  const tabs=[['open','待办'],...(refund?[['info','待补证']]:[]),['history','历史']]
  const name=key=>key==='history'?'已处理':labels[key]
  return <section className="rv" aria-label={title+'审核'} aria-busy={busy}>
    <header className="rv-top">
      <div><h1>{title}审核{demo && <small>独立演示</small>}</h1>
        <p>{refund?'核对退款依据与顾客凭证，记录处理意见。':'对比收货点与配送进度，确认能否改址。'}</p>
      </div>
      <div className="rv-tools">
        {!preview && <button disabled={busy} onClick={()=>{demo?run(()=>load('open')):showSamples()}}>{demo?'本店队列':'演示样例'}</button>}
        {demo && <button onClick={()=>{setEmpty(!empty);changeFilter('open')}}>{empty?'恢复队列':'预览空态'}</button>}
        <button onClick={refresh} disabled={busy}><Icon name="refresh"/>刷新队列</button>
      </div>
    </header>
    <div className="rv-metrics">
      {metrics.map((key,i)=><button key={key} disabled={busy} aria-pressed={filter===key} onClick={()=>changeFilter(filter===key?'open':key)}>
        <Icon name={['inbox','clock','check'][i]}/>{name(key)} <b>{total(key)}</b>
      </button>)}
      <small>{demo?'演示操作不会影响店铺订单':'本店审核队列'}</small>
    </div>
    {error && <p role="alert">{error}</p>}
    {toast && <div role="status" className="rv-toast"><Icon name="check"/>{toast}</div>}
    {busy && !rows.length?<div className="rv-empty"><Friend/>正在读取队列…</div>:
    !visible.length && filter==='open' && !more?
      <div className="rv-empty">
        <Friend/><h2>当前没有待审核的{title}申请</h2>
        <p>{demo?'申请进入队列后，小应会自动预审并提示核对重点。':'有新申请时，刷新队列即可查看。'}</p>
        <div className="rv-tools">
          <button onClick={refresh} disabled={busy}><Icon name="refresh"/>刷新队列</button>
          <button disabled={busy} onClick={()=>{setEmpty(false);changeFilter('history');if(!total('history'))notify('暂无历史记录')}}>查看历史记录</button>
          <button className="rv-primary" onClick={addSample} disabled={busy}>模拟一条申请</button>
        </div>
      </div>:
      <div className={'rv-grid '+(mobile?'rv-mobile-detail':'')}>
        <aside>
          <div className="rv-line"><h2>申请队列</h2>{demo && <button onClick={addSample}>＋ 模拟申请</button>}</div>
          <div className="rv-tabs">{tabs.map(([key,label])=><button key={key} disabled={busy} aria-pressed={filter===key} onClick={()=>changeFilter(key)}>{label} {total(key)}</button>)}</div>
          <ul className="rv-list">
            {visible.map(row=><QueueCard key={row.id} row={row} selected={current===row} open={()=>open(row)} now={now} disabled={busy}/>)}
          </ul>
          {!visible.length && <p>暂无{filter==='history'?'历史记录':'匹配的申请'}</p>}
          {more && <button disabled={busy} onClick={()=>run(()=>load(filter,cursor))}>加载更多申请</button>}
        </aside>
        {ready?<ReviewDetail key={[demo,current.id,current.version,current.state].join(':')} row={current} act={act} busy={busy} back={()=>showDetail(false)}
          assistance={assistance?.fingerprint && assistance.fingerprint!==current.checks?.fingerprint?null:assistance} runAssist={()=>{forceAssist.current=true;retryAssist(n=>n+1)}}
          refresh={()=>run(async()=>{
            const updated=await inspect(current.id)
            if(done(updated)) setFilter('history')
            select(updated.id)
            notify('核验已更新')
          })}/>:
          <div className="rv-empty"><Friend/><h2>{current?'请选择申请查看详情':'暂无申请'}</h2>
            <p>{current?'领取后可查看订单核验、提交资料与审核记录。':'可以切换筛选条件，或返回待办队列。'}</p>
            {!current && <button onClick={()=>changeFilter('open')}>返回待办</button>}
          </div>}
      </div>}
  </section>
}

export function mount(host,kind,session,preview) {
  if(!session.has(kind)) session.set(kind,{samples:[sample(kind,0),sample(kind,1)],serial:2,retry:new Map()})
  const root=createRoot(host)
  root.render(<Desk kind={kind} store={session.get(kind)} preview={preview}/>)
  return root
}
