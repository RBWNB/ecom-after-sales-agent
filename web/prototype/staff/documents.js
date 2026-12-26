// 仅供坐席答辩页使用。版本、检索配置和模拟任务均在页面内存中，刷新即还原。
export function createDocumentDemo() {
  const rows=[]
  const now=()=>new Date().toISOString()
  const find=id=>rows.find(row=>row.version_id===id)
  function create(title,text,category,state,document_id=crypto.randomUUID(),file_format='md') {
    const version_id=crypto.randomUUID()
    const created_at=new Date(Date.now()-rows.length*86400000).toISOString()
    const blocks=text.split(/\n\s*\n/).filter(Boolean).map((text,ordinal)=>({
      ordinal,heading_path:[],locator:{paragraph:ordinal+1},kind:'paragraph',text,
    }))
    const row={
      version_id,document_id,title,category,created_at,state,file_format,
      answering:false,index_published:state==='READY',snapshot_hash:version_id.replaceAll('-','').repeat(2),
      snapshot:{blocks},block_count:blocks.length,aliases:category?['随行杯']:[],
      metadata:{title,category,synthetic:true,product_refs:category?['MC-CUP-01']:[],material_refs:category?['不锈钢']:[],draft:!category},
    }
    row.metadata.aliases=row.aliases
    if (category) Object.assign(row,{confirmed_by:'木川坐席',confirmed_at:created_at,published_at:created_at})
    return row
  }
  const cup=create('雾岭随行保温杯使用说明','# 首次使用\n\n用温水和中性清洁剂清洗杯身，晾干后再装入饮品。\n\n## 日常保养\n\n请使用**柔软海绵**，避免硬质刷具损伤涂层。','使用说明','READY')
  rows.push(cup,create('林间阅读台灯售后政策','演示资料\n\n调光异常时，请先核对电源连接并记录指示灯状态。','','AWAITING_CONFIRMATION'),
    create(cup.title,'用软布清洁杯身。','使用说明','RETIRED',cup.document_id))
  function publish(row) {
    const stamp=now()
    for (const previous of rows) {
      if (previous.document_id===row.document_id && previous.index_published) {
        Object.assign(previous,{state:'RETIRED',index_published:false,answering:false})
      }
    }
    Object.assign(row,{state:'READY',updated_at:stamp,published_at:row.published_at||stamp,index_published:true})
  }
  function schedule(row) {
    Object.assign(row,{state:'INDEX_PENDING',index_published:false,confirmed_at:now(),confirmed_by:'木川坐席'})
    setTimeout(()=>{ if (!row.deleted && row.state==='INDEX_PENDING') publish(row) },1100)
    return structuredClone(row)
  }
  return {
    products:{'MC-CUP-01':'雾岭随行保温杯'},
    list(offset) { return {items:structuredClone(rows.slice(offset,offset+20))} },
    detail(id) { return structuredClone(find(id)) },
    async upload(meta,file,doc) {
      const format=file.name.split('.').pop().toLowerCase()
      const text=['txt','md'].includes(format)?(await file.text()).slice(0,20000):'模拟资料 · 示例正文，未读取原件。\n\n请使用软布擦拭表面。'
      if (!text.trim()) throw new Error('文档没有可供核对的正文。')
      const row=create(meta.title,text,'','AWAITING_CONFIRMATION',doc||undefined,format)
      Object.assign(row.metadata,meta)
      if (meta.assist) row.metadata.suggestions=[{field:'category',matched:true,value:'使用说明',ordinal:0,quote:text.slice(0,32)}]
      rows.unshift(row)
      return structuredClone(row)
    },
    confirm(item,signal,metadata) {
      const row=find(item.version_id)
      row.metadata={...metadata}
      Object.assign(row,{title:metadata.title,category:metadata.category,aliases:metadata.aliases})
      return schedule(row)
    },
    change(id,action) {
      const row=find(id)
      if (action==='重新索引') return schedule(row)
      if (action==='重新解析') {
        const next=create(row.title,row.snapshot.blocks.map(b=>b.text).join('\n\n'),'','AWAITING_CONFIRMATION',row.document_id,row.file_format)
        rows.unshift(next)
        return structuredClone(next)
      }
      row.stopped=action==='停用'
      if (action==='开启检索与回答' || action==='关闭检索与回答') row.answering=action==='开启检索与回答'
      row.updated_at=now()
      return structuredClone(row)
    },
    remove(id) {
      for (const row of rows.filter(row=>row.document_id===id)) {
        Object.assign(row,{deleted:true,deleted_at:now(),index_published:false,state:'RETIRED'})
      }
    },
  }
}
