const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const assert = require("node:assert/strict")
const path = require("node:path")

async function run() {
  const base = "http://127.0.0.1:" + Number(process.argv[2])
  const browser = await chromium.launch({headless:true, executablePath:process.env.TP_CHROMIUM || process.env.CHROME_BIN})
  const page = await browser.newPage({locale:"zh-CN", viewport:{width:1440,height:900}})
  page.setDefaultTimeout(8500)
  const errors = []
  page.on("pageerror", err => errors.push(err.message))
  await page.route(/^https?:\/\//, route => {
    if (new URL(route.request().url()).origin === base) return route.continue()
    errors.push("意外访问外部地址")
    return route.abort()
  })
  const button = (name, root = page) => root.getByRole("button", {name, exact:true})
  const nav = name => button(name, page.locator(".rail")).click()
  const settle = async () => {
    await page.waitForTimeout(300)
    await page.waitForLoadState("networkidle")
  }
  const total = amount => page.locator(".receipt-total b").getByText(amount, {exact:true}).waitFor()
  const stats = () => page.evaluate(() => ({...window.counts}))
  const market = () => nav("立创领券")
  const leave = () => nav("工作台")
  const search = page.getByLabel("查找品牌券")
  const status = page.locator(".market-page .page-title [role=status]")
  const dialog = page.getByRole("dialog")
  const checkFit = async name => {
    const overflow = await page.evaluate(() => [document.documentElement,
      ...document.querySelectorAll(".modal,.wallet,.wallet-tools,.wallet-items label,.market-page")].filter(
      el => el.scrollWidth > el.clientWidth + 3).map(el => el.className))
    assert.deepEqual(overflow, [])
    if (process.env.TP_SCREENSHOTS) await page.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"market-cache-"+name+".png")})
  }
  try {
    await page.addInitScript(() => {
      window.__TP_DESKTOP__ = true
      const counts = window.counts = {reads:0,prices:0,progress:0,auto:0,writes:0}
      // 针对真实的 2 秒定时器计数，同时发现「隐藏后虽然没请求，定时器仍自我唤醒」。
      const later = window.setTimeout
      window.ticks = 0
      window.setTimeout = (fn, ms, ...args) => ms === 2000 ? later(() => {
        window.ticks++
        fn(...args)
      }, ms) : later(fn, ms, ...args)
      window.pywebview = {api:{request:async (method,path,body) => {
        if (path === "/api/market/read" && !body.summary) {
          counts.reads++
          if (window.holdRead) {
            window.holdRead = false
            await new Promise(resolve => { window.releaseRead = resolve })
          }
        }
        if (path === "/api/market/estimate") counts.prices++
        if (path === "/api/market/wallet/apply") counts.writes++
        if (path === "/api/market/desktop") {
          if (body.action === "wallet-state") return {ok:true,remembered:true,automatic:true}
          if (body.action === "wallet-auto") {
            counts.auto++
            return new Promise(resolve => { window.finishAuto = resolve })
          }
          if (body.action === "wallet-progress") {
            counts.progress++
            return {ok:true,running:true,pages:counts.progress,totalPages:61,matched:12*counts.progress}
          }
          if (body.action === "wallet-stop") {
            if (window.stopFails) return {ok:false,error:"稍后重试"}
            window.finishAuto({ok:true,cancelled:true})
            return {ok:true,stopped:true}
          }
          return {ok:false,error:"未模拟的桌面动作"}
        }
        const init = body == null ? {method} : {method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}
        return (await fetch(path,init)).json()
      }}}
    })
    await page.goto(base)
    await page.locator(".metrics").waitFor()
    await market()
    await total("¥10.00")
    await search.fill("甲牌")
    await button("下一页").click()
    await page.getByText("2 / 2 页").waitFor()
    await status.filter({hasText:"已读 1/61 页"}).waitFor()
    await leave()
    const inactive = await stats()
    const ticks = await page.evaluate(() => window.ticks)
    await page.waitForTimeout(2250)
    assert.deepEqual(await stats(), inactive)
    const hiddenTicks = await page.evaluate(() => window.ticks) - ticks
    await market()
    await total("¥10.00")
    await settle()
    const active = await stats()
    console.log("REVISIT", JSON.stringify({before:inactive,after:active,hiddenTicks,filter:await search.inputValue()}))
    assert.equal(active.reads, 1)
    assert.equal(active.prices, 1)
    assert.equal(active.auto, 1)
    assert.equal(hiddenTicks, 0, "失活后仍有进度轮询定时器")
    assert.equal(await search.inputValue(), "甲牌")
    await page.getByText("2 / 2 页").waitFor()
    await status.filter({hasText:/已读 [2-9]\/61 页/}).waitFor()
    await page.evaluate(() => { window.stopFails = true })
    await button("停止", status).click()
    await status.filter({hasText:"停止失败"}).waitFor()
    await page.evaluate(() => { window.stopFails = false })
    await button("停止", status).click()
    await status.filter({hasText:"已停止检查"}).waitFor()
    console.log("PASS inactive progress timer stopped, resumed once, stop failure retry, unchanged quote and filters")

    await nav("采购与收货")
    await page.getByLabel("采购数量",{exact:true}).first().fill("12")
    await market()
    await total("¥12.00")
    await settle()
    const changed = await stats()
    assert.equal(changed.reads, 2)
    assert.equal(changed.prices, 2)
    assert.equal(changed.auto, 1)
    await page.evaluate(() => { window.holdRead = true })
    await button("刷新活动").click()
    await page.waitForFunction(() => !!window.releaseRead)
    await leave()
    await page.evaluate(() => window.releaseRead())
    await settle()
    assert.equal((await stats()).prices, 2, "延迟读取完成后，失活页不得发起试算")
    await market()
    await page.locator(".coupon-book[aria-busy=false]").waitFor()
    await total("¥12.00")
    await settle()
    assert.equal((await stats()).reads, 4)
    assert.equal((await stats()).prices, 3)
    console.log("PASS changed cart reloads once, late read cannot quote on inactive page, reactivation recovers")

    await page.reload()
    await page.locator(".metrics").waitFor()
    await market()
    await page.waitForFunction(() => !!window.finishAuto)
    await page.evaluate(() => {
      const rows = Array.from({length:621}, (_,i) => ({
        key:"test"+i,name:"示例券"+i,brand:"甲牌",id:String(i),threshold:1000,amount:500,
        condition:i>=520 && i<610 ? "学生认证" : "",current:i<610?"public":"held",status:"held",selected:true
      }))
      window.finishAuto({ok:true,rows,snapshot:{source:"website",capturedAt:Date.now()},scan:{
        pages:61,totalPages:61,other:{shipping:12},missing:[{name:"待复核示例券",amount:123,threshold:500}]
      }})
    })
    await button("核对变化",status).click()
    await button("确认同步 520 张",dialog).waitFor()
    await dialog.getByText(/11 张与本机一致/).click()
    await dialog.getByText("示例券620",{exact:false}).waitFor()
    await dialog.getByText(/1 张已领券本次未见/).click()
    await dialog.getByText("待复核示例券",{exact:false}).waitFor()
    await dialog.getByText(/需确认资格/).first().click()
    await dialog.getByRole("checkbox").first().check()
    await button("确认同步 521 张",dialog).waitFor()
    await button("清空选择",dialog).click()
    await button("恢复建议",dialog).click()
    await button("确认同步 520 张",dialog).waitFor()
    await dialog.getByLabel("按勾选状态筛选").selectOption("unselected")
    await dialog.getByText(/筛出 90 张/).waitFor()
    await checkFit("wallet")
    await page.setViewportSize({width:360,height:620})
    await checkFit("narrow")
    await button("关闭",dialog).click()
    assert.equal((await stats()).writes,0)
    assert.deepEqual(errors,[])
    console.log("PASS 621 synthetic coupons, opt-in, missing, unchanged, filter/restore and narrow layout")
  } finally { await browser.close() }
}
run().catch(error => {console.error(error);process.exitCode=1})
