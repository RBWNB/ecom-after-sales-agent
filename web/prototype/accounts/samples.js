// 答辩专用的内存数据，无网络回退，不保存口令。
const shops=['木川家居','青禾数码','岚屿户外'].map((display_name,i)=>({display_name,shop_id:'store'+i}))
const rows=[
  ['小林','buyer-lin'],['小周','buyer-zhou'],['林舟','lanyu-one',2],['木川坐席','muchuan-one',0],
  ['青禾坐席一','qinghe-one',1],['青禾坐席二','qinghe-two',1],['苏青','buyer-su'],['陈晨','buyer-chen'],
  ['许晴','buyer-xu'],['罗云','buyer-luo']
].map(([display_name,username,store],i)=>({
  id:String(i),display_name,username,enabled:i!==5,
  ...(store==null?{role:'CUSTOMER',customer_id:'guest'+i,cases:i?0:1}:
    {role:'AGENT',shop_id:shops[store].shop_id,online:i!==5,serving:i===5?0:1,tickets:2,refunds:0})
}))
const sessions=['台灯调光失灵，如何换货？','保温杯配送进度'].map((title,i)=>({
  title,thread_id:'sample-session-'+i,order_id:i?'LY12010608':'MC12010462',last_activity_at:new Date(Date.now()-i*86400000).toISOString()
}))
export async function sampleRequest(url,{body,method}={}) {
  const {pathname,searchParams}=new URL(url,location.origin)
  if(pathname.endsWith('/activity')) {
    const {cases,shop_id,online,serving,tickets,refunds}=rows.find(r=>r.id===pathname.split('/')[4])
    return {cases,shop_id,online,serving,tickets,refunds}
  }
  if(pathname.endsWith('/shops')) return shops
  if(pathname.endsWith('/unbound')) return [{customer_id:'D012',display_name:'李晴'}]
  if(method==='POST') {
    const {display_name,username,shop_id,customer_id,role}=body
    const id=String(rows.length)
    const row={id,display_name,username,role,enabled:true,shop_id,customer_id:role==='CUSTOMER'?customer_id||'guest'+id:null}
    rows.unshift(row)
    return row
  }
  if(method==='PATCH') {
    Object.assign(rows.find(r=>r.id===pathname.split('/')[4]),body)
    return
  }
  if(pathname.endsWith('/accounts')) return {items:[...rows]}
  if(pathname.endsWith('/sessions')) return {items:pathname.includes('/guest0/')?sessions:[]}
  if(pathname.endsWith('agent-runs')) {
    const thread_id=searchParams.get('thread_id')
    const lamp=thread_id===sessions[0].thread_id
    return {items:[{thread_id,turn_id:'t1',intent:lamp?'policy':'logistics',tool_count:2,summary:lamp?'核对订单、检索退换政策':'核对订单、查询物流'}]}
  }
  const lamp=pathname.endsWith('session-0')
  const items=lamp?[
    ['user','台灯可以开关，但亮度调不了，能换货吗？'],
    ['assistant','这盏台灯已经签收。请先长按调光键试试，如果还是没有变化，我可以帮你联系木川家居。'],
    ['user','试过了，麻烦帮我转人工。'],
    ['operator','你好，我是木川坐席。请补充一段调光视频，我来帮你核实换货条件。']
  ]:[['user','保温杯到哪了？'],['assistant','包裹已到南京，正在派送中。']]
  return {messages:items.map(([role,text],id)=>({role,text,id,turn_id:'t1',timestamp:new Date(Date.now()-(items.length-id)*60000).toISOString(),
    citations:lamp && id===1?[{title:'木川家居 · 台灯使用说明',quote:'长按调光键可连续调节亮度。'}]:[]}))}
}
