export const SESSION_ENDED = 'after-sales-session-ended'

// 仅记录路由类别与请求标识，避免把会话、顾客输入或认证信息写入控制台。
function reportFailure(path, method = 'GET', response) {
  const route = String(path).split('?')[0]
  const known = ['address', 'shipment-card', 'orders', 'sessions', 'handoffs', 'attachments', 'recent',
    'refund-forms', 'chat', 'welcome', 'faqs', 'resume', 'current']
  const operation = route.split('/').findLast(part => known.includes(part)) || 'portal'
  console.warn('[portal]', { operation, method, status:response?.status ?? 'network',
    requestId:response?.headers?.get('X-Request-Id'), time:new Date().toISOString() })
}

export async function portalFetch(path, options = {}) {
  const headers = new Headers(options.headers)
  if (!['GET', 'HEAD'].includes((options.method || 'GET').toUpperCase())) {
    headers.set('X-After-Sales-Request', '1')
  }
  let response
  try {
    response = await fetch(path, { ...options, headers })
  } catch (error) {
    if (error.name !== 'AbortError') reportFailure(path, options.method)
    throw error
  }
  if (!response.ok) reportFailure(path, options.method, response)
  if (response.status === 401 && path !== '/api/auth/login') {
    window.dispatchEvent(new Event(SESSION_ENDED))
  }
  return response
}

export async function portalRequest(path, options = {}) {
  const { body, ...request } = options
  const response = await portalFetch(path, {
    ...request,
    cache: 'no-store',
    ...(body === undefined ? {} : {
      headers: { ...Object.fromEntries(new Headers(request.headers)), 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const message = {
      400: '请核对填写的资料。',
      401: '账号或口令无效，或登录已过期。',
      403: '当前账号无权执行此操作。',
      404: '未找到对应记录。',
      409: '账号名或客户绑定已存在。',
      428: '请先完成安全验证。',
    }[response.status]
    const failure = new Error(response.status === 409 && path.startsWith('/api/handoffs')
      ? '接待状态已变化，请查看最新状态。' : message || `服务暂不可用（HTTP ${response.status}），请稍后重试。`)
    failure.status = response.status
    throw failure
  }
  return response.status === 204 ? null : response.json()
}
