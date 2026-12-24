const assert = require("node:assert/strict")
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const path = require("node:path")

async function run() {
  const [port, first, second] = process.argv.slice(2)
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN})
  const p = await browser.newPage({viewport:{width:1376,height:820},locale:"zh-CN"})
  p.setDefaultTimeout(6700)
  const failures = [], counters = {}
  p.on("pageerror",e=>failures.push(e.message))
  p.on("request",r=>{
    const key = new URL(r.url()).pathname.slice(5)
    if (/^(purchase|studio|taobao)\//.test(key)) counters[key]=(counters[key]||0)+1
  })
  const btn = (name,where=p) => where.getByRole("button",{name,exact:true})
  const nav = name => btn(name,p.locator(".rail")).click()
  const ready = () => p.waitForLoadState("networkidle")
  const field = name => p.getByLabel(name,{exact:true})
  const qty = field("本次实际入库"), bin = field("收货库位"), order = field("选择待收货单")
  const dialog = p.getByRole("dialog")
  const shot = async name => {
    assert(await p.evaluate(()=>[document.documentElement, ...document.querySelectorAll(".purchase-page,.table-wrap:has(.receipt-items)")]
      .every(e=>e.scrollWidth<=e.clientWidth+2)),name+" 溢出")
    if(process.env.TP_SCREENSHOTS)await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"purchase-"+name+".png")})
  }
  try {
    await p.route("**/api/market/read",r=>r.fulfill({json:{ok:true,relevant:0}}))
    await p.route("**/api/studio/status",r=>r.fulfill({json:{ok:true,connection:"test",projects:[]}}))
    await p.route("**/api/taobao/status",r=>r.fulfill({json:{ok:true}}))
    await p.goto("http://127.0.0.1:"+port)
    await nav("采购与收货")
    await ready()
    await p.locator(".tabbar").getByRole("button",{name:/收货入库/}).click()
    await order.selectOption(second)
    await qty.fill("7")
    await bin.fill("箱 B-02")
    await nav("工作台")
    await nav("采购与收货")
    await ready()
    console.log("RETURN",JSON.stringify(counters),await qty.inputValue(),await bin.inputValue())
    assert.equal(await qty.inputValue(),"7")
    assert.equal(await bin.inputValue(),"箱 B-02")
    assert.equal(counters["purchase/orders"],1)
    await order.selectOption(first)
    await qty.fill("2")
    await order.selectOption(second)
    await Promise.all([p.waitForResponse("**/api/purchase/orders"),
      btn("刷新",p.locator(".purchase-page")).click()])
    await ready()
    assert.equal(await qty.inputValue(),"7")
    assert.equal(await bin.inputValue(),"箱 B-02")
    await shot("orders")
    await p.setViewportSize({width:352,height:760})
    await shot("orders-narrow")
    await p.getByText("超计划 2 件",{exact:true}).waitFor()
    await btn("确认实收入库").click()
    assert.match(await dialog.innerText(),/2 件超出计划未收数/)
    await btn("取消",dialog).click()
    assert.equal(counters["purchase/orders/receive"],undefined)
    await btn("确认实收入库").click()
    const [response] = await Promise.all([
      p.waitForResponse("**/api/purchase/orders/receive"),
      btn("确认实收入库",dialog).click(),
    ])
    const saved = await response.json()
    assert.equal(saved.ok,true,saved.error)
    await p.waitForFunction(()=>document.querySelector('[aria-label="本次实际入库"]')?.value==="0")
    await ready()
    assert.equal(counters["purchase/orders/receive"],1)
    assert.equal(await qty.inputValue(),"0")
    assert.ok(await btn("按计划未收数填入").isDisabled())
    await order.selectOption(first)
    assert.equal(await qty.inputValue(),"2")
    console.log("PASS draft per order, refresh, cancellation, one confirmed receipt above plan, 352px")

    await p.setViewportSize({width:1376,height:820})
    await p.locator(".tabbar").getByRole("button",{name:/采购清单/}).click()
    let release
    const gate = new Promise(res=>{ release=res })
    await p.route("**/api/studio/review",async r=>{
      await gate
      await r.fulfill({json:{ok:true,lines:[],distinct:1,blocked:true}})
    })
    const review=btn("提交至 PartsStudio")
    await Promise.all([p.waitForRequest("**/api/studio/review"),review.evaluate(el=>{el.click();el.click()})])
    await nav("工作台")
    release()
    await ready()
    assert.equal(await dialog.count(),0)
    assert.equal(counters["studio/review"],1)
    assert.equal(counters["studio/stage"],undefined)
    await nav("采购与收货")
    await ready()
    assert.equal(await dialog.count(),0)
    assert.equal(counters["studio/status"],1)
    assert.equal(counters["taobao/status"],1)
    console.log("PASS one review on double click, no off-page modal, no extra status requests")

    const backlog = {}
    for (const action of ["studio/review","taobao/search"]) {
      const pending = new Promise(resolve=>{backlog[action]=resolve})
      await p.route("**/api/"+action,async r=>{
        await pending
        await r.fulfill({json:{ok:true,lines:[],distinct:1,blocked:true,items:[]}})
      },{times:1})
      const trigger=action==="studio/review" ? review : btn("淘宝比价")
      await Promise.all([p.waitForRequest("**/api/"+action), trigger.click()])
      await btn("采购表复核").click()
      await p.locator(".tabbar").getByRole("button",{name:/采购清单/}).click()
      await p.waitForFunction(()=>!document.querySelector(".purchase-page .cart-table button").disabled)
      assert(await review.isEnabled(),"切换后采购仍被旧操作锁定")
      backlog[action]()
      await ready()
      assert.equal(await dialog.count(),0,"上次查询结果在切回后重现")
    }
    assert.equal(counters["studio/stage"],undefined)
    assert.deepEqual(failures,[])
    console.log("PASS slow review and comparison after switching subtabs, controls unlocked")
  } finally { await browser.close() }
}
run().catch(e=>{console.error(e);process.exitCode=1})
