// 独立店铺数据验证商品主图、本人头像、权限和回收。
const assert = require('node:assert/strict')
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const base = process.env.STORE_WEB
const live = process.env.STORE_LIVE_MEDIA === '1'
const writeHeaders = { 'X-After-Sales-Request': '1', 'Content-Type': 'application/octet-stream' }

const button = (scope, name) => scope.getByRole('button', { name, exact: true })
const href = path => new URL(path, base).href

async function login(page, username, password, staff = false) {
  await page.goto(base)
  await page.locator('[name=username]').fill(username)
  await page.locator('[name=password]').fill(password)
  await button(page, '登录').click()
  if (staff) await button(page, '本店商品').waitFor()
  else await page.getByRole('heading', {name: '我的订单'}).waitFor()
}

async function picture(page, color) {
  return Buffer.from(await page.evaluate(tint => {
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 480
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = tint
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.fillStyle = '#eee1cb'
    ctx.fillRect(90, 110, 460, 260)
    ctx.fillStyle = '#344139'
    ctx.fillRect(130, 170, 380, 140)
    return canvas.toDataURL('image/png').split(',')[1]
  }, color), 'base64')
}

async function send(page, editor, label, bytes) {
  await editor.getByLabel('选择'+label).setInputFiles({ name: 'sample.png', mimeType: 'image/png', buffer: bytes })
  await editor.getByAltText(label+'预览').waitFor()
  const [response] = await Promise.all([
    page.waitForResponse(res => res.request().method() === 'PUT' && res.url().includes(label === '头像' ? '/avatar' : '/image')),
    button(editor, '保存'+label).click(),
  ])
  assert.equal(response.status(), 204)
  await editor.getByRole('status').filter({hasText: '已保存'+label}).waitFor()
}

async function imageLoaded(page, selector) {
  await page.waitForFunction(target => {
    const node = document.querySelector(target)
    return node?.complete && node.naturalWidth > 0
  }, selector)
}

