// 仅在全新的临时 Chromium 配置中运行。所有网络请求均由本测试截获，不会访问商城。
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const fs = require("node:fs"), os = require("node:os"), path = require("node:path")
const assert = require("node:assert/strict")
const source = "https://cart.szlcsc.com/cart/display.html"
const folder = path.resolve(process.argv[2] || path.join(__dirname, "../cart-extension"))
const example = (code, qty, sum, checked = true) => '<ul id="product-item-' + code + '"><li><input type=checkbox ' +
  (checked ? "checked" : "") + '></li><li>' + code + ' <span>测试型号</span></li><li>示例品牌</li>' +
  '<li><s>¥24.85</s></li><li>现货 10000</li><li><input type=text value="' + qty + '"></li><li>' + sum + '</li><li>其他</li></ul>'
const fixture = '<!doctype html><meta charset=utf-8><title>隔离购物车样例</title>' +
  example("C55159907", 5, "￥23.61") + example("C17702047", 70, "¥20.56") +
  example("C12345", 1, "¥99.99", false) +
  '<section><div id="summary">已选中 2 种商品 应付金额：￥44.17</div><button id="accout_lcsc">去结算</button></section>'

async function run() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "tp-extension-"))
  const local = path.join(temp, "extension")
  fs.cpSync(folder, local, {recursive:true})
  // 测试探针仅提供这个临时扩展自己的弹窗地址，读取逻辑与发布文件逐字相同。
  const manifest = JSON.parse(fs.readFileSync(path.join(local,"manifest.json"),"utf8"))
  manifest.content_scripts[0].js.push("test-address.js")
  fs.writeFileSync(path.join(local,"test-address.js"),
    'document.documentElement.dataset.popup = chrome.runtime.getURL("popup.html")')
  fs.writeFileSync(path.join(local,"manifest.json"), JSON.stringify(manifest))
  const options = {
    headless:true, channel:"chromium", executablePath:process.env.TP_CHROMIUM || undefined,
    acceptDownloads:true, downloadsPath:path.join(temp, "downloads"),
    args:["--disable-extensions-except="+local, "--load-extension="+local, "--disable-background-networking","--no-first-run"],
  }
  let ctx
  try {
    ctx = await chromium.launchPersistentContext(path.join(temp, "profile"), options)
    ctx.setDefaultTimeout(9000)
    await ctx.route(/^https?:/, r => r.request().url() === source ?
      r.fulfill({status:200, contentType:"text/html; charset=utf-8",body:fixture}) : r.abort())
    const cart = ctx.pages()[0]
    await cart.goto(source)
    await cart.waitForFunction(() => document.documentElement.dataset.popup)
    const popupUrl = await cart.getAttribute("html", "data-popup")
    const popup = await ctx.newPage()
    popup.on("pageerror", e=>console.error(e.message))
    const read = async () => {
      await cart.bringToFront()
      await popup.goto(popupUrl)
      await popup.waitForFunction(() => !document.querySelector("#result")?.innerText.includes("核对已选"),null,{polling:100})
      return popup.locator("main").innerText()
    }
    const good = await read()
    assert.match(good,/2 种 · 券前 ¥44\.17/)
    const download = await popup.evaluate(async () => {
      const [rec] = await chrome.downloads.search({limit:1,orderBy:["-startTime"]})
      return {url: rec.url, name:rec.filename}
    })
    const snap = JSON.parse(decodeURIComponent(download.url.split(",")[1]))
    assert.equal(snap.source,source)
    assert.deepEqual(snap.rows,[
      {code:"C55159907",qty:5,amountCents:2361},
      {code:"C17702047",qty:70,amountCents:2056},
    ])
    assert.equal(snap.subtotalCents,4417)
    assert(!JSON.stringify(snap).includes("C12345"))
    if (process.env.TP_CART_SAMPLE) fs.writeFileSync(process.env.TP_CART_SAMPLE, JSON.stringify(snap))
    console.log("PASS Chromium extension, 2 selected products, crossed-out and unselected prices excluded")
    const summary = t=>cart.locator("#summary").evaluate((e,v)=>{e.textContent=v},t)
    await summary("已选中2种商品 应付金额：¥44.16")
    assert.match(await read(),/与结算栏不符/)
    await summary("已选中2种商品 应付金额：¥44.17 已用券")
    assert.match(await read(),/页面已显示抵扣/)
    await summary("已选中2种商品 应付金额：¥44.17")
    await cart.locator("li:nth-child(2)").nth(1).evaluate(e=>{e.textContent="C55159907"})
    assert.match(await read(),/有多行/)
    await cart.locator("li:nth-child(2)").nth(1).evaluate(e=>{e.textContent="C17702047"})
    await cart.locator('input[type=checkbox]').first().uncheck()
    await cart.locator('input[type=checkbox]').nth(1).uncheck()
    assert.match(await read(),/请在购物车勾选/)
    console.log("PASS mismatched total, used coupon, duplicate code and empty selection rejected")
  } finally {
    if (ctx) await ctx.close()
    assert.equal(path.dirname(temp), path.resolve(os.tmpdir()))
    assert(path.basename(temp).startsWith("tp-extension-"))
    fs.rmSync(temp,{recursive:true,force:true,maxRetries:5})
  }
}
run().catch(err=>{console.error(err); process.exitCode=1})
