// Actual Chrome K1 checks using synthetic documents; no chat/model/embedding requests are sent.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const { chromium } = require('../web/runtime/browser/node_modules/playwright')
const root = path.resolve(__dirname, '..')
const work = path.join(root, 'experiments/work/knowledge')

async function main() {
  const credentials = JSON.parse(await fs.readFile(path.join(work, 'runtime.json'), 'utf8'))
  const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true })
  const result = { phase: process.argv[2] || 'import', provider_requests: 0, errors: [] }
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 1000 } })
    page.setDefaultTimeout(15000)
    page.on('pageerror', error => result.errors.push(error.name + ': ' + error.message))
    page.on('request', request => { if (!new URL(request.url()).hostname.match(/^(127\.0\.0\.1|localhost)$/)) result.provider_requests++ })
    await page.goto('http://127.0.0.1:15179')
    await page.getByLabel('账号', { exact: true }).fill('admin')
    await page.getByLabel('口令', { exact: true }).fill(credentials.admin_password)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await page.getByRole('button', { name: '知识库', exact: true }).click()
    await page.getByRole('button', { name: '文档资料', exact: true }).click()
    const region = page.getByRole('region', { name: '店铺文档资料', exact: true })
    if (result.phase === 'import') {
      await region.getByLabel('名称', { exact: true }).fill('K1 浏览器合成资料')
      await region.getByLabel('类别', { exact: true }).fill('商品资料')
      await region.getByLabel('适用商品编号').fill('A17')
      await region.getByLabel('面料或材料编号').fill('F03')
      await region.getByLabel('原件', { exact: true }).setInputFiles({ name: 'synthetic.txt', mimeType: 'text/plain', buffer: Buffer.from('A17 使用 F03 面料。\n\n本文件仅用于无付费导入验收。') })
      const [response] = await Promise.all([
        page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/admin/knowledge/documents'),
        region.getByRole('button', { name: '上传并解析', exact: true }).click(),
      ])
      assert.equal(response.status(), 202)
      const item = await response.json()
      result.version_id = item.version_id; result.document_id = item.document_id
      assert.equal(item.effective, false)
      assert.equal('file_key' in item, false)
      await region.getByLabel('我已核对解析内容、适用范围和演示标识，可供客服引用').waitFor()
      await region.getByRole('region', { name: '解析预览' }).getByText('A17 使用 F03 面料。', { exact: true }).waitFor()
      await region.getByLabel('我已核对解析内容、适用范围和演示标识，可供客服引用').check()
      await region.getByRole('button', { name: '确认内容并等待索引', exact: true }).click()
      await region.getByText('已确认，待索引 · TXT', { exact: true }).waitFor()
      result.confirmed_not_published = true
      await fs.writeFile(path.join(work, 'k1-browser-source.json'), JSON.stringify(item))
      await page.screenshot({ path: path.join(work, 'k1-desktop.png'), fullPage: true })
      await page.setViewportSize({ width: 390, height: 844 })
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
      await page.screenshot({ path: path.join(work, 'k1-mobile.png'), fullPage: true })
      result.mobile_overflow = false
    } else {
      const item = JSON.parse(await fs.readFile(path.join(work, 'k1-browser-source.json'), 'utf8'))
      result.version_id = item.version_id
      await region.locator(`[data-version-id="${item.version_id}"]`).click()
      await region.getByText('已确认，待索引 · TXT', { exact: true }).waitFor()
      result.survived_restart = true
      await page.screenshot({ path: path.join(work, 'k1-desktop.png'), fullPage: true })
      await page.setViewportSize({ width: 390, height: 844 })
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
      await page.screenshot({ path: path.join(work, 'k1-mobile.png'), fullPage: true })
      await page.setViewportSize({ width: 1360, height: 1000 })
      await region.getByLabel('确认使整份文档及所有版本失效').check()
      await region.getByRole('button', { name: '删除文档', exact: true }).click()
      await region.getByText('已失效 · TXT', { exact: true }).waitFor()
      await page.reload()
      await page.getByRole('button', { name: '知识库', exact: true }).click()
      await page.getByRole('button', { name: '文档资料', exact: true }).click()
      await page.locator(`[data-version-id="${item.version_id}"]`).click()
      await page.getByText('已失效 · TXT', { exact: true }).waitFor()
      result.deleted_after_refresh = true
      await page.screenshot({ path: path.join(work, 'k1-deleted.png'), fullPage: true })
    }
    assert.deepEqual(result.errors, [])
    assert.equal(result.provider_requests, 0)
    await fs.writeFile(path.join(work, `k1-browser-${result.phase}.json`), JSON.stringify(result, null, 2))
    console.log(JSON.stringify(result))
  } finally { await browser.close() }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