async function verify(browser) {
  const seat = await browser.newPage({viewport: {width: 1130, height: 810}})
  const buyer = await browser.newPage({viewport: {width: 390, height: 844}})
  const other = await browser.newPage()
  const zhou = await browser.newPage()
  await login(seat, 'qinghe-one', process.env.STORE_STAFF_PASSWORD, true)
  await login(buyer, 'buyer-lin', process.env.STORE_PASSWORD)
  await login(zhou, 'buyer-zhou', process.env.STORE_ZHOU_PASSWORD)
  await login(other, 'muchuan-one', process.env.STORE_OTHER_STAFF_PASSWORD, true)
  await button(seat, '本店商品').click()
  const product = seat.locator('.product').filter({hasText: '原野 68'})
  const editor = product.locator('.media-editor')
  const catalog = async () => (await (await seat.request.get(href('/api/staff/products'))).json()).find(row => row.photo_key === 'keyboard')
  const original = await catalog()
  const path = '/api/staff/products/'+original.product_id+'/image'
  const raw = await picture(seat, '#adbbb5')
  const media = {headers: writeHeaders, data: raw}
  await product.locator('.product-row').click()
  await send(seat, editor, '商品图', raw)
  await imageLoaded(seat, '.product.expanded .product-row img[src*="/image?v="]')
  if (process.env.STORE_SCREENSHOTS !== '0') await seat.screenshot({ path: 'product-image-desktop.png' })
  const first = await catalog()
  assert.ok(first.image_id && first.version === original.version + 1)
  const staffSrc = href(path+'?v='+first.image_id)
  const buyerSrc = href('/api/customer/orders/QH12020826/image?v='+first.image_id)
  const downloaded = await buyer.request.get(buyerSrc)
  assert.equal(downloaded.status(), 200)
  assert.equal(downloaded.headers()['cache-control'], 'no-store')
  assert.equal(downloaded.headers()['x-content-type-options'], 'nosniff')
  assert.deepEqual(await downloaded.body(), await (await seat.request.get(staffSrc)).body())
  assert.equal((await other.request.get(staffSrc)).status(), 404)
  assert.equal((await other.request.put(href(path+'?version='+first.version), media)).status(), 404)
  assert.equal((await zhou.request.get(buyerSrc)).status(), 404)
  assert.equal((await buyer.request.get(buyerSrc.replace('QH12020826', 'QH12050318'))).status(), 404)
  assert.equal((await seat.request.put(href(path+'?version='+original.version), media)).status(), 409)
  assert.equal((await seat.request.put(href(path+'?version='+first.version), {...media, data: Buffer.from('invalid')})).status(), 415)
  await buyer.reload()
  await imageLoaded(buyer, '.order-card img[src*="/QH12020826/image"]')
  await buyer.locator('.order-card').filter({hasText: '原野 68'}).getByRole('button').click()
  await imageLoaded(buyer, '.context-strip img[src*="/QH12020826/image"]')
  if (!live) {
    await send(seat, editor, '商品图', await picture(seat, '#b9a5c9'))
    await imageLoaded(seat, '.product.expanded .product-row img[src*="/image?v="]')
    await button(editor, '移除商品图').waitFor()
    const second = await catalog()
    assert.notEqual(second.image_id, first.image_id)
    assert.equal((await seat.request.get(staffSrc)).status(), 404)
  }
  await button(editor, '移除商品图').click()
  await editor.getByRole('status').filter({hasText: '已移除商品图'}).waitFor()
  assert.equal((await catalog()).image_id, null)
  await buyer.reload()
  await imageLoaded(buyer, '.context-strip img[src*="keyboard"]')

  await buyer.getByRole('link', {name: '返回客服消息'}).click()
  await buyer.getByRole('navigation', {name: '手机导航'}).getByRole('link', {name: '我的', exact: true}).click()
  const profile = buyer.locator('.profile-media')
  const avatarPath = '/api/auth/me/avatar'
  await send(buyer, profile, '头像', raw)
  await imageLoaded(buyer, '.profile-media img[src*="/avatar?v="]')
  await imageLoaded(buyer, '.bar-account img[src*="/avatar?v="]')
  const avatar = await profile.getByAltText('我的头像').getAttribute('src')
  assert.ok(avatar?.startsWith(avatarPath+'?v='))
  if (process.env.STORE_SCREENSHOTS !== '0') await buyer.screenshot({ path: 'account-avatar-mobile.png' })
  assert.equal((await zhou.request.get(href(avatar))).status(), 404)
  assert.equal((await zhou.request.delete(href(avatarPath+'?current='+new URL(href(avatar)).searchParams.get('v')), {headers: writeHeaders})).status(), 409)
  assert.equal((await buyer.request.put(href(avatarPath), media)).status(), 409)
  await buyer.reload()
  await imageLoaded(buyer, '.profile-media img[src*="/avatar?v="]')
  if (!live) {
    await send(buyer, profile, '头像', await picture(buyer, '#dbc4a0'))
    assert.equal((await buyer.request.get(href(avatar))).status(), 404)
    await button(seat, '编辑我的头像').click()
    const dialog = seat.getByRole('dialog', {name: '我的头像'})
    await send(seat, dialog, '头像', raw)
    await imageLoaded(seat, 'button[aria-label="编辑我的头像"] img[src*="/avatar?v="]')
    await button(dialog, '移除头像').click()
    await dialog.getByRole('status').filter({hasText: '已移除头像'}).waitFor()
    await button(dialog, '关闭').click()
  }
  await button(profile, '移除头像').click()
  await profile.getByRole('status').filter({hasText: '已移除头像'}).waitFor()
  await button(profile, '选择头像').waitFor()
  assert.equal((await buyer.request.get(href(avatar))).status(), 404)
}

async function main() {
  const browser = await chromium.launch({executablePath: process.env.S6_CHROMIUM_EXECUTABLE})
  try { await verify(browser) }
  finally { await browser.close() }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
