import {CaseForm,Evidence} from './CaseActions.jsx'
import '../../caseEvidence.css'
import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {active,short,date,coverage,groupProducts,couponState} from './ledger.js'
import './services.css'

const labels={PENDING:'待处理',PROCESSING:'处理中',APPROVED:'已通过',REJECTED:'已驳回',RESOLVED:'已解决',CANCELLED:'已撤销'}
function Filter({name,options,current,set}) {
  return <div className="sl-filter tw:flex tw:items-center" role="group" aria-label={name}>
    {options.map(([value,count])=><button key={value} aria-pressed={value===current} onClick={()=>set(value)}>{value}{count!=null && <span>{count}</span>}</button>)}
  </div>
}
function Reference({name,id}) {
  const [state,set]=useState('')
  if (!id) return null
  return <details className="sl-reference">
    <summary>{name} {short(id)}</summary>
    <div><code>{id}</code><button onClick={async()=>{
      try { await navigator.clipboard.writeText(id);set('已复制') }
      catch {set('请长按复制')}
    }}>{state||'复制'}</button></div>
  </details>
}
function Product({row,badge,tone}) {
  const p=row.product
  const [broken,set]=useState([])
  const src=[p.photo,p.photoFallback].find(url=>url && !broken.includes(url))
  return <>
    <div className="sl-product tw:grid tw:items-center">
      {src?<img src={src} alt="" onError={()=>set([...broken,src])}/>:<span className="sl-empty-photo">{p.name?.[0]||'应'}</span>}
      <div><h3>{p.name}</h3><small>{p.variant} {p.quantity?'× '+p.quantity:''}</small></div>
      <b className={'sl-status '+tone}>{badge}</b>
    </div>
    <div className="sl-meta"><Reference name="订单" id={row.order_id}/><span>{row.updated?date(row.updated,true):row.paid?date(row.paid):p.date}</span></div>
  </>
}
function Groups({items,children}) {
  return groupProducts(items).map(group=>{
    const [first,...others]=group
    return <div className="sl-group" key={first.order_id}>
      {children(first)}
      {others.length>0 && <details className="sl-more"><summary>同款共 {group.length} 笔 · 另 {others.length} 笔</summary>
        {others.map(children)}</details>}
    </div>
  })
}
function Coupon({row:o,ctx}) {
  const status=couponState(o)
  const available=status==='可使用'
  const [use,setUse]=useState(false)
  return <article>
    <Product row={o} badge={status} tone={available?'green':'gold'}/>
    <div className="sl-voucher tw:flex tw:items-center">
      <strong><sup>¥</sup>10</strong>
      <div>满 ¥100 可用<small>{o.coupon?date(o.coupon_end)+' 到期':'领取后 30 天有效'}</small></div>
      {!o.coupon && status==='待领取' && <button className="cta" disabled={ctx.busy} onClick={()=>ctx.issue(o,'coupon')}>立即领取</button>}
      {available && <button className="cta" onClick={()=>ctx.demo?setUse(true):ctx.use(o)}>去使用</button>}
    </div>
    {o.coupon && <Reference name="券号" id={o.coupon}/>}
    {use && <div className="sl-detail">试算 · ¥{o.amount} − ¥10.00 = ¥{(Number(o.amount)-10).toFixed(2)}<small>演示试算不会核销优惠券。</small><button onClick={()=>setUse(false)}>收起</button></div>}
    {!available && status!=='待领取' && <Ask ctx={ctx} row={o}/>}
  </article>
}
function Ask({ctx,row,text='问问小应',prompt}) {
  return row.product.id?<button onClick={()=>ctx.ask(row,prompt)}>{text}</button>:null
}
function Invoice({row:o,ctx}) {
  const [mode,set]=useState('')
  const issued=!!o.invoice
  const can=o.state==='ready'
  function download(){
    const text=['有应 · 模拟电子发票','仅供演示，不可报销','个人',o.product.name,o.product.variant,
      '订单 '+o.order_id,'票号 '+o.invoice,'开具日期 '+date(o.invoice_date),'合计 ¥'+o.amount].join('\n')
    const url=URL.createObjectURL(new Blob(['\ufeff',text],{type:'text/plain;charset=utf-8'}))
    const a=document.createElement('a')
    a.href=url
    a.download='有应-模拟发票-'+o.invoice.slice(-6)+'.txt'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <article>
    <Product row={o} badge={issued?'已开具':can?'可开票':o.state==='review'?'退款审核中':'已退款'} tone={can?'green':''}/>
    <div className="sl-amount"><div><small>实付金额</small><strong>¥{o.amount}</strong></div>
      {issued?<button onClick={()=>set(mode==='view'?'':'view')}>{mode==='view'?'收起':'查看发票'}</button>:
        can?<button className="cta" disabled={ctx.busy} aria-label={'开具模拟发票 ¥'+o.amount} onClick={()=>ctx.issue(o,'invoice')}>开具模拟发票</button>:<Ask ctx={ctx} row={o}/>}
    </div>
    {issued && <>
      <Reference name="模拟票号" id={o.invoice}/>
      {mode==='view' && <div className="sl-detail"><b>有应 · 个人电子发票</b><p>{date(o.invoice_date)} 开具</p><p>{o.product.name} × {o.product.quantity}　¥{o.amount}</p><code>{o.invoice}</code><small>模拟凭证，仅供演示。</small></div>}
      <div className="sl-actions"><button onClick={download}>下载发票</button><button onClick={()=>set(mode==='mail'?'':'mail')}>重发邮箱</button><Ask ctx={ctx} row={o}/></div>
      {mode==='mail' && <form className="sl-mail" onSubmit={e=>{e.preventDefault();set('sent')}}>
        <input type="email" required aria-label="邮箱地址" placeholder="邮箱地址" autoComplete="off"/><button className="cta">模拟重发</button>
        <small>仅演示流程，不保存邮箱或发送邮件。</small>
      </form>}
      {mode==='sent' && <p role="status">模拟重发完成，未发送实际邮件。</p>}
    </>}
  </article>
}
function Warranty({row:o,ctx}) {
  const [action,choose]=useState('')
  const {days,end,percent}=coverage(o)
  const covered=!!o.covered && o.state!=='refunded' && days!==0
  return <article className="sl-warranty">
    <Product row={o} badge={o.state==='refunded'?'已退款':covered?'保修中':'已到期'} tone={covered?'green':''}/>
    <div className="sl-policy">
      <div className="tw:flex tw:items-center tw:justify-between"><b>电子保修卡</b>{covered && days!==null && <span>剩余 <strong>{days}</strong> 天</span>}</div>
      <div className="sl-bar" role="meter" aria-label="剩余保修比例" aria-valuenow={covered?Math.round(percent):0} aria-valuemin="0" aria-valuemax="100"><i style={{width:(covered?percent:0)+'%'}}/></div>
      <div className="sl-dates"><span>签收日 {date(o.signed)}</span><span>到期日 {date(end)}</span></div>
    </div>
    <details className="sl-terms"><summary>一年保修 · 换货与维修　查看条款</summary><p>演示保修期自签收起一年，已退款商品不享受保障。维修范围与换货资格由店铺核实。</p></details>
    <div className="sl-actions"><Ask ctx={ctx} row={o}/>{ctx.demo && covered && <Ask ctx={ctx} row={o} text="申请换货 / 维修" prompt={'我想申请这件'+o.product.name+'的换货或维修，请帮我核实条件和所需凭证。'}/>}
      {!ctx.demo && covered && o.state==='ready' && ['exchange','repair'].map(key=>{
        const live=ctx.cases.some(c=>active(c)&&c.service_kind===key&&c.order_id===o.order_id)
        return <button key={key} disabled={ctx.busy||live} onClick={()=>choose(key)}>{live?'':'申请'}{key==='repair'?'维修':'换货'}{live?'处理中':''}</button>
      })}
    </div>
    {covered && o.state==='review' && <small>退款审核结束后可重新核对保修资格。</small>}
    {action && <CaseForm key={action} row={o} ctx={ctx} action={action} close={()=>choose('')}/>}
  </article>
}
function Case({row:o,ctx}) {
  const [mode,set]=useState('')
  const refund=o.kind==='退款',live=active(o),pending=o.status==='PENDING'
  const service=o.service_kind==='repair'?'维修工单':o.service_kind==='exchange'?'换货工单':o.kind
  const status=o.review==='NEEDS_INFO'?'待补充':pending&&refund?'待审核':labels[o.status]||'待核对'
  const steps=['已提交',ctx.demo?'小应核验':'已受理',refund&&live?status:refund?'待审核':'处理中',live?'完成':status]
  const current=!live?3:!refund&&pending?1:2
  return <article>
    <Product row={o} badge={service+' · '+status} tone={live?'gold':'green'}/>
    <ol className="sl-steps" aria-label="处理进度">{steps.map((s,i)=><li key={i} className={i<=current?'reached':''} aria-current={i===current?'step':undefined}>{s}</li>)}</ol>
    <div className="sl-follow">{o.review==='NEEDS_INFO'?'请核对店铺的补充要求。':live?(refund?'退款申请已提交，等待店铺核对。':pending?'工单已登记，等待坐席接手。':'坐席正在处理，可补充问题说明。'):'本次'+o.kind+status+'。'}
      {live && <small>{ctx.demo?'预计 1 个工作日内更新（演示）':'更新时间以店铺回复为准'}</small>}</div>
    <div className="sl-actions"><button onClick={()=>set(mode==='detail'?'':'detail')}>{mode==='detail'?'收起详情':'查看详情'}</button>
      {live && !ctx.demo && <button onClick={()=>set('proof')}>补充凭证</button>}
      {live && ctx.demo && <Ask ctx={ctx} row={o} text="补充凭证"  prompt={'我想为'+o.kind+' '+o.id+' 补充凭证，请帮我核对。'}/>}
      <Ask ctx={ctx} row={o} text="联系小应"/></div>
    {mode==='detail' && <div className="sl-detail">
      <Reference name={o.kind+'号'} id={o.id}/><p>最近更新　{date(o.updated,true)}</p>
      {o.description && <p>{o.description}</p>}
      {o.conclusion && <p><strong>{refund?'审核说明':'处理结论'}</strong>　<span>{o.conclusion}</span></p>}
      {!ctx.demo && <Evidence kind={refund?'refund':'ticket'} id={o.id} version={o.version}/>}
      {pending && refund && <button className="danger" onClick={()=>set('confirm')}>撤销退款</button>}
    </div>}
    {live && !ctx.demo && (mode==='confirm'||mode==='proof') && <CaseForm row={o} ctx={ctx} action={mode==='confirm'?'withdraw':refund?'refund':'ticket'} close={()=>set('')}/>}
    {ctx.demo && mode==='confirm' && <div className="sl-detail">确认撤销这笔演示退款？<div className="sl-actions"><button onClick={()=>set('detail')}>保留申请</button><button className="cta" onClick={()=>{ctx.cancel(o);set('')}}>确认撤销</button></div></div>}
  </article>
}
function Ledger(ctx) {
  const {rows,cases,panel}=ctx
  const progress=panel==='售后进度与工单',coupon=panel==='优惠券'
  const [tab,setTab]=useState(panel==='发票与保修卡'?'电子发票':'保修卡')
  const [kind,setKind]=useState('全部'),[phase,setPhase]=useState('全部状态')
  const [couponTab,setCoupon]=useState(null)
  const [feedback,notify]=useState('')
  const [issuing,track]=useState(null)
  const [recent,setRecent]=useState(null)
  const invoice=!coupon&&!progress&&tab==='电子发票'
  const live=cases.filter(active).length
  const buckets={'待领取':rows.filter(o=>!o.coupon&&o.state==='ready'),'已领取':rows.filter(o=>o.coupon),'待签收':rows.filter(o=>o.state==='waiting'&&!o.coupon)}
  const current=couponTab||Object.keys(buckets).find(key=>buckets[key].length)||'待领取'
  useEffect(()=>{
    if (!issuing) return
    const [id,action]=issuing
    if (ctx.error) {track(null);return}
    if (!rows.some(o=>o.order_id===id && o[action])) return
    setRecent(id)
    if (action==='coupon') setCoupon('已领取')
    notify(action==='coupon'?'领取成功，结算时可抵扣 ¥10。':'模拟发票已开具，可查看或下载。')
    track(null)
  },[rows,issuing,ctx.error])
  const actions={...ctx,cases,completed:msg=>{notify(msg);ctx.issue()},issue:(o,action)=>{track([o.order_id,action]);ctx.issue(o,action)}}
  if (ctx.error) return <p role="alert">{ctx.error}<button onClick={()=>ctx.issue()}>重新查询</button></p>
  if (ctx.loading) return <p role="status">正在整理服务记录…</p>
  const waiting=rows.filter(o=>o.state==='waiting')
  const list=progress?cases.filter(o=>(kind==='全部'||o.kind===kind)&&(phase==='全部状态'||(phase==='进行中')===active(o)))
    .sort((a,b)=>Number(active(b))-Number(active(a))):
    coupon?[...buckets[current]].sort((a,b)=>Number(couponState(b)==='可使用')-Number(couponState(a)==='可使用')):
    rows.filter(o=>o.state!=='waiting').sort((a,b)=>invoice?Number(b.state==='ready'&&!b.invoice)-Number(a.state==='ready'&&!a.invoice):Number(b.covered)-Number(a.covered))
  // 刚领取或开具的记录优先展示，避免被同款折叠。
  if (recent && !progress && (invoice || coupon)) {
    const index=list.findIndex(o=>o.order_id===recent)
    if (index>0) list.unshift(...list.splice(index,1))
  }
  const Card=progress?Case:coupon?Coupon:invoice?Invoice:Warranty
  const render=o=><Card key={o.id||o.order_id} row={o} ctx={actions}/>
  const collapsed=coupon?buckets['待签收']:waiting
  const intro=progress?(live?'小应正在跟进 '+live+' 项售后事务，进展会在这里更新。':'目前没有进行中的售后，可以回顾处理记录。'):
    coupon?'签收后可领券，每次结算限用一张。':invoice?'按实付金额开票，模拟发票仅供演示。':'签收后自动生效，小应帮你记住保修期限。'
  return <div className="sl" aria-busy={ctx.busy}>
    <div className="sl-summary"><span aria-hidden="true" className="sl-face"><i/></span>{intro}</div>
    {progress?<div className="sl-casefilters">
      <Filter name="售后类型" current={kind} set={setKind} options={[['全部',cases.length],['退款'],['工单']]}/>
      <Filter name="处理状态" current={phase} set={setPhase} options={[['全部状态'],['进行中'],['已结束']]}/>
    </div>:coupon?<Filter name="优惠券状态" current={current} set={value=>{setCoupon(value);notify('')}} options={Object.entries(buckets).map(([name,items])=>[name,items.length])}/>:
      <Filter name="服务类型" current={tab} set={value=>{setTab(value);notify('')}} options={[[ '电子发票' ],['保修卡']]}/>}
    {feedback && <div role="status" className="sl-notice">{feedback}</div>}
    <div key={progress?kind+phase:coupon?current:tab} className="sl-list">
      {!list.length && <p className="sl-blank">{progress?'暂无符合条件的售后记录':coupon?'暂无'+current+'的优惠券':invoice?'暂无可查看的发票':'暂无已生效的保修卡'}</p>}
      {progress?list.map(render):(!coupon||current!=='待签收') && <Groups items={list}>{render}</Groups>}
      {!progress && (!coupon||current==='待签收') && collapsed.length>0 &&
        <details className="sl-fold"><summary>{coupon?'签收后自动解锁 '+collapsed.length+' 张':invoice?'待签收 · 暂不可开票 '+collapsed.length+' 笔':'待生效保障 '+collapsed.length+' 笔 · 签收后自动生效'}</summary>
          <Groups items={collapsed}>{o=><article key={o.order_id}><Product row={o} badge="待签收" tone="gold"/>
            <div className="sl-actions"><small>{coupon?'签收后自动解锁':invoice?'签收后可开票':'签收后自动生效'}</small><Ask ctx={ctx} row={o}/></div></article>}</Groups>
        </details>}
      {coupon && current==='待领取' && rows.some(o=>!o.coupon&&['review','refunded'].includes(o.state)) && <small>退款审核中或已退款的订单暂不可领券。</small>}
    </div>
  </div>
}
export function mount(host) {
  const root=createRoot(host)
  return {render:props=>root.render(<Ledger {...props}/>),unmount:()=>root.unmount()}
}
