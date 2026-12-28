// 对已启动的 H5 实例做只读页面检查。每个宽度生成一次短期验证码，不验证、不提交口令。
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const assert = require('node:assert/strict')
const fs = require('node:fs')
const https = require('node:https')
const { X509Certificate } = require('node:crypto')
const url = new URL(fs.readFileSync('work/h5/url.txt','utf8'))
const ca = fs.readFileSync('work/h5/cert.pem')

async function main() {
  await new Promise((resolve,reject)=>{
    https.get(new URL('/',url),{ca},res=>{
      res.resume()
      if (res.statusCode!==403) return reject(Error('缺少入口校验'))
      resolve()
    }).on('error',reject)
  })
  const pin = new X509Certificate(ca).publicKey.export({type:'spki',format:'der'})
  const fingerprint = require('node:crypto').createHash('sha256').update(pin).digest('base64')
  const browser = await chromium.launch({channel:'chrome',args:['--no-proxy-server',
    '--ignore-certificate-errors-spki-list='+fingerprint]})
  try {
    for (const width of [320,390,430]) {
      const page = await browser.newPage({viewport:{width,height:width===320?568:844},isMobile:true,hasTouch:true})
      page.setDefaultTimeout(8000)
      await page.route('**/*',route=>{
        const target = new URL(route.request().url())
        if (target.origin!==url.origin || target.pathname==='/api/auth/login') return route.abort()
        return route.continue()
      })
      await page.goto(url.href)
      await page.locator('#login-account').fill('layout-test')
      await page.locator('#login-password').fill('test-only')
      await page.locator('.sign-in-action').tap()
      const handle = page.locator('.slider-move-btn')
      await handle.waitFor()
      await handle.click({trial:true})
      await page.waitForFunction(()=>{
        const puzzle = document.querySelector('#tianai-captcha')?.getBoundingClientRect()
        const card = document.querySelector('.sign-in-sheet').getBoundingClientRect()
        return puzzle && puzzle.width>=299 && puzzle.left>=card.left && puzzle.right<=card.right
      },null,{timeout:4000})
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.locator('.check-back').tap()
      await page.locator('#login-password').waitFor()
      const status = await page.evaluate(async()=>Promise.all(
        ['/api/admin/accounts','/api/staff/products','/prototype/sound/','/api/customer/orders']
          .map(async path=>(await fetch(path)).status)))
      assert.deepEqual(status,[404,404,404,401])
      await page.close()
      console.log('H5 login and access checks passed',width)
    }
  } finally { await browser.close() }
}
main().catch(error=>{
  console.error(error.message.replaceAll(url.pathname,'/open/[private]'))
  process.exitCode=1
})
