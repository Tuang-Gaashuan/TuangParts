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
async function desktopWallet(page) {
  const script = fs.readFileSync(path.join(folder, "wallet.js"), "utf8")
  const inspect = (next = null) => page.evaluate("(() => {const tuangDesktopRead = " +
    JSON.stringify({next}) + ";return (\n" + script + "\n)})()")
  assert.equal(await inspect(), undefined, "桌面窗口不自动扫描公开领券中心")
  await page.goto(wallet)
  const result = await inspect()
  assert.equal(result.state, "ready")
  assert.equal(result.snapshot.rows.length, 7)
  assert(!JSON.stringify(result).includes("13800000000"))
  const html = content => page.evaluate(value => { document.body.innerHTML = value }, content)
  await html('<p>暂无可用优惠券</p><div aria-busy="true">加载中</div>')
  assert.equal((await inspect()).state, "waiting")
  await html('<p>暂无可用优惠券</p>')
  assert.equal((await inspect()).state, "empty")
  await html('<p>网络异常</p>' + voucher("10元陌生品牌商品券", "立即领取"))
  assert.equal((await inspect()).state, "waiting")
  await html('<div class="login-init-card">扫码登录</div>')
  assert.equal((await inspect()).state, "login")
  const one = voucher("10元甲牌品牌商品券", "去使用")
  const blocked = voucher("10元甲牌品牌商品券", "已领取</button><b>：88人</b><button>去使用") +
    voucher("学生认证</p><p>10元乙牌品牌商品券", "去使用") +
    voucher("10元丙牌品牌商品券","已使用</button><button>未使用") +
    voucher("10元丁牌品牌商品券", "去使用</button><b>不可使用</b><button>") +
    voucher("10元戊牌品牌商品券", "去使用").replace("￥10","￥9")
  await html(blocked)
  assert.equal((await inspect()).snapshot, undefined)
  await html(one + '<article class="coupon-item">￥8 满10元使用 邮费券 <a>立即使用</a></article>')
  const some = await inspect()
  assert.equal(some.snapshot.rows.length, 1)
  assert.equal(some.skipped, 1)
  const btn = '<button onclick="window.changed=true">下一页</button>'
  const pager = s => '<nav class="pagination"><b aria-current="page">1</b>' + s + '</nav>'
  for (const part of [btn, pager(btn+btn), pager(btn.replace("button ", "button disabled ")),
            pager(btn.replace("下一页", "去领取")), pager('<a href="https://example.org/">下一页</a>'),
            pager('<form>' + btn + '</form>'), pager('<a href="/member/order.html">下一页</a>')]) {
    await html(one + part)
    const r = await inspect()
    assert.notEqual(r.next, "more")
    assert(!(await inspect(r.stamp)).advanced)
    assert(!await page.evaluate(() => window.changed))
  }
  await html(one + pager(btn))
  const r = await inspect()
  assert.equal(r.next, "more")
  assert.equal(r.page, 1)
  assert(!await page.evaluate(() => window.changed))
  await html(voucher("10元乙牌品牌商品券", "去使用") + pager(btn))
  assert(!(await inspect(r.stamp)).advanced, "页面已改变时不能点下一页")
  assert((await inspect((await inspect()).stamp)).advanced)
  assert(await page.evaluate(() => window.changed))
  const memberCard = name => '<li class="lc-coupon-item-wrap"><div class="lc-member-coupon-item">' +
    '<div>￥10 满11可用</div><ul><li>名称：10元' + name + '</li><li>有效期：2026.12.01-2026.12.31</li>' +
    '<li>使用范围 &gt;</li></ul><div><button>立即使用</button></div></div></li>'
  const memberList = '<ul>' + ["甲牌品牌商品券","通用商品券","普通运费券","乙牌品牌工业品券"].map(memberCard).join("") + '</ul>'
  const ant = '<ul class="ant-pagination lc-member-custom-page"><li class="ant-pagination-item-active">2</li>' +
    '<li class="ant-pagination-jump-next"><a>•••</a></li><li class="ant-pagination-next">' +
    '<button class="ant-pagination-item-link"><svg width="10" height="10"></svg></button></li></ul>'
  await html(memberList + ant + voucher("10元推荐品牌商品券","去使用"))
  const official = await inspect()
  assert.equal(official.page, 2)
  assert.equal(official.next, "more")
  assert.deepEqual(official.snapshot.rows,[{name:"10元甲牌品牌商品券", amount:1000,threshold:1100,status:"held"}])
  assert.deepEqual(official.other,{shipping:1, industrial:1, product:1})
  assert.equal(official.skipped,0)
  await html(memberList + ant.replace('ant-pagination-next"', 'ant-pagination-next ant-pagination-disabled"'))
  assert.equal((await inspect()).next, "end")
  console.log("PASS member layout, separate shipping and industrial, next arrow only, disabled last page")
  console.log("PASS desktop read, explicit empty, partial, safe pagination, changed page and origin checks")
}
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
    const latestDownload = () => popup.evaluate(async () => {
      const [rec] = await chrome.downloads.search({limit:1, orderBy:["-startTime"]})
      return JSON.parse(decodeURIComponent(rec.url.split(",")[1]))
    })
    // 多页合并暂存：先确保第 1 页和第 2 页默认打开仍只保存当前页，点合并按钮后才去重合并输出
    const memberCard = (name, state = "去使用") => '<li class="lc-coupon-item-wrap"><div class="lc-member-coupon-item">' +
      '<div>￥10 满11可用</div><ul><li>名称：' + name + '</li></ul><div><button>' + state + '</button></div></div></li>'
    const pagerHtml = (page, more) => '<nav class="pagination"><b aria-current="page">' + page + '</b>' +
      (more ? '<button>下一页</button>' : '<button disabled>下一页</button>') + '</nav>'
    await cart.goto(wallet)
    await cart.evaluate(html => { document.body.innerHTML = html },
      '<ul>' + memberCard("10元甲牌品牌商品券") + memberCard("10元乙牌品牌商品券") + memberCard("10元普通运费券") + '</ul>' + pagerHtml(1, true))
    const p1Text = await read()
    assert.match(p1Text, /本页识别到 2 张品牌券/)
    assert.match(p1Text, /已领 2 张 · 已用 0 张/)
    assert.match(p1Text, /已忽略 运费券 1 张/)
    assert.equal(await popup.locator("#stash-add").innerText(), "累计本页并合并保存")
    assert.equal(await popup.locator("#stash-clear").isVisible(), false)
    await popup.locator("#stash-add").click()
    await popup.waitForFunction(() => document.querySelector("#message")?.innerText.includes("已合并 1 页"))
    assert.match(await popup.locator("#message").innerText(), /已合并 1 页 · 共 2 张品牌券/)
    assert.equal(await popup.locator("#stash-clear").isVisible(), true)
    // 切换第 2 页（含 1 张与第 1 页重复的甲牌券 + 1 张新丙牌券 + 1 张已用丁牌券）
    await cart.evaluate(html => { document.body.innerHTML = html },
      '<ul>' + memberCard("10元甲牌品牌商品券") + memberCard("10元丙牌品牌商品券") + memberCard("10元丁牌品牌商品券", "已使用") + '</ul>' + pagerHtml(2, false))
    const p2Text = await read()
    assert.match(p2Text, /本页识别到 3 张品牌券/)
    assert.match(p2Text, /已领 2 张 · 已用 1 张/)
    assert.deepEqual((await latestDownload()).rows.length, 3, "默认打开弹窗只下载当前页，不自动混入旧暂存")
    assert.equal(await popup.locator("#stash-add").innerText(), "合并本页到暂存（已有 1 页）")
    await popup.locator("#stash-add").click()
    await popup.waitForFunction(() => document.querySelector("#message")?.innerText.includes("已合并 2 页"))
    assert.match(await popup.locator("#message").innerText(), /已合并 2 页 · 共 4 张品牌券/)
    const merged = await latestDownload()
    assert.equal(merged.format, "tuangparts-coupons-v1")
    assert.equal(merged.source, wallet)
    assert.deepEqual(merged.rows, [
      {name:"10元甲牌品牌商品券", amount:1000, threshold:1100, status:"held"},
      {name:"10元乙牌品牌商品券", amount:1000, threshold:1100, status:"held"},
      {name:"10元丙牌品牌商品券", amount:1000, threshold:1100, status:"held"},
      {name:"10元丁牌品牌商品券", amount:1000, threshold:1100, status:"used"},
    ])
    await popup.locator("#stash-clear").click()
    assert.equal(await popup.locator("#stash-clear").isVisible(), false)
    assert.equal(await popup.locator("#stash-add").innerText(), "累计本页并合并保存")
    assert.equal(await popup.evaluate(() => localStorage.getItem("tuangparts-wallet-stash-v1")), null)
    console.log("PASS multi-page merge stash, dedup, single-page default and clear")
    await cart.goto(center)
    await desktopWallet(cart)
  } finally {
    if (ctx) await ctx.close()
    assert.equal(path.dirname(temp), path.resolve(os.tmpdir()))
    assert(path.basename(temp).startsWith("tp-extension-"))
    fs.rmSync(temp,{recursive:true,force:true,maxRetries:5})
  }
}
run().catch(err=>{console.error(err); process.exitCode=1})
