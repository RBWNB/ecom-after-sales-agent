import { portalFetch } from './portalTransport.js'

export async function refundRequest(path, body, order) {
  const headers = order ? { 'X-After-Sales-Order': order } : {}
  const response = await portalFetch(path, body === undefined ? { cache: 'no-store', headers } : {
    method: 'POST',
    headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(result.message || `请求未完成（${response.status}）`)
    error.status = response.status
    throw error
  }
  return result
}

export function reviewStatus(status) {
  return {
    PENDING_REVIEW: '待客服审核',
    NEEDS_INFO: '待补充资料',
    APPROVED: '模拟退款申请审核通过',
    CANCELLED: '退款申请已撤销',
    REJECTED: '退款申请已驳回',
  }[status] || '待核对'
}
