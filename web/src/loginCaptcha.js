const SCRIPT_URL = '/vendor/tianai/tac/js/tac.min.js'
const STYLE_URL = '/vendor/tianai/tac/css/tac.css'
const TICKET = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

let loader
let active

/**
 * 从校验响应中提取一次性 ticket；只接受标准 UUID，避免把异常响应带进登录请求。
 */
export function ticketFromResponse(response) {
  const token = response?.data?.token
  return typeof token === 'string' && TICKET.test(token) ? token : null
}

function loadStyle() {
  if (document.querySelector(`link[href="${STYLE_URL}"]`)) return
  const link = document.createElement('link')
  link.rel = 'stylesheet'
  link.href = STYLE_URL
  document.head.append(link)
}

/**
 * 懒加载官方 tac 构建产物；脚本只从同源静态目录加载，失败时不放行登录。
 */
export function loadLoginCaptcha() {
  if (window.TAC) return Promise.resolve(window.TAC)
  if (loader) return loader
  loadStyle()
  loader = new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[src="${SCRIPT_URL}"]`)
    const script = existing || document.createElement('script')
    let timer
    const settle = (error) => {
      clearTimeout(timer)
      script.onload = null
      script.onerror = null
      if (window.TAC) resolve(window.TAC)
      else reject(error || new Error('验证码组件未加载'))
    }
    script.onload = () => settle()
    script.onerror = () => settle(new Error('验证码组件加载失败'))
    if (!existing) {
      script.src = SCRIPT_URL
      script.async = true
      document.head.append(script)
    }
    timer = setTimeout(() => settle(new Error('验证码组件加载超时')), 10000)
  }).finally(() => {
    if (!window.TAC) {
      document.querySelector(`script[src="${SCRIPT_URL}"]`)?.remove()
      loader = undefined
    }
  })
  return loader
}

/**
 * 打开登录滑块验证码；验证成功回调 ticket，关闭/失败回调 onClose。
 */
export async function openLoginCaptcha({ container, onSuccess, onClose, onRetry }) {
  closeLoginCaptcha()
  const TianAiCaptcha = await loadLoginCaptcha()
  if (!container.isConnected) return
  const hostId = `login-captcha-${crypto.randomUUID()}`
  const host = document.createElement('div')
  host.id = hostId
  host.className = 'login-captcha-host'
  host.setAttribute('role', 'group')
  host.setAttribute('aria-label', '安全验证')
  container.append(host)

  let settled = false
  let instance
  const finish = (callback, value) => {
    if (settled) return
    settled = true
    try {
      instance?.destroyWindow()
    } catch {
      // SDK 已经销毁时忽略重复清理。
    }
    host.remove()
    active = undefined
    callback?.(value)
  }

  const config = {
    requestCaptchaDataUrl: '/api/auth/captcha/generate',
    validCaptchaUrl: '/api/auth/captcha/check',
    bindEl: `#${hostId}`,
    requestHeaders: { 'X-After-Sales-Request': '1' },
    validSuccess: (response) => {
      if (!host.isConnected) return
      const ticket = ticketFromResponse(response)
      if (!ticket) {
        finish(onClose, new Error('验证码响应缺少有效 ticket'))
        return
      }
      finish(onSuccess, ticket)
    },
    validFail: (_response, _captcha, tac) => {
      if (settled || !host.isConnected) return
      onRetry?.()
      tac.reloadCaptcha()
    },
    btnCloseFun: () => finish(onClose),
    btnRefreshFun: (_element, tac) => tac.reloadCaptcha(),
  }

  try {
    instance = new TianAiCaptcha(config, {
      logoUrl: null,
      i18n: { slider_title: '拖动小应完成安全验证' },
    })
    active = { instance, host }
    instance.init()
  } catch (failure) {
    finish(onClose, failure)
  }
}

/** 页面卸载或重复打开前清理；不触发业务回调。 */
export function closeLoginCaptcha() {
  if (!active) return
  const { instance, host } = active
  active = undefined
  try {
    instance?.destroyWindow()
  } catch {
    // 清理失败不改变登录状态。
  }
  host.remove()
}
