const assert = require("node:assert/strict")
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")

async function run() {
  const [port, workbook] = process.argv.slice(2)
  const browser = await chromium.launch({headless:true, executablePath:process.env.TP_CHROMIUM || process.env.CHROME_BIN})
  const p = await browser.newPage({viewport:{width:1440, height:940}, locale:"zh-CN"})
  p.setDefaultTimeout(7000)
  const errors = [], reads = [], exports = []
  p.on("pageerror", e => errors.push(e.message))
  const btn = (name, from = p) => from.getByRole("button", {name, exact:true})
  const nav = name => btn(name, p.locator(".rail")).click()
  const tab = name => btn(name, p.locator(".tabbar")).click()
  const view = p.locator(".purchase-review")
  const search = view.getByLabel("筛选采购表明细")
  const active = view.getByLabel("拟用券 102")
  const read = "**/api/market/sheets"
  const save = "**/api/market/sheets/export"
  p.on("request", r => {
    if (r.url().endsWith("/api/market/sheets")) reads.push(r.url())
    if (r.url().endsWith("/api/market/sheets/export")) exports.push(r.url())
  })

  // 让响应在用户切页后到达。导出只模拟响应，不访问磁盘或打开文件。
  async function delayed(path, action, leave) {
    let release
    const hold = new Promise(resolve => { release = resolve })
    await p.route(path, async route => {
      await hold
      if (path === save) await route.fulfill({json:{ok:true, path:"模拟导出.xlsx"}})
      else await route.continue()
    }, {times:1})
    const done = p.waitForResponse(path)
    await Promise.all([p.waitForRequest(path), action()])
    await leave()
    await view.waitFor({state:"hidden"})
    release()
    await (await done).finished()
    await p.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  }

  try {
    await p.goto("http://127.0.0.1:" + Number(port))
    await nav("采购与收货")
    await tab("采购表复核")
    await delayed(read, () => view.getByLabel("采购表文件").setInputFiles(workbook), () => nav("品牌库"))
    await nav("采购与收货")
    await active.waitFor()
    assert.equal(reads.length, 1)
    await search.fill("XB02")
    await active.click()
    await nav("品牌库")
    await nav("采购与收货")
    assert.equal(reads.length,1)
    assert(!await active.isChecked())
    assert(await btn("导出本批数量 · 02 接口").isDisabled())
    await delayed(read, () => btn("应用并计算").click(), () => nav("出入账本"))
    await nav("采购与收货")
    await view.locator(".coupon-plan[aria-busy=false]").waitFor()
    assert.equal(await search.inputValue(), "XB02")
    assert.equal(await view.locator(".sheet-lines tbody tr").count(), 1)
    assert(!await active.isChecked())
    assert.equal(reads.length, 2)
    console.log("PASS workbook and recalculation finish once across deactivation, preserving filters and coupon draft")

    for (const [leave, back] of [
      [() => nav("品牌库"), () => nav("采购与收货")],
      [() => tab("收货入库"), () => tab("采购表复核")],
    ]) {
      await btn("导出本批数量 · 02 接口").click()
      await delayed(save, () => btn("保存拟购量").click(), leave)
      assert.equal(await p.locator(".toast").filter({hasText:"模拟导出.xlsx"}).count(), 0,
        "离开复核后不应自动打开文件或弹出路径")
      await back()
      await view.locator(".batch-output").getByText("已保存 1 行", {exact:true}).waitFor()
      assert.equal(await search.inputValue(), "XB02")
      assert.equal(reads.length, 2)
    }
    assert.equal(exports.length, 2)
    assert.deepEqual(errors, [])
    console.log("PASS delayed export remains visible on return without opening a file from an inactive page or tab")
  } finally {
    await browser.close()
  }
}

run().catch(e => { console.error(e); process.exitCode = 1 })
