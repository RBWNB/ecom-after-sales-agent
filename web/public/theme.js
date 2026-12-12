// 在 Vue 和样式表加载前确定配色，跨入口导航时避免闪白。
(() => {
  const key = 'youying.theme'
  const system = matchMedia('(prefers-color-scheme: dark)')
  const root = document.documentElement
  let preference
  let transition

  function reveal(origin) {
    if (!origin || !document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      apply()
      return
    }
    const { x, y } = origin
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))
    root.style.setProperty('--theme-origin', `${x}px ${y}px`)
    root.style.setProperty('--theme-radius', `${Math.ceil(radius)}px`)
    root.classList.add('theme-switching')
    const current = document.startViewTransition(apply)
    transition = current
    // 连续点击或页面隐藏时浏览器可以跳过过渡，配色仍由 apply 更新。
    current.ready.catch(() => {})
    current.finished.finally(() => {
      if (transition !== current) return
      transition = null
      root.classList.remove('theme-switching')
      root.style.removeProperty('--theme-origin')
      root.style.removeProperty('--theme-radius')
    })
  }

  function isDark() {
    return preference === 'dark' || (preference !== 'light' && system.matches)
  }

  function apply() {
    const dark = isDark()
    root.classList.toggle('dark', dark)
    root.style.colorScheme = dark ? 'dark' : 'light'
    root.style.backgroundColor = dark ? '#151716' : '#f7f7f4'
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', root.style.backgroundColor)
  }

  function restore() {
    try { preference = localStorage.getItem(key) } catch { /* 隐私模式仍可在当前页面切换 */ }
    apply()
  }

  restore()
  system.addEventListener('change', apply)
  window.addEventListener('pageshow', event => { if (event.persisted) restore() })
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) restore()
  })
  window.addEventListener('youying:toggle-theme', event => {
    preference = isDark() ? 'light' : 'dark'
    transition?.skipTransition()
    reveal(event.detail)
    try { localStorage.setItem(key, preference) } catch { /* 当前页面已生效 */ }
  })
})()
