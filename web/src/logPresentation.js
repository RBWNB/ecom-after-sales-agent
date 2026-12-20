export const intents = { order:'订单查询', logistics:'物流查询', refund:'退款', human:'人工协助', policy:'政策咨询', general:'一般咨询', clarify:'澄清问题' }
export const toolNames = { query_order:'核对订单',query_logistics:'查询物流',create_ticket:'办理工单',refund_preview:'退款预检',submit_refund:'提交退款',cancel_refund:'取消退款草稿',ticket_context:'核对工单' }
export function localDate(daysAgo = 0, now = new Date()) {
  const date = new Date(now)
  date.setDate(date.getDate() - daysAgo)
  return [date.getFullYear(), String(date.getMonth()+1).padStart(2,'0'), String(date.getDate()).padStart(2,'0')].join('-')
}
export function fromPage(page) {
  return page.items.map(row => ({ ...row, ...page.traces?.[row.id] }))
}
export function toCsv(records) {
  // 对可能被电子表格当作公式执行的值添加文本前缀。
  return '\ufeff' + records.map(row => row.map(value => {
    const text = String(value ?? '')
    return '"' + (/^\s*[=+@-]|^[\t\r\n]/.test(text) ? "'" : '') + text.replaceAll('"','""') + '"'
  }).join(',')).join('\r\n')
}
export function diagnostic(row) {
  if (row.fail_code === 'INVALID_CREDENTIALS') return '请核对账号与输入法状态。若非本人操作，请检查近期登录来源并联系管理员。'
  if (row.action === 'LOGIN') return '请核对账号状态与登录来源，结合相邻记录排查重复失败。'
  if (row.kind || row.model_name) return '请按运行编号核对执行时间线与模型调用错误，确认业务结果后再处理。'
  return '请核对操作者权限和目标业务状态，避免重复提交。'
}
