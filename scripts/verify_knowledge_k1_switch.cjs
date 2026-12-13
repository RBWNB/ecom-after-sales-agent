// Exercise detail-switch intent isolation and expanded pagination in real Chrome.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const { chromium } = require('../web/runtime/browser/node_modules/playwright')
async function main() {
  const work = path.resolve(__dirname, '../experiments/work/knowledge')
  const credentials = JSON.parse(await fs.readFile(path.join(work, 'runtime.json'), 'utf8'))
  const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--disable-gpu'] })
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 1000 } })
    await page.goto('http://127.0.0.1:15179')
    await page.getByLabel('账号', { exact: true }).fill('admin'); await page.getByLabel('口令', { exact: true }).fill(credentials.admin_password)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await page.getByRole('button', { name: '知识库', exact: true }).click(); await page.getByRole('button', { name: '文档资料', exact: true }).click()
    const sources = await page.evaluate(async () => {
      const out = []
      for (const code of ['A','B']) {
        const data = new FormData()
        data.append('metadata',new Blob([JSON.stringify({request_id:crypto.randomUUID(),title:`切换回归 ${code}`,category:'合成资料',product_refs:[`P-${code}`],material_refs:['M-TEST'],aliases:['测试别名'],synthetic:true})],{type:'application/json'}))
        data.append('file',new File([`合成资料 ${code}`],`${code}.txt`))
        const response=await fetch('/api/admin/knowledge/documents',{method:'POST',headers:{'X-After-Sales-Request':'1'},body:data})
        if(response.status!==202) throw Error('fixture upload failed')
        out.push(await response.json())
      }
      return out
    })
    for (const source of sources) await page.waitForFunction(async id => (await (await fetch(`/api/admin/knowledge/versions/${id}`)).json()).state === 'AWAITING_CONFIRMATION', source.version_id)
    const region = page.getByRole('region', { name: '店铺文档资料', exact: true })
    await region.getByRole('button', { name:'刷新列表',exact:true }).click()
    await region.locator(`[data-version-id="${sources[0].version_id}"]`).click()
    const checkbox=region.getByLabel('我已核对解析内容、适用范围和演示标识，可供客服引用')
    await checkbox.check()
    let release
    const held = new Promise(resolve=>{release=resolve})
    await page.route(`**/api/admin/knowledge/versions/${sources[1].version_id}`,async route=>{await held;await route.continue()})
    await region.locator(`[data-version-id="${sources[1].version_id}"]`).click()
    await region.getByText('正在读取版本，确认和删除暂不可用…',{exact:true}).waitFor()
    assert.equal(await region.getByRole('button',{name:'确认内容并等待索引',exact:true}).count(),0)
    release()
    await checkbox.waitFor()
    assert.equal(await checkbox.isChecked(),false)
    await region.locator('.knowledge-metadata').getByText('P-B',{exact:true}).waitFor()
    await region.locator('.knowledge-metadata').getByText('演示资料',{exact:true}).waitFor()
    await page.unrouteAll()
    const more=region.getByRole('button',{name:'加载更多',exact:true})
    assert.equal(await more.count(),1)
    await more.click()
    await page.waitForFunction(()=>document.querySelectorAll('.knowledge-list li').length>20)
    const count=await region.locator('.knowledge-list li').count()
    const [response]=await Promise.all([
      page.waitForResponse(r=>new URL(r.url()).pathname==='/api/admin/knowledge/documents' && new URL(r.url()).searchParams.get('offset')==='20'),
      region.getByRole('button',{name:'刷新列表',exact:true}).click(),
    ])
    assert.equal(response.status(),200)
    assert.equal(await region.locator('.knowledge-list li').count(),count)
    await page.screenshot({path:path.join(work,'k1-desktop.png'),fullPage:true,animations:'disabled'})
    for(const source of sources) assert.equal((await page.request.delete(new URL(`/api/admin/knowledge/documents/${source.document_id}`, page.url()).href,{headers:{'X-After-Sales-Request':'1'}})).status(),204)
    const result={detail_switch_freezes_actions:true,confirmation_does_not_cross_versions:true,metadata_from_saved_version:true,expanded_rows:count,pagination_preserved:true}
    await fs.writeFile(path.join(work,'k1-switch-audit.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result))
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
