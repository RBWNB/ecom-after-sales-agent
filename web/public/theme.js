// 在 Vue 和样式表加载前确定配色，跨入口导航时避免闪白。
(() => {
  const key = 'youying.theme'
  const system = matchMedia('(prefers-color-scheme: dark)')
  const root = document.documentElement
  let preference

  function apply() {
    const dark = preference === 'dark' || (preference !== 'light' && system.matches)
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
  window.addEventListener('youying:toggle-theme', () => {
    preference = root.classList.contains('dark') ? 'light' : 'dark'
    apply()
    try { localStorage.setItem(key, preference) } catch { /* 当前页面已生效 */ }
  })
})()
