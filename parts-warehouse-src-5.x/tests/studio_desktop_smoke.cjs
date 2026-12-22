// 由 studio_desktop_smoke.py --browser 在临时 Windows 用户目录启动。
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const assert = require("node:assert/strict")
const path = require("node:path")

async function run() {
  const b = await chromium.launch({headless:true,executablePath:process.env.TP_CHROMIUM || process.env.CHROME_BIN})
  try {
    const p = await b.newPage({viewport:{width:1376,height:900},locale:"zh-CN"})
    p.setDefaultTimeout(25000)
    const errors = []
    p.on("pageerror",e=>errors.push(e.message))
    const button = name => p.getByRole("button",{name,exact:true})
    const snap = async (name,width) => {
      await p.setViewportSize({width,height:900})
      await p.evaluate(()=>document.fonts.ready)
      await p.mouse.move(0,0)
      await p.waitForTimeout(240)
      assert.deepEqual(await p.evaluate(()=>[document.documentElement,...document.querySelectorAll(".modal,.preferences,.review-cost,.modal-actions,.review-list .line")]
        .filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>e.className)),[])
      if (process.env.TP_SCREENSHOTS) await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,name+"-"+width+".png")})
    }
    await p.goto("http://127.0.0.1:"+process.argv[2])
    const connected = p.waitForResponse(r=>r.url().endsWith("/api/studio/status"))
    await p.locator(".rail").getByRole("button",{name:"采购与收货"}).click()
    const status = await (await connected).json()
    const pill = p.getByRole("button",{name:new RegExp("PartsStudio · 已连接 · b"+process.argv[3])})
    await pill.waitFor()
    assert.equal(status.catalogMismatch,false)
    assert.equal(status.release.kind,"desktop")
    await pill.click()
    await button("测试连接").click()
    await p.locator(".studio-feedback").filter({hasText:"已连接"}).waitFor()
    await p.getByText(/最近历史报价/).waitFor()
    await snap("studio-status",1376)
    await snap("studio-status",390)
    await p.keyboard.press("Escape")
    await p.setViewportSize({width:1376,height:900})
    for (const [qty, planned, cents] of [[17,20,580],[101,110,2648]]) {
      if (qty!==17) await p.getByLabel("采购数量",{exact:true}).fill(String(qty))
      const review = p.waitForResponse(r=>r.url().endsWith("/api/studio/review"))
      await button("提交至 PartsStudio").click()
      const quote = await (await review).json()
      await button("返回修改").waitFor()
      assert.equal(quote.lines[0].planned,planned)
      if (process.argv[4]==="20261220.1") assert.equal(quote.quote.subtotalCents,cents)
      assert((await p.locator(".review-cost").innerText()).includes((quote.quote.subtotalCents/100).toFixed(2)))
      if (qty===17) {
        await snap("studio",1376)
        await snap("studio",390)
      }
      await button("返回修改").click()
      await p.setViewportSize({width:1376,height:900})
    }
    assert.deepEqual(errors,[])
    console.log("PASS installed PartsStudio browser, settings, two price tiers, cancel without project writes")
  } finally { await b.close() }
}
run().catch(e=>{console.error(e);process.exitCode=1})
