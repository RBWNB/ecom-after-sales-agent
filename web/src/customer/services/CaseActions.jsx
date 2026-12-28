import React,{useEffect,useRef,useState} from 'react'
import {portalFetch,portalRequest} from '../../portalTransport.js'
import {date} from './ledger.js'

const base='/api/customer/assets'
const paths=(kind,id,staff)=> (staff?'/api/tickets':base)+'/evidence/'+kind+'/'+encodeURIComponent(id)
const names={repair:'维修',exchange:'换货',ticket:'补充凭证',refund:'补充凭证',withdraw:'撤销退款'}

export function Evidence({kind,id,staff=false,version}) {
  const [rows,setRows]=useState([])
  const path=paths(kind,id,staff)
  useEffect(()=>{
    const controller=new AbortController()
    setRows([])
    portalRequest(path,{signal:controller.signal}).then(data=>{
      if(!controller.signal.aborted) setRows(data)
    }).catch(()=>{if(!controller.signal.aborted) setRows(null)})
    return ()=>controller.abort()
  },[path,version])
  if(!rows) return <small role="alert">凭证读取失败，请刷新后重试。</small>
  if(!rows.length) return null
  return <section className="case-proof"><strong>补充凭证 · {rows.length}</strong>
    {rows.map((row,i)=><div key={i}><small>{date(row.created,true)}</small><p>{row.note}</p>
      {row.photo && <a href={path+'/'+row.photo} target="_blank" rel="noreferrer"><img src={path+'/'+row.photo} alt="查看凭证原图"/></a>}
    </div>)}
  </section>
}

export function CaseForm({action,row,ctx,close}) {
  const [note,setNote]=useState(''),[file,setFile]=useState(null)
  const [error,fail]=useState(''),[busy,setBusy]=useState(false)
  const form=useRef(null)
  useEffect(()=>{form.current?.scrollIntoView({block:'nearest'})},[])
  // 顾客确认时沿用打开表单时的审核版本。
  const version=useRef(row.version).current
  const attempt=useRef(null)
  const proof=['ticket','refund'].includes(action),withdraw=action==='withdraw'
  const id=proof||withdraw?row.id:row.order_id
  const title=names[action]
  const fileInput=useRef(null)
  const message=withdraw?'退款申请已撤销。':proof?'凭证已提交，可在详情中查看。':title+'工单已提交，请在「售后进度与工单」查看。'
  function edit(){attempt.current=null;fail('')}
  async function submit(e){
    e.preventDefault()
    if(busy||(!withdraw&&!note.trim())) return
    setBusy(true);fail('')
    try{
      const request=attempt.current ||= crypto.randomUUID()
      let photo
      if(file){
        const res=await portalFetch(paths(action,id,false)+'?request_id='+request,{
          method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file})
        if(!res.ok) throw Object.assign(new Error(),{status:res.status,upload:true})
        photo=(await res.json()).attachment_id
      }
      await portalRequest(base+'/cases/'+encodeURIComponent(id),{method:'POST',
        body:{request,action,note:note.trim(),version,photo}})
      close()
      ctx.completed(message)
    }catch(err){
      fail(err.status===409?'状态已变化或已有同类工单，请刷新核对。':
        err.upload?'照片上传未完成，请核对格式或移除照片。':
        err.status===400?'请核对填写内容。':'提交结果暂未确认，请先刷新核对。')
    }finally{setBusy(false)}
  }
  return <form ref={form} className="sl-detail case-form" onSubmit={submit}>
    <strong>{withdraw?'确认撤销退款申请？':proof?title:'申请'+title}</strong>
    <small>{withdraw?'撤销后本次审核结束，不会退回款项。再次申请需重新预检并确认。':proof?
      '材料会交给店铺核对，请遮挡照片中的个人信息。':'提交将创建售后工单，具体方案由店铺核实。'}</small>
    {!withdraw && <textarea disabled={busy} required maxLength={400} value={note} aria-label={proof?'凭证说明':'问题描述'}
      placeholder={proof?'请说明新增的情况或凭证内容':'请描述商品问题和你的需求'} onChange={e=>{edit();setNote(e.target.value)}}/>}
    {proof && <>
      <input ref={fileInput} hidden type="file" accept="image/jpeg,image/png" onChange={e=>{
        edit()
        const image=e.target.files[0]
        e.target.value=''
        if(!image)return
        if(image.size>5*1024*1024||!['image/jpeg','image/png'].includes(image.type))return fail('请选择 5 MB 以内的 JPG 或 PNG 照片。')
        setFile(image)
      }}/>
      <button type="button" disabled={busy} onClick={()=>file?(edit(),setFile(null)):fileInput.current.click()}>
        {file?file.name+' · 移除':'+ 添加照片（可选）'}</button>
      {row.review==='NEEDS_INFO' && <small>本次只追加凭证，请在原退款表单中另行确认要求补充的资料。</small>}
    </>}
    {error && <p role="alert">{error} <button type="button" onClick={()=>{close();ctx.issue()}}>刷新</button></p>}
    <div className="sl-actions"><button type="button" disabled={busy} onClick={close}>{withdraw?'保留申请':'取消'}</button>
      <button className="cta" disabled={busy||(!withdraw&&!note.trim())}>{busy?'正在提交…':withdraw?'确认撤销':proof?'提交凭证':'提交'+title+'工单'}</button></div>
  </form>
}
