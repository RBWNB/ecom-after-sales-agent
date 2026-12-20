// 仅供独立页面演示。按实际接口分页和筛选，不读取登录态。
const at = (i,delta=0) => new Date(Date.now()-60000-i*12000000+delta).toISOString()
const logins = Array.from({length:84},(_,i)=>{
  const failed = i%8===0
  const browser = ['Chrome','Safari','Firefox'][i%3]
  return {
    id:'login-demo-'+(1000+i), logged_at:at(i), username:['admin','木川坐席','小周','小林'][i%4],
    role:['ADMIN','AGENT','CUSTOMER','CUSTOMER'][i%4], result:failed?'FAILED':'SUCCESS',
    action:!failed && i%5===0?'LOGOUT':'LOGIN', fail_code:failed?'INVALID_CREDENTIALS':null,
    ip_address:i%3?'192.0.2.'+(i+1):'127.0.0.1', browser, user_agent:browser+' · macOS · 桌面端',
  }
})
const runs = Array.from({length:28},(_,i)=>({
  id:'demo-run-'+(1500+i), thread_id:'session-'+(101+i), turn_id:'turn-'+(30+i), customer_id:'guest',
  username:i%2?'小林':'小周', order_id:'MC'+(12010999+i), intent:i%2?'order':'logistics', kind:'CHAT',
  logged_at:at(i), started_at:at(i), finished_at:at(i,1830), duration_ms:1830, proxy_ms:1852,
  tool_count:i%2?1:2, call_count:1, provider:'Mock', model_name:'演示模型', input_tokens:356, output_tokens:89,
  result:i%4===1?'INTERRUPTED':'IDLE', degraded:i%4===2, degradation_reasons:i%4===2?['主模型超时，转用备用模型']:[], error_code:i%4===1?'TOOL_TIMEOUT':null, log_state:'MATCHED',
}))
const calls = runs.map(r=>({...r,id:'call-'+r.id,run_id:r.id,source:'CHAT',call_id:'model-'+r.id,call_type:'AGENT_CHAT',
  result:'SUCCESS',duration_ms:960,finished_at:new Date(Date.parse(r.logged_at)+960).toISOString(),error_code:null}))
const operations = logins.slice(0,12).map((r,i)=>({id:'op-'+i,logged_at:r.logged_at,username:'木川坐席',role:'AGENT',
  action:'CLAIM_HANDOFF',module:'HANDOFF',biz_id:'TK-DEMO-'+i,result:'SUCCESS'}))
const data = {logins,operations,'agent-runs':runs,'model-calls':calls}
export async function sampleRequest(path) {
  const {pathname,searchParams:q} = new URL(path,'https://demo.example')
  if(pathname.startsWith('/api/admin/customers/')) return {messages:[{id:1,role:'user',text:'请帮我确认这笔订单的状态。'}]}
  const [type,id,part] = pathname.split('/').slice(4)
  const rows = data[type]
  if(id && id!=='summary'){
    const row = rows.find(r=>r.id===id)
    if(part==='calls') return {items:calls.filter(c=>c.run_id===id)}
    if(part==='events') return {items:[
      {type:'agent_started'}, {type:'plan_validated'},
      ...['query_order','query_logistics'].slice(0,row.tool_count).map((tool,i)=>({
        type:'tool_result',tool,ok:!row.error_code,input_summary:'订单号、关联会话（值已隐藏）',duration_ms:i?215:106,error_code:row.error_code,
      })),{type:'done',status:row.result},
    ].map((event,sequence)=>({...event,sequence,timestamp:new Date(Date.parse(row.logged_at)+sequence*300).toISOString()}))}
    return row
  }
  const items=rows.filter(r=>[...q].every(([k,v])=>{
    if(k==='from') return r.logged_at>=v
    if(k==='to') return r.logged_at<v
    return ['offset','limit'].includes(k) || r[k]===v
  }))
  const total=items.length
  if(id==='summary'){
    const failures=items.filter(r=>['FAILED','INTERRUPTED'].includes(r.result)).length
    return {total,failures,successes:total-failures,...(['agent-runs','model-calls'].includes(type)?{
      call_count:total,successful_calls:total,input_tokens:356*total,output_tokens:89*total,unresolved_runs:0,unknown_usage:0,
    }:{})}
  }
  const start=Number(q.get('offset')),end=start+Number(q.get('limit')||20)
  return {items:items.slice(start,end),has_more:total>end}
}
