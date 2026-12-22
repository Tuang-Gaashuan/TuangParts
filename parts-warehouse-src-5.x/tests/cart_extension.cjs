// 仅在全新的临时 Chromium 配置中运行。所有网络请求均由本测试截获，不会访问商城。
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const fs = require("node:fs"), os = require("node:os"), path = require("node:path")
const assert = require("node:assert/strict")
const source = "https://cart.szlcsc.com/cart/display.html"
const wallet = "https://member.szlcsc.com/member/couponList.html"
const center = "https://www.szlcsc.com/huodong.html"
const voucher = (title, state, css = "") => '<section style="' + css + '"><b>￥10</b><span>满11元可用</span><p>' +
  title + '</p><button>' + state + '</button></section>'
const walletFixture = '<!doctype html><meta charset=utf-8><p>账号测试 13800000000</p>' +
  voucher("10元甲牌品牌商品券","去使用") + voucher("10元甲牌品牌商品券","去使用") +
  voucher("学生认证 | 10元富捷品牌商品券","已使用") +
  voucher("&lt;品牌新人&gt;10元沁恒品牌首单商品券","去使用") +
  voucher("&lt;商城新人&gt;10元甲牌品牌商品券","已领取") +
  voucher("&lt;兆星&gt;10元PLUS专属券","未使用") +
  voucher("10元勤本品牌指定类目商品券","去使用") +
  voucher("10元航顺品牌开发板商品券","去使用") +
  voucher("10元庚牌品牌商品券","已领取</button><em>：678人</em><button>") +
  voucher("10元乙牌品牌商品券","已领 669人") + voucher("10元丙牌品牌商品券","立即抢券") +
  voucher("10元丁牌品牌商品券","未使用","display:none") + voucher("10元戊牌品牌商品券","已领完") +
  voucher("10元己牌品牌商品券","已领取","opacity:0") + voucher("10元测试品牌商品券","已过期")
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
    const pages = new Map([[source,fixture],[wallet,walletFixture],[center,
      '<!doctype html><meta charset=utf-8>' + voucher("10元甲牌品牌商品券","已领") +
      voucher("10元乙牌品牌商品券","已领</button><em>669人</em><button>立即抢券")]])
    await ctx.route(/^https?:/, r => pages.has(r.request().url()) ?
      r.fulfill({status:200, contentType:"text/html; charset=utf-8",body:pages.get(r.request().url())}) : r.abort())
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
    for (const [page, expected] of [[wallet,7],[center,1]]) {
      await cart.goto(page)
      assert.match(await read(), new RegExp("本页识别到 " + expected + " 张品牌券"))
      const captured = await popup.evaluate(async () => {
        const [rec] = await chrome.downloads.search({limit:1,orderBy:["-startTime"]})
        return JSON.parse(decodeURIComponent(rec.url.split(",")[1]))
      })
      assert.equal(captured.source,page)
      assert.equal(captured.format,"tuangparts-coupons-v1")
      assert.deepEqual(captured.rows,[
        {name:"10元甲牌品牌商品券", amount:1000,threshold:1100,status:"held"},
        {name:"学生认证|10元富捷品牌商品券", amount:1000,threshold:1100,status:"used"},
        ...["<品牌新人>10元沁恒品牌首单商品券","<商城新人>10元甲牌品牌商品券","<兆星>10元PLUS专属券",
            "10元勤本品牌指定类目商品券","10元航顺品牌开发板商品券"].map(name=>({name,amount:1000,threshold:1100,status:"held"}))
      ].slice(0,expected))
      assert(!JSON.stringify(captured).includes("13800000000"))
      if (process.env.TP_WALLET_SAMPLE && page === wallet) fs.writeFileSync(process.env.TP_WALLET_SAMPLE,JSON.stringify(captured))
    }
    await cart.locator("section").first().evaluate(el => el.remove())
    assert.match(await read(), /没有可确认/)
    console.log("PASS personal coupons, activity counts, duplicate, used, hidden, expired and private text")
  } finally {
    if (ctx) await ctx.close()
    assert.equal(path.dirname(temp), path.resolve(os.tmpdir()))
    assert(path.basename(temp).startsWith("tp-extension-"))
    fs.rmSync(temp,{recursive:true,force:true,maxRetries:5})
  }
}
run().catch(err=>{console.error(err); process.exitCode=1})
