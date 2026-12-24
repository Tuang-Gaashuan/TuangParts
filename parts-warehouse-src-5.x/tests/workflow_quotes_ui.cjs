// 由 workflow_quotes_ui.py 提供临时仓、合成目录、商城报价和两张券。
const assert = require("node:assert/strict")
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")

const cart = "/api/market/workflow"
const file = cart + "/file"
const quotes = cart + "/quotes"
const lookup = cart + "/lookup"
const button = (scope, name) => scope.getByRole("button", {name, exact:typeof name === "string"})
const checkbox = (scope, name) => scope.getByRole("checkbox", {name, exact:typeof name === "string"})

function csv(start, count) {
  const rows = Array.from({length:count}, (_, i) => ["TEST"+(start+i), "C"+(start+i), i+1].join(","))
  return bom(rows)
}

function bom(rows) {
  return {name:"artificial.csv", mimeType:"text/csv", buffer:Buffer.from(["MPN,LCSC,Qty", ...rows].join("\n"))}
}

async function run() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_BIN})
  const page = await browser.newPage({locale:"zh-CN", viewport:{width:1280, height:820}})
  page.setDefaultTimeout(9000)
  const dialog = page.getByRole("dialog")
  const click = name => button(dialog, name).click()
  const upload = data => dialog.getByLabel("智能配单文件").setInputFiles(data)
  const batches = [], writes = [], errors = []
  let fileRuns = 0, cartRuns = 0
  page.on("pageerror", error => errors.push(error.message))
  page.on("request", request => {
    if (request.method() !== "POST") return
    const path = new URL(request.url()).pathname
    if (path === quotes) batches.push(request.postDataJSON())
    if (path === file) fileRuns++
    if (path === cart) cartRuns++
    if (["/api/cart", "/api/purchase/orders/save", "/api/studio/stage-batches",
      cart + "/export", file + "/export"].includes(path)) writes.push(path)
  })

  async function response(path, action) {
    const [res] = await Promise.all([page.waitForResponse("**"+path), action()])
    const data = await res.json()
    assert.ok(data.ok, path+" "+data.error)
    return data
  }
  async function analyze(path, action) {
    const {workflow} = await response(path, action)
    await page.waitForFunction(() => document.querySelector(".wf-controls button:enabled"))
    return workflow
  }
  // 暂扣一个在途请求。等用户动作完成才送到本地服务，避免定时延迟和机器性能影响结果。
  async function holdBatch(action) {
    let release
    const gate = new Promise(resolve => {release = resolve})
    await page.route("**"+quotes, async route => {
      await gate
      await route.continue()
    }, {times:1})
    await Promise.all([page.waitForRequest("**"+quotes), action()])
    return () => response(quotes, release)
  }
  async function checkWrites(enabled) {
    for (const name of ["采纳到采购清单", "存为待收货单", /提交.*至 PartsStudio/, "导出分批立创表"]) {
      assert.equal(await button(dialog, name).isEnabled(), enabled, String(name))
    }
  }

  async function batchRecovery() {
    await click("上传 BOM 文件")
    const initial = await analyze(file, () => upload(csv(70000, 23)))
    assert.equal(initial.quoteRequests.length, 23)
    assert.equal(batches.length, 0)
    const release = await holdBatch(() => click(/联网核价/))
    await click("停止查询")
    await dialog.getByText("本批完成后停止").waitFor()
    const stopped = await analyze(file, release)
    await dialog.getByText(/已停止，已查 10 \/ 23/).waitFor()
    assert.equal(stopped.cachedCount, 10)
    assert.deepEqual(stopped.quoteRequests, initial.quoteRequests.slice(10))
    assert.equal(batches.length, 1)

    await page.route("**"+quotes, route => route.fulfill({json:{ok:false, error:"模拟报价中断"}}), {times:1})
    const failed = await analyze(file, () => click(/联网核价/))
    await dialog.getByText(/模拟报价中断/).waitFor()
    assert.equal(failed.liveCount, 10)
    assert.deepEqual(failed.quoteRequests, stopped.quoteRequests)
    const done = await analyze(file, () => click(/联网核价/))
    assert.equal(done.liveCount, 23)
    assert.deepEqual(done.quoteRequests, [])
    assert.deepEqual(batches.map(b => b.items.length), [10, 10, 10, 3])
    assert.deepEqual(batches[1], batches[2])
    // 核价边界只带目录标识、编码和数量。失败重试不再发送已入缓存的 10 项。
    for (const [batch, first] of [[batches[0], 0], [batches[2], 10], [batches[3], 20]]) {
      assert.deepEqual(batch, {quoteSource:initial.quoteSource,
        items:initial.quoteRequests.slice(first, first+10).map(({code,qty}) => ({code,qty}))})
    }
    assert.equal(done.plans.conservative.catalogLineCount, 0)
    await dialog.getByText(/PartsStudio 可提交 0 \/ 23 项/).waitFor()
    assert.equal(await button(dialog, /提交.*至 PartsStudio/).count(), 0)
    console.log("PASS 10/23 stopped, retry preserves cache, 10+3 resumed, no catalog staging for live-only parts")
  }

  async function closeDuringQuote() {
    const next = await analyze(file, () => upload(csv(72000, 11)))
    assert.equal(next.cachedCount, 0)
    const runs = fileRuns, count = batches.length
    const release = await holdBatch(() => click(/联网核价/))
    await click("关闭")
    await dialog.waitFor({state:"hidden"})
    const fresh = await analyze(cart, () => button(page, "智能配单").click())
    assert.equal(fresh.version, 7)
    await release()
    await page.waitForLoadState("networkidle")
    assert.equal(fileRuns, runs)
    assert.equal(batches.length, count+1)
    assert.equal(await button(dialog, /当前采购清单/).getAttribute("aria-pressed"), "true")
    await button(dialog, /联网核价.*1 项/).waitFor()
    console.log("PASS late file quote cannot start another batch or overwrite reopened cart")
  }

  async function chooseCode() {
    const wf = await analyze(cart, () => click(/联网核价/))
    assert.equal(wf.liveCount, 1)
    const input = dialog.getByLabel("第 4 行立创编码")
    await input.fill("C8402")
    await response(lookup, () => click("核实编码"))
    await dialog.getByText(/AMP7781-A.*不一致/).waitFor()
    assert.equal(await button(dialog, /确认使用/).count(), 0)
    const result = await response(lookup, () => click("按型号联网查找"))
    assert.deepEqual(result.suggestions.map(row => row.code), ["C8401"])
    const choose = () => analyze(cart, () => click("确认使用 C8401"))
    const confirmed = await choose()
    assert.deepEqual(confirmed.codeChoices, [{line:4, model:"AMP7781", code:"C8401"}])
    assert.equal(confirmed.plans.conservative.lineCount, 4)
    const undone = await analyze(cart, () => click("撤销补码"))
    assert.deepEqual(undone.codeChoices, [])
    assert.equal(undone.external[0].line, 4)
    await input.fill("c8401")
    assert.equal(await button(dialog, "确认使用 C8401").count(), 0)
    await response(lookup, () => click("核实编码"))
    assert.deepEqual((await choose()).codeChoices, confirmed.codeChoices)
    console.log("PASS suffix mismatch rejected, exact model resolved, undo and manual code recheck")
  }

  async function reviewTopups() {
    const runs=cartRuns, online=batches.length
    const apply=()=>analyze(cart,()=>click("应用并计算"))
    const previous=await dialog.locator(".wf-sums").innerText()
    for(const label of ["试算未领券","试算凑单","学生认证券","品牌新人券"]) await checkbox(dialog,label).check()
    await page.waitForLoadState("networkidle")
    assert.equal(cartRuns,runs)
    assert.equal(await dialog.locator(".wf-sums").innerText(),previous)
    assert.equal(await button(dialog,"导出分批立创表").count(),0)
    assert.ok(await button(dialog,"撤销补码").isDisabled())
    assert.ok(await button(dialog,"更新已有报价").isDisabled())
    const active=await apply()
    assert.equal(cartRuns,runs+1)
    assert.equal(batches.length,online)
    assert.ok(active.includeStudent && active.includeNewcomer && active.includePublic)
    assert.equal(active.allowTopup, true)
    const topups = dialog.getByRole("region", {name:"凑单加量"})
    const item = topups.locator(".wf-topup").filter({hasText:"TestSwitch"})
    const text = await item.innerText()
    for (const expected of ["需求 91", "不凑单 100", "实购 150", "多买 50 件", "加购成本 ¥0.62",
      "净省 ¥0.38", "未领试算", "仍需额外支付 ¥0.62"]) assert.ok(text.includes(expected), expected)
    const extra = checkbox(dialog, /我已核对凑单加量/)
    const sub = checkbox(dialog, /我已核对这 1 项替代料/)
    await checkWrites(false)
    await extra.check()
    await checkWrites(true)
    await click("同封装候选")
    assert.ok(!await extra.isChecked())
    await sub.check()
    await checkWrites(false)
    await extra.check()
    await checkWrites(true)
    await sub.uncheck()
    await checkWrites(false)

    // 排除多张券时只更新草稿。整批撤销不触发请求，也不会丢失上次核对。
    const other=topups.locator(".wf-topup").filter({hasText:"TestSocket"})
    await button(item,"排除凑单").click()
    await button(other,"排除凑单").click()
    assert.equal(await topups.getByText("待排除",{exact:true}).count(),2)
    assert.equal(cartRuns,runs+1)
    await button(other,"撤销排除").click()
    await click("撤销修改")
    assert.equal(cartRuns,runs+1)
    assert.ok(await extra.isChecked() && await extra.isEnabled())
    await click("排除小额凑单")
    assert.equal(await topups.getByText("待排除",{exact:true}).count(),2)
    await click("撤销修改")
    assert.equal(cartRuns,runs+1)
    // 复算失败保留已核方案和选择，重试只发一次请求。
    await page.route("**"+cart, r => r.fulfill({json:{ok:false, error:"模拟复算失败"}}), {times:1})
    await button(item, "排除凑单").click()
    await click("应用并计算")
    await dialog.getByRole("alert").filter({hasText:"模拟复算失败"}).waitFor()
    assert.ok(await extra.isChecked() && await extra.isDisabled())
    assert.equal(await topups.locator(".wf-topup").count(), 2)
    const excluded = await apply()
    assert.deepEqual(excluded.excludedTopupCoupons, ["451"])
    assert.deepEqual(excluded.plans.balanced.topups.map(group => group.couponId), ["452"])
    assert.equal(excluded.codeChoices[0].code, "C8401")
    assert.ok(!await extra.isChecked())
    await click("恢复凑单")
    await click("撤销恢复")
    assert.equal(await button(dialog,"应用并计算").count(),0)
    await click("恢复凑单")
    const restored = await apply()
    assert.deepEqual(restored.excludedTopupCoupons, [])
    assert.equal(restored.plans.balanced.topups.length, 2)
    assert.equal(cartRuns,runs+4)
    assert.equal(batches.length,online)
    console.log("PASS cart four flags in one request, multiple exclusions, no online calls, undo and retry")
    await page.setViewportSize({width:352, height:760})
    assert.equal(await topups.evaluate(el => el.scrollWidth > el.clientWidth + 2), false)
    await page.setViewportSize({width:1280, height:820})
    const original = await analyze(cart, () => click("排除替换"))
    assert.deepEqual(original.excludedSubstitutions, ["C8300"])
    assert.equal(original.plans.balanced.substitutions.length, 0)
    assert.equal(await sub.count(), 0)
    await checkWrites(false)
    await extra.check()
    await checkWrites(true)
    await analyze(cart, () => click("恢复候选"))
    assert.ok(!await sub.isChecked() && !await extra.isChecked())
    await checkWrites(false)
    console.log("PASS two-coupon quote, per-coupon opt-out/restore, 352px width, independent top-up and substitute consent")
  }

  async function resetSource() {
    await button(dialog.locator(".wf-topup").filter({hasText:"TestSwitch"}), "排除凑单").click()
    const initial=cartRuns
    await click("上传 BOM 文件")
    const switched = await analyze(file, () => upload(bom(["TEST70000,C70000,1", "SW-901,C8100,91"])))
    assert.equal(switched.cachedCount, 1)
    assert.equal(switched.allowTopup, false)
    assert.deepEqual(switched.excludedTopupCoupons, [])
    assert.deepEqual(switched.codeChoices, [])
    // 文件通过 FormData 传选项。最后一张凑单券被排除后，仍须可恢复，且恢复前无需确认加量。
    assert.equal(cartRuns,initial)
    assert.ok(!switched.includePublic && !switched.includeStudent && !switched.includeNewcomer)
    const before=fileRuns
    await checkbox(dialog, "试算未领券").check()
    await checkbox(dialog, "试算凑单").check()
    await analyze(file, () => click("应用并计算"))
    await click("排除凑单")
    assert.equal(fileRuns,before+1)
    const skipped = await analyze(file, () => click("应用并计算"))
    assert.deepEqual(skipped.excludedTopupCoupons, ["451"])
    assert.deepEqual(skipped.plans.conservative.topups, [])
    assert.ok(await button(dialog, "恢复凑单").isVisible())
    assert.ok(await button(dialog, "导出分批立创表").isEnabled())
    assert.equal(await checkbox(dialog, /我已核对凑单加量/).count(), 0)
    await checkbox(dialog,"试算凑单").uncheck()
    const off=await analyze(file,()=>click("应用并计算"))
    assert.deepEqual(off.excludedTopupCoupons,["451"])
    await checkbox(dialog,"试算凑单").check()
    await click("恢复凑单")
    assert.equal(fileRuns,before+3)
    const on=await analyze(file,()=>click("应用并计算"))
    assert.deepEqual(on.excludedTopupCoupons,[])
    assert.equal(on.plans.conservative.topups.length,1)
    assert.equal(fileRuns,before+4)
    const back = await analyze(cart, () => click(/当前采购清单/))
    assert.equal(back.allowTopup, false)
    assert.deepEqual(back.codeChoices, [])
    assert.deepEqual(back.excludedTopupCoupons, [])
    assert.equal(await button(dialog, "原始料号").getAttribute("aria-pressed"), "true")
    console.log("PASS changing source clears selections but reuses cached quotes")
    const start=cartRuns,online=batches.length
    await page.route("**"+cart,async route=>{
      const response=await route.fetch(),result=await response.json()
      // 即使扩展候选价格更低，快捷试算也只能展示同封装候选。
      result.workflow.plans.aggressive.payCents=1
      await route.fulfill({response,json:result})
    },{times:1})
    const trial=await analyze(cart,()=>button(dialog,"一键省钱试算").evaluate(el=>{el.click();el.click()}))
    assert(trial.includePublic && trial.allowTopup && !trial.includeStudent && !trial.includeNewcomer)
    assert.equal(await button(dialog,"同封装候选").getAttribute("aria-pressed"),"true")
    assert.ok(await button(dialog,"导出分批立创表").isDisabled())
    await click("原始料号")
    await click("一键省钱试算")
    assert.equal(await button(dialog,"同封装候选").getAttribute("aria-pressed"),"true")
    assert.equal(cartRuns,start+1)
    assert.equal(batches.length,online)
    console.log("PASS shortcut groups public and topup once, no inferred qualifications, no automatic footprint changes")
  }

  try {
    const origin = "http://127.0.0.1:"+process.argv[2]
    await page.route("**/*", r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort())
    await page.route("**/api/market/read", r => r.fulfill({json:{ok:true, relevant:0}}))
    await page.route("**/api/studio/status", r => r.fulfill({json:{ok:true, connection:"quotes-ui", projects:[]}}))
    await page.route("**/api/taobao/status", r => r.fulfill({json:{ok:true}}))
    await page.goto(origin)
    await button(page.locator(".rail"), "采购与收货").click()
    await button(page, /PartsStudio · 已连接/).waitFor()
    await analyze(cart, () => button(page, "智能配单").click())
    await batchRecovery()
    await closeDuringQuote()
    await chooseCode()
    await reviewTopups()
    await resetSource()
    assert.deepEqual(errors, [])
    assert.deepEqual(writes, [])
  } catch (error) {
    console.error(errors, (await page.locator("body").innerText()).slice(-2100))
    throw error
  } finally {
    await browser.close()
  }
}

run().catch(error => { console.error(error); process.exitCode = 1 })
