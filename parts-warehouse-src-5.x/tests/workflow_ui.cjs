const assert = require("node:assert/strict")
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const path = require("node:path")

async function run() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_BIN})
  const page = await browser.newPage({viewport:{width:1366,height:768}, locale:"zh-CN"})
  page.setDefaultTimeout(8500)
  const dialog = page.getByRole("dialog")
  const button = (name, scope = page) => scope.getByRole("button",{name,exact:true})
  const file = dialog.getByLabel("智能配单文件")
  const sets = dialog.getByLabel("套数")
  const save = button("存为待收货单",dialog)
  const recheck = button("重新分析",dialog)
  const counts = {}, errors = []
  page.on("pageerror",error => errors.push(error.message))
  page.on("request",request => {
    const key = new URL(request.url()).pathname
    counts[key]=(counts[key]||0)+1
  })
  const csv = "MPN,LCSC,Qty,Refs,Assembly\nFRC0603F1002TS,C2906982,10,R1,Fit\nSkip,C12345,99,R2,DNP\n"
  const input = {name:"FOC-测试板-主板-"+"长文件名".repeat(11)+".csv",mimeType:"text/csv",buffer:Buffer.from(csv)}
  const analyze = async action => {
    const [response] = await Promise.all([page.waitForResponse("**/api/market/workflow/file"),action()])
    const result = await response.json()
    assert.ok(result.ok,result.error)
    await save.waitFor()
    return result.workflow
  }
  const capture = async (name, width, height) => {
    await page.setViewportSize({width,height})
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
    if(process.env.TP_SCREENSHOTS)
      await page.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"workflow-"+name+".png")})
    const overflow = await page.evaluate(() => [
      document.documentElement, ...document.querySelectorAll(".modal,.wf-body,.wf-source,.wf-foot,.coupon-draft,.purchase-page,.receipt-items")
    ].filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.scrollWidth,e.clientWidth]))
    assert.deepEqual(overflow,[],name+" horizontal overflow "+JSON.stringify(overflow))
    if(name.startsWith("rules")) {
      const rect = await button("应用并计算",dialog).boundingBox()
      assert.ok(rect.y >= 0 && rect.y + rect.height <= height, name+" apply button must be visible")
      if(width===352) {
        const close = await button("关闭",dialog).boundingBox()
        assert.ok(Math.abs(rect.y-close.y)<5, "keep all actions on one row")
      }
    }
  }
  async function stale() {
    await dialog.getByRole("alert").waitFor()
    for(const label of ["存为待收货单","导出分批立创表","分批提交至 PartsStudio"])
      assert.equal(await button(label,dialog).count(),0,label)
  }
  try {
    await page.route("**/api/market/read",r=>r.fulfill({json:{ok:true,relevant:0}}))
    await page.route("**/api/studio/status",r=>r.fulfill({json:{ok:true,connection:"isolated",projects:[]}}))
    await page.route("**/api/taobao/status",r=>r.fulfill({json:{ok:true}}))
    await page.goto("http://127.0.0.1:"+process.argv[2])
    await button("采购与收货",page.locator(".rail")).click()
    await button("收货入库").click()
    await button("上传 BOM 智能配单").click()
    await dialog.getByText("BOM 智能配单").waitFor()
    const dataTransfer = await page.evaluateHandle(text=>{
      const transfer = new DataTransfer()
      transfer.items.add(new File([text],"拖放.csv",{type:"text/csv"}))
      return transfer
    },csv)
    const drop = dialog.locator(".wf-body")
    await drop.dispatchEvent("dragover",{dataTransfer})
    const first = await analyze(()=>drop.dispatchEvent("drop",{dataTransfer}))
    assert.equal(first.sets,1)
    assert.equal(first.offlineCount,1)
    assert.equal(first.plans.balanced.batches[0].lines[0].requested,10)
    await dataTransfer.dispose()
    for(const n of ["0","1.5","1001",""]) {
      await sets.fill(n)
      await stale()
      assert.ok(await recheck.isDisabled())
    }
    await sets.fill("2")
    await stale()
    assert.equal(counts["/api/market/workflow/file"],1)
    await analyze(()=>recheck.click())
    await file.setInputFiles({...input,buffer:Buffer.from("invalid")})
    await stale()
    assert.match(await dialog.getByRole("alert").innerText(),/BOM|物料|解析|识别|型号/)
    await analyze(()=>file.setInputFiles(input))
    const apply = button("应用并计算",dialog)
    const undo = button("撤销修改",dialog)
    const fileRuns = () => counts["/api/market/workflow/file"]
    const baseline = fileRuns()
    const rules = ["试算未领券","学生认证券","品牌新人券","试算凑单"]
    for (const label of rules) await dialog.getByRole("checkbox",{name:label,exact:true}).check()
    await dialog.getByText(/已改 4 项/).waitFor()
    await capture("rules",1366,768)
    await capture("rules-352",352,760)
    await capture("rules-landscape",750,390)
    assert.equal(fileRuns(),baseline)
    assert.ok(await recheck.isDisabled())
    assert.equal(await save.count(),0)
    await undo.click()
    assert.equal(fileRuns(),baseline)
    for (const label of rules) assert.ok(!await dialog.getByRole("checkbox",{name:label,exact:true}).isChecked())
    await page.setViewportSize({width:1366,height:768})
    await sets.fill("3")
    await dialog.getByText("学生认证券",{exact:true}).click()
    assert.equal(fileRuns(),baseline)
    await sets.fill("0")
    assert.ok(await apply.isDisabled() && await recheck.isDisabled())
    await sets.fill("3")
    assert.ok(await apply.isEnabled() && await recheck.isDisabled())
    assert.equal(await save.count(),0)
    const grouped = await analyze(()=>apply.click())
    assert.ok(grouped.includeStudent && grouped.sets===3)
    assert.equal(fileRuns(),baseline+1)
    await dialog.getByText("学生认证券",{exact:true}).click()
    await sets.fill("2")
    const restored = await analyze(()=>apply.click())
    assert.ok(!restored.includeStudent && restored.sets===2)
    assert.equal(fileRuns(),baseline+2)
    console.log("PASS edits to sets and coupon flags in either order submit once, bad sets block apply, landscape actions visible")
    await dialog.getByText("品牌新人券",{exact:true}).click()
    await dialog.getByText("品牌新人券",{exact:true}).click()
    assert.equal(await apply.count(),0)
    assert.equal(fileRuns(),baseline+2)
    await page.route("**/api/market/workflow/file",r=>r.fulfill({json:{ok:false,error:"模拟超时"}}),{times:1})
    await dialog.getByText("学生认证券",{exact:true}).click()
    await dialog.getByText("品牌新人券",{exact:true}).click()
    assert.equal(fileRuns(),baseline+2)
    await apply.click()
    await stale()
    assert.match(await dialog.getByRole("alert").innerText(),/模拟超时/)
    assert.ok(await dialog.getByRole("checkbox",{name:"学生认证券"}).isChecked())
    assert.ok(await dialog.getByRole("checkbox",{name:"品牌新人券"}).isChecked())
    const second = await analyze(()=>apply.evaluate(el=>{el.click();el.click()}))
    assert.equal(fileRuns(),baseline+4)
    assert.equal(second.includeStudent,true)
    assert.equal(second.includeNewcomer,true)
    assert.equal(second.sets,2)
    assert.equal(second.plans.balanced.batches[0].lines[0].requested,20)
    assert.equal(second.plans.balanced.batches[0].lines[0].actual,100)
    console.log("PASS drop, DNP, invalid values, same name replacement, failed coupon rerun and retry")
    assert.equal(second.plans.balanced.couponCount,0)
    console.log("PASS four rule edits, undo and toggling back send zero requests, failure keeps draft, double submit triggers once")
    const toggleTrial = async () => {
      await dialog.getByText("试算未领券",{exact:true}).click()
      await apply.click()
    }
    const trial = await analyze(toggleTrial)
    assert.equal(trial.plans.balanced.discountCents,50)
    await dialog.getByText(/含 1 张未确认持有的券/).waitFor()
    await dialog.getByText(/满 ¥0.99 减 ¥0.50/).waitFor()
    await capture("public",1366,768)
    const held = await analyze(toggleTrial)
    assert.equal(held.plans.balanced.couponCount,0)
    console.log("PASS public coupon is opt-in and marked separately, decimal thresholds preserved")
    await page.route("**/api/market/workflow/file",async route=>{
      const response=await route.fetch(),result=await response.json()
      delete result.workflow.allowTopup
      delete result.workflow.plans.conservative.topups
      result.workflow.plans.conservative.batches[0].lines[0].extraQty=10
      await route.fulfill({response,json:result})
    },{times:1})
    await analyze(()=>recheck.click())
    const legacy=dialog.getByRole("checkbox",{name:/我已核对凑单加量/})
    assert.ok(await save.isDisabled() && await legacy.isEnabled())
    await legacy.check()
    assert.ok(await save.isEnabled())
    console.log("PASS legacy topup lines can be confirmed without an allowTopup flag")
    // 仅注入候选展示数据，确认后切方案或重算必须重新核对。
    await page.route("**/api/market/workflow/file",async r=>{
      const response = await r.fetch()
      const result = await response.json()
      result.workflow.plans.balanced.substitutions=[{
        fromCode:"C2906982",toCode:"C120000",fromModel:"电阻 A",toModel:"电阻 B",risk:"safe",
        reason:"测试同封装候选",fromCents:100,toCents:95,
      }]
      await r.fulfill({response,json:result})
    },{times:1})
    await analyze(()=>recheck.click())
    const acknowledgement = dialog.getByRole("checkbox",{name:/我已核对这 1 项/})
    assert.equal(await button("原始料号",dialog).getAttribute("aria-pressed"),"true")
    await button("同封装候选",dialog).click()
    assert.ok(await save.isDisabled())
    assert.ok(await button("导出分批立创表",dialog).isDisabled())
    assert.ok(await button("分批提交至 PartsStudio",dialog).isDisabled())
    await acknowledgement.check()
    assert.ok(await save.isEnabled())
    await button("原始料号",dialog).click()
    await button("同封装候选",dialog).click()
    assert.ok(await save.isDisabled())
    assert.ok(!await acknowledgement.isChecked())
    assert.equal(counts["/api/purchase/orders/save"],undefined)
    await analyze(()=>recheck.click())
    console.log("PASS substitute review is explicit and bound to the selected plan")
    await dialog.locator(".wf-lines summary").click()
    await capture("desktop",1366,768)
    await capture("landscape",750,390)
    await capture("narrow",352,760)
    const [exported] = await Promise.all([page.waitForResponse("**/api/market/workflow/file/export"),
      button("导出分批立创表",dialog).click()])
    const result = await exported.json()
    assert.ok(result.ok && result.count >= 2, result.error)
    await dialog.getByText(/已导出至/).waitFor({state:"attached"})
    await save.evaluate(el=>{el.click();el.click()})
    await dialog.waitFor({state:"hidden"})
    const field = page.getByLabel("本次实际入库",{exact:true})
    await field.waitFor()
    assert.equal(counts["/api/purchase/orders/save"],1)
    await capture("receipt-narrow",352,760)
    await button("按计划未收数填入").click()
    assert.equal(await field.inputValue(),"100")
    await field.fill("83")
    // 首次断在服务端收到请求前，第二次服务端已完成写入但回包丢失。
    // 两种情况都只能核对凭证，不能自动重新入库。
    let receiptPosts = 0, requestId
    await page.route("**/api/purchase/orders/receive", async route=>{
      const payload = route.request().postDataJSON()
      assert.equal(payload.items[0].received,0)
      if (++receiptPosts === 1) requestId = payload.request_id
      else {
        assert.equal(payload.request_id,requestId)
        const result = await route.fetch()
        assert.equal((await result.json()).ok,true)
      }
      await route.abort("connectionreset")
    })
    await button("确认实收入库").click()
    await button("确认实收入库",dialog).click()
    await page.getByText(/请核对已收数和保留的输入/).waitFor()
    assert.equal(await field.inputValue(),"83")
    assert.equal(counts["/api/purchase/orders/receive"],1)
    await button("确认实收入库").click()
    await button("确认实收入库",dialog).click()
    await page.waitForFunction(()=>document.querySelector('[aria-label="本次实际入库"]')?.value==="0")
    await page.waitForLoadState("networkidle")
    assert.equal(counts["/api/purchase/orders/receive"],2)
    await page.getByText("待收 17 件",{exact:true}).waitFor()
    await button("按计划未收数填入").click()
    assert.equal(await field.inputValue(),"17")
    await capture("partial",352,760)
    assert.deepEqual(errors,[])
    console.log("PASS Excel export, one save per click pair, 352px receipts, network loss before and after commit, 83 received once and 17 outstanding")
  } catch (error) {
    console.log(errors,await dialog.count()?await dialog.innerText():await page.locator(".purchase-page").innerText())
    throw error
  } finally { await browser.close() }
}
run().catch(e=>{console.error(e);process.exitCode=1})
