// Actual Chrome K2 authority/index publication flow. Synthetic documents and Fake vectors only.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const { chromium } = require('../web/runtime/browser/node_modules/playwright')
const root = path.resolve(__dirname, '..')
const work = path.join(root, 'experiments/work/knowledge')
const phase = process.argv[2] || 'prepare'

async function main() {
  const credentials = JSON.parse(await fs.readFile(path.join(work, 'runtime.json'), 'utf8'))
  const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--disable-gpu'] })
  const result = { phase, errors: [], external_requests: 0 }
  try {
    const context = await browser.newContext({ viewport: { width: 1360, height: 1000 } })
    const page = await context.newPage()
    page.setDefaultTimeout(30000)
    page.on('pageerror', e => result.errors.push(e.message))
    page.on('request', r => { if (!['127.0.0.1', 'localhost'].includes(new URL(r.url()).hostname)) result.external_requests++ })
    const open = async () => {
      const authentication = page.waitForResponse(r => new URL(r.url()).pathname === '/api/auth/me')
      await page.goto('http://127.0.0.1:15179')
      const auth = await authentication
      if (auth.status() === 401) {
        await page.getByLabel('账号', { exact: true }).fill('admin')
        await page.getByLabel('口令', { exact: true }).fill(credentials.admin_password)
        await page.getByRole('button', { name: '登录', exact: true }).click()
      } else assert.equal(auth.status(), 200)
      await page.getByRole('button', { name: '知识库', exact: true }).click()
      await page.getByRole('button', { name: '文档资料', exact: true }).click()
    }
    await open()
    const region = page.getByRole('region', { name: '店铺文档资料', exact: true })
    const get = async id => {
      const r = await page.request.get(`http://127.0.0.1:15179/api/admin/knowledge/versions/${id}`)
      assert.equal(r.status(), 200); return r.json()
    }
    const waitState = async (id, state) => {
      let item
      await assertEventually(async () => { item = await get(id); return item.state === state })
      await region.getByRole('button', { name: '刷新列表', exact: true }).click()
      await region.locator(`[data-version-id="${id}"]`).click()
      return item
    }
    const upload = async (text, replacement = false) => {
      if (replacement) await region.getByRole('button', { name: '上传新版本', exact: true }).click()
      else {
        await region.getByLabel('名称', { exact: true }).fill('K2 父子分块合成说明')
        await region.getByLabel('类别', { exact: true }).fill('测试商品资料')
        await region.getByLabel('适用商品编号').fill('A17')
        await region.getByLabel('面料或材料编号').fill('F03')
      }
      await region.getByLabel('原件', { exact: true }).setInputFiles({ name: 'synthetic.txt', mimeType: 'text/plain', buffer: Buffer.from(text) })
      const [response] = await Promise.all([
        page.waitForResponse(r => r.request().method() === 'POST' && /\/knowledge\/documents(?:\/[\w-]+\/versions)?$/.test(new URL(r.url()).pathname)),
        region.getByRole('button', { name: '上传并解析', exact: true }).click(),
      ])
      assert.equal(response.status(),202)
      const item = await response.json(); assert.equal(item.effective,false)
      await region.getByLabel('我已核对解析内容、适用范围和演示标识，可供客服引用').waitFor()
      await region.getByLabel('我已核对解析内容、适用范围和演示标识，可供客服引用').check()
      await region.getByRole('button', { name: '确认内容并等待索引', exact: true }).click()
      return item
    }
    if (phase === 'prepare') {
      const item = await upload('A17采用F03面料。棉含量80%。建议低温洗涤。禁止烘干。\n\n本资料仅用于无付费K2流程验证。')
      await region.getByText('已确认，待索引 · TXT', { exact: true }).waitFor()
      result.source = item
      await fs.writeFile(path.join(work,'k2-browser-source.json'),JSON.stringify(item))
      await page.screenshot({path:path.join(work,'k2-pending.png'),fullPage:true})
    } else if (phase === 'publish') {
      const old = JSON.parse(await fs.readFile(path.join(work,'k2-browser-source.json'),'utf8'))
      const published = await waitState(old.version_id,'READY')
      assert.equal(published.index_published,true); assert.equal(published.effective,false)
      await region.getByText('索引已发布（问答尚未接入） · TXT',{exact:true}).waitFor()
      result.recovered_after_restart = true
      await assertEventually(async()=>await region.getByRole('button',{name:'上传新版本',exact:true}).isEnabled())
      await page.screenshot({path:path.join(work,'k2-ready.png'),fullPage:true})
      const failed = await upload('超长句测试面料说明'.repeat(400),true)
      const failure = await waitState(failed.version_id,'FAILED')
      assert.equal(failure.safe_error_code,'INDEX_REJECTED')
      assert.equal((await get(old.version_id)).index_published,true)
      result.partial_failure_keeps_previous = true
      await region.getByRole('button',{name:'重试索引',exact:true}).click()
      await waitState(failed.version_id,'FAILED')
      await page.screenshot({path:path.join(work,'k2-failed.png'),fullPage:true})
      const next = await upload('A17新版采用F03面料。棉含量80%。不可烘干。\n\n新版仅供K2验证。',true)
      const ready = await waitState(next.version_id,'READY')
      assert.equal(ready.index_published,true); assert.equal(ready.effective,false)
      await assertEventually(async()=> (await get(old.version_id)).cleanup_state==='READY')
      assert.equal((await get(old.version_id)).state,'RETIRED')
      result.new_version = next
      result.old_version_retired_and_cleaned = true
      await fs.writeFile(path.join(work,'k2-browser-next.json'),JSON.stringify(next))
      const mobile = await browser.newContext({ viewport:{width:390,height:844}, storageState:await context.storageState() })
      const small = await mobile.newPage()
      await small.goto('http://127.0.0.1:15179')
      await small.getByRole('button',{name:'知识库',exact:true}).click()
      await small.getByRole('button',{name:'文档资料',exact:true}).click()
      await small.locator(`[data-version-id="${next.version_id}"]`).click()
      await small.getByText('索引已发布（问答尚未接入） · TXT',{exact:true}).waitFor()
      assert.equal(await small.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      await small.screenshot({path:path.join(work,'k2-mobile.png'),fullPage:true})
      result.mobile_overflow = false
      await mobile.close()
    } else if (phase === 'capture') {
      const next = JSON.parse(await fs.readFile(path.join(work,'k2-browser-next.json'),'utf8'))
      await waitState(next.version_id,'READY')
      await region.getByText('索引已发布（问答尚未接入） · TXT',{exact:true}).waitFor()
      await assertEventually(async()=>await region.getByRole('button',{name:'上传新版本',exact:true}).isEnabled())
      await page.screenshot({path:path.join(work,'k2-ready-final.png'),fullPage:true})
      const mobile = await browser.newContext({viewport:{width:390,height:844},storageState:await context.storageState()})
      const small = await mobile.newPage()
      await small.goto('http://127.0.0.1:15179')
      await small.getByRole('button',{name:'知识库',exact:true}).click()
      await small.getByRole('button',{name:'文档资料',exact:true}).click()
      await small.locator(`[data-version-id="${next.version_id}"]`).click()
      await small.getByText('索引已发布（问答尚未接入） · TXT',{exact:true}).waitFor()
      assert.equal(await small.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      await small.screenshot({path:path.join(work,'k2-mobile-final.png'),fullPage:true})
      result.complete_detail_visible=true
      await mobile.close()
    } else if (phase === 'lifecycle') {
      const item=await upload('A17采用F03面料。棉含量80%。请低温洗涤。禁止烘干。')
      const ready=await waitState(item.version_id,'READY')
      assert.equal(ready.index_published,true);assert.equal(ready.effective,false)
      await region.getByText('索引已发布（问答尚未接入） · TXT',{exact:true}).waitFor()
      await region.getByLabel('确认使整份文档及所有版本失效').check()
      await region.getByRole('button',{name:'删除文档',exact:true}).click()
      await assertEventually(async()=> (await get(item.version_id)).cleanup_state==='READY')
      await open()
      const deleted=await waitState(item.version_id,'RETIRED')
      assert.equal(deleted.deleted,true);assert.equal(deleted.index_published,false);assert.equal(deleted.cleanup_state,'READY')
      await region.getByText('索引清理：已完成',{exact:true}).waitFor()
      await page.screenshot({path:path.join(work,'k2-deleted.png'),fullPage:true})
      result.source=item;result.upload_preview_confirm_ready_delete_refresh=true
    } else if (phase === 'delete') {
      const next = JSON.parse(await fs.readFile(path.join(work,'k2-browser-next.json'),'utf8'))
      assert.equal((await waitState(next.version_id,'READY')).index_published,true)
      result.published_survives_second_restart = true
      await region.getByLabel('确认使整份文档及所有版本失效').check()
      await region.getByRole('button',{name:'删除文档',exact:true}).click()
      await assertEventually(async()=> (await get(next.version_id)).cleanup_state==='READY')
      await page.reload(); await open()
      const deleted = await waitState(next.version_id,'RETIRED')
      assert.equal(deleted.deleted,true);assert.equal(deleted.index_published,false);assert.equal(deleted.cleanup_state,'READY')
      await region.getByText('索引清理：已完成',{exact:true}).waitFor()
      await page.screenshot({path:path.join(work,'k2-deleted.png'),fullPage:true})
      result.deleted_after_refresh = true
    } else throw Error('Unknown phase')
    assert.deepEqual(result.errors,[]);assert.equal(result.external_requests,0)
    await fs.writeFile(path.join(work,`k2-browser-${phase}.json`),JSON.stringify(result,null,2))
    console.log(JSON.stringify(result))
  } catch (error) {
    await fs.writeFile(path.join(work,`k2-browser-${phase}-failed.json`),JSON.stringify({...result,failure:error.message},null,2))
    throw error
  } finally { await browser.close() }
}
async function assertEventually(predicate) {
  const until=Date.now()+60000
  while(Date.now()<until) { if(await predicate()) return; await new Promise(r=>setTimeout(r,300)) }
  throw Error('Expected authoritative state was not observed')
}
main().catch(e=>{console.error(e);process.exitCode=1})
