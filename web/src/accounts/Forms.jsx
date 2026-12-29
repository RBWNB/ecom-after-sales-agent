import React, {useState} from 'react'
import {Icon,Person,Select,Tabs} from './Shared.jsx'

function generate() {
  const alphabet='ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%*-'
  return Array.from(crypto.getRandomValues(new Uint8Array(20)),x=>alphabet[x%alphabet.length]).join('')
}
export function Create({shopMode,shops,profiles,rows,busy}) {
  const [role,setRole]=useState('CUSTOMER')
  const [owner,setOwner]=useState('')
  const [account,setAccount]=useState('')
  const [pass,setPass]=useState('')
  const [visible,reveal]=useState(false)
  const customer=role==='CUSTOMER'
  const duplicate=rows.some(r=>r.username===account.trim().toLowerCase())
  const valid=/^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/.test(account)
  const strength=pass.trim().length<12?1:pass.length>=16 && /[a-z]/i.test(pass) && /[^a-z]/i.test(pass)?3:2
  return <fieldset disabled={busy} className="tw:grid tw:gap-4">
    <div><h3>基本信息</h3>
      <Tabs label="角色" items={[['CUSTOMER','客户'],['AGENT','坐席']]} value={role}
        change={r=>{if(role!==r){setRole(r);setOwner(r==='CUSTOMER'?'':null)}}}/>
      <input type="hidden" name="role" value={role}/>
      <div className="ac-pair">
        <label>账号<input aria-label="账号" name="username" required autoComplete="off" placeholder="如 lin-01" maxLength={64}
          pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{2,63}" value={account} onChange={e=>{setAccount(e.target.value);e.target.setCustomValidity('')}}
          ref={node=>{node?.setCustomValidity(duplicate?'账号已存在':'')}}/></label>
        <label>显示名称<input name="display_name" required maxLength={120} pattern=".*\S.*" placeholder="输入姓名或昵称"/></label>
      </div>
      <small className={duplicate || account && !valid?'invalid':''}>{duplicate?'该账号已存在，请换一个账号':'3–64 位，以字母或数字开头，可包含点、短横线和下划线。'}</small>
    </div>
    {(customer || shopMode) && <div><h3>角色归属</h3>{customer?'客户业务档案':'负责店铺'}
      <Select key={role} label={customer?'客户业务档案':'负责店铺'} value={owner} change={setOwner} disabled={busy}
        placeholder="选择店铺" options={customer?[{value:'',label:'建立新档案'},...profiles.map(p=>({value:p.customer_id,label:p.display_name+' · '+p.customer_id}))]:shops}/>
      <input type="hidden" name={customer?'customer_id':'shop_id'} value={owner||''}/>
    </div>}
    <div><h3>安全设置</h3><div className="ac-pass-head"><label htmlFor="ac-pass">初始口令</label>
      <button type="button" onClick={()=>{setPass(generate());reveal(true)}}>随机生成</button></div>
      <div className="ac-pass"><input id="ac-pass" type={visible?'text':'password'} autoComplete="new-password" name="password"
        required minLength={12} maxLength={128} pattern=".*\S.*" value={pass} placeholder="至少 12 位" onChange={e=>setPass(e.target.value)}/>
        <button type="button" aria-label={visible?'隐藏口令':'显示口令'} onClick={()=>reveal(!visible)}><Icon name={visible?'hide':'eye'}/></button></div>
      <div className="ac-meter">{[1,2,3].map(i=><i key={i} className={pass && i<=strength?'lit':''}/>)}{pass?['','较弱','一般','较强'][strength]:'口令强度'}</div>
    </div>
  </fieldset>
}

export function Assignment({row,shops,shop,setShop,busy}) {
  return <><div className="ac-profile"><Person row={row}/>
    <p>当前店铺 · {shops.find(s=>s.value===row.shop_id)?.label || '未分配'}　{row.online==null?'在线状态 —':row.online?'在线':'离线'}</p>
    <div className="tw:grid tw:grid-cols-3">{[['接待中',row.serving],['本店待处理工单',row.tickets],['待审退款（含补证）',row.refunds]].map(([name,n])=>
      <div key={name}><strong>{n??'—'}</strong><small>{name}</small></div>)}</div></div>
    <h3>负责店铺</h3>
    <div className="tw:grid tw:gap-2">{shops.map(s=><button className="ac-store" disabled={busy} key={s.value} type="button"
      aria-pressed={shop===s.value} onClick={()=>setShop(s.value)}><Icon name="shop"/>{s.label}{s.value===row.shop_id && <small>当前</small>}<i/></button>)}</div>
    {!shops.length && <p>暂无可分配的店铺</p>}
    {row.shop_id && <p className="ac-warn gold"><Icon name="warn"/>调店后，进行中的接待将重新排队，正在处理的退款审核将释放。</p>}
  </>
}
