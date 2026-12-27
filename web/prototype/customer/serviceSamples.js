// 数据只在答辩原型内使用，刷新页面重置。
export function serviceSamples(orders) {
  const at=days=>new Date(Date.now()+days*86400000).toISOString()
  const rows=orders.map((p,i)=>({order_id:p.id,item_name:p.name,amount:p.price,state:i===2?'waiting':'ready',
    paid:at(i===2?-3:-38-i*95),signed:i===2?null:at(-35-i*95),covered:i!==2,invoice:i===1?'INV-202612-0139':null,invoice_date:at(-4)}))
  return {orders:[...rows,...[1,2].map(n=>({...rows[2],order_id:'DEMO-00000'+n,source:rows[2].order_id})),
    {...rows[0],order_id:'DEMO-000003',source:rows[0].order_id,coupon:'CP-202612-2981',valid_coupon:true,coupon_end:at(17)}],
    cases:[{kind:'退款',status:'PENDING',order_id:orders[0].id,id:'RF202612-053182',updated:at(-1)},
      {kind:'工单',status:'PROCESSING',order_id:orders[2].id,id:'TK202612-104625',updated:at(-2)},
      {kind:'工单',status:'RESOLVED',order_id:orders[1].id,id:'TK202612-020826',updated:at(-6)}]}
}
