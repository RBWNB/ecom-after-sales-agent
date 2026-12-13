// Capture fresh mobile context and measure actual DOM rather than accepting a corrupted long capture.
const fs = require('node:fs/promises')
const path = require('node:path')
const { chromium } = require('../web/runtime/browser/node_modules/playwright')
async function main() {
  const work = path.resolve(__dirname, '../experiments/work/knowledge')
  const runtime = JSON.parse(await fs.readFile(path.join(work, 'runtime.json'), 'utf8'))
  const source = JSON.parse(await fs.readFile(path.join(work, 'k1-browser-source.json'), 'utf8'))
  const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--disable-gpu'] })
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
    await page.goto('http://127.0.0.1:15179')
    await page.getByLabel('账号', { exact: true }).fill('admin')
    await page.getByLabel('口令', { exact: true }).fill(runtime.admin_password)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await page.getByRole('button', { name: '知识库', exact: true }).click()
    await page.getByRole('button', { name: '文档资料', exact: true }).click()
    await page.locator(`[data-version-id="${source.version_id}"]`).click()
    await page.getByText('已失效 · TXT', { exact: true }).waitFor()
    await page.evaluate(() => document.fonts.ready)
    const dom = await page.evaluate(() => ({ headers: document.querySelectorAll('.topbar').length,
      width: innerWidth, viewportHeight: innerHeight, pageHeight: document.documentElement.scrollHeight,
      overflow: document.documentElement.scrollWidth > innerWidth,
      formCount: document.querySelectorAll('.knowledge-workspace form').length,
      checkboxes: [...document.querySelectorAll('.knowledge-workspace input[type=checkbox]')].map(x => ({ width: x.getBoundingClientRect().width, height: x.getBoundingClientRect().height })) }))
    if (dom.headers !== 1 || dom.formCount !== 1 || dom.overflow) throw Error('DOM layout failed')
    await page.screenshot({ path: path.join(work, 'k1-mobile.png'), fullPage: true, animations: 'disabled' })
    await page.screenshot({ path: path.join(work, 'k1-mobile-top.png'), animations: 'disabled' })
    await page.getByLabel('原件', { exact: true }).scrollIntoViewIfNeeded()
    await page.screenshot({ path: path.join(work, 'k1-mobile-form.png'), animations: 'disabled' })
    await page.locator('.knowledge-preview').scrollIntoViewIfNeeded()
    await page.screenshot({ path: path.join(work, 'k1-mobile-preview.png'), animations: 'disabled' })
    await page.setViewportSize({ width: 1360, height: 1000 })
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    await page.screenshot({ path: path.join(work, 'k1-desktop.png'), fullPage: true, animations: 'disabled' })
    await fs.writeFile(path.join(work, 'k1-layout-audit.json'), JSON.stringify(dom, null, 2))
    console.log(JSON.stringify(dom))
  } finally { await browser.close() }
}
main().catch(e => { console.error(e); process.exitCode = 1 })
