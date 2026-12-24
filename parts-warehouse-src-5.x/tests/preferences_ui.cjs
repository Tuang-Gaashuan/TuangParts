const assert = require("node:assert/strict")
const path = require("node:path")
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright")

async function run() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_BIN})
  const p = await browser.newPage({locale:"zh-CN", viewport:{width:1376,height:880}})
  const errors = []
  const base = "http://127.0.0.1:" + Number(process.argv[2])
  const read = async () => (await (await p.request.get(base + "/api/settings")).json()).settings
  const button = (name, root=p) => root.getByRole("button", {name,exact:true})
  const nav = p.locator(".preference-nav")
  const category = name => button(name,nav).click()
  const press = key => p.keyboard.press(key)
  const apply = async () => {
    await button("保存外观").click()
    await p.getByText("已应用",{exact:true}).waitFor()
  }
  const snapshot = async label => {
    await p.mouse.move(0,0)
    await p.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
    const layout = await p.evaluate(() => {
      const issues = []
      for (const el of document.querySelectorAll(".modal,.preferences,.preference-header,.preference-content,.preference-nav,.preference-scroll,.preference-footer")) {
        if (!el.getClientRects().length) continue
        if (el.scrollWidth > el.clientWidth + 1) issues.push(el.className + " overflows " + (el.scrollWidth-el.clientWidth))
        if (el.matches(".modal,.preference-content,.preferences") && el.scrollHeight > el.clientHeight + 1)
          issues.push(el.className + " nested scrollbar")
        if (el.matches(".preference-footer") && el.getBoundingClientRect().bottom > innerHeight)
          issues.push("footer clipped")
      }
      return issues
    })
    assert.deepEqual(layout, [], label)
    if (process.env.TP_SCREENSHOTS) {
      await p.waitForTimeout(165)
      await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"settings-"+label+".png")})
    }
  }
  const image = {name:"preview.png",mimeType:"image/png",
    buffer:Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64")}
  const selectImage = () => p.locator(".appearance-options input[type=file]").setInputFiles(image)
  let uploads=0, scans=0, tests=0, failNext=false
  p.setDefaultTimeout(5500)
  p.on("pageerror", e => errors.push(e.message))
  try {
    await p.route("**/api/market/read", r => r.fulfill({json:{ok:true,relevant:0}}))
    await p.route("**/api/settings/background", r => { uploads++; return r.continue() })
    await p.route("**/api/settings", r => {
      if (failNext && r.request().method()==="POST") {
        failNext=false
        return r.fulfill({json:{ok:false,error:"模拟保存失败"}})
      }
      return r.continue()
    })
    await p.route("**/api/settings/ai/ollama-models", r => {
      scans++
      return r.fulfill({json:{ok:true, running:true, models:[{name:"local-one"}]}})
    })
    await p.route("**/api/settings/ai/test", r => {
      tests++
      return r.fulfill({json:tests===1 ? {ok:false,error:"模拟断开"} : {ok:true,reply:"已恢复"}})
    })
    await p.goto(base)
    await p.locator("body[data-theme=dark] .shelf-table").waitFor()
    await press("Control+,")
    await category("数据路径")
    await snapshot("path-dark")
    await press("ArrowDown")
    assert.equal(await nav.locator("[aria-current]").textContent(),"数据管理")
    assert.equal(await p.locator("details.cleanup[open]").count(),0)
    await p.locator(".cleanup summary").click()
    await button("清空库存").click()
    await button("取消").click()
    assert.equal((await (await p.request.get(base+"/api/data/stat")).json()).kinds,2)
    await category("外观")
    await snapshot("appearance-dark")
    await button("浅色").click()
    await button("纸白 · 松绿").click()
    await snapshot("appearance-light")
    await selectImage()
    await p.locator("body.has-bg .preference-thumbnail").waitFor()
    await category("数据管理")
    assert.equal(await p.locator("body.has-bg").count(),0)
    await category("外观")
    assert.equal(await p.locator("body.has-bg").count(),1)
    await press("Escape")
    assert.equal(await p.locator("body.has-bg").count(),0)
    assert.equal(uploads,0)
    assert.equal((await read()).theme,"dark")
    console.log("PASS keyboard categories, cleanup cancellation, theme preview close and tab restore")

    await press("Control+,")
    await category("外观")
    await selectImage()
    failNext=true
    await button("保存外观").click()
    await p.getByText("模拟保存失败",{exact:true}).waitFor()
    assert.equal((await read()).background,"")
    await apply()
    assert.equal(uploads,1)
    const first=(await read()).background
    assert(first.endsWith("preview.png"))
    await selectImage()
    await apply()
    assert.notEqual((await read()).background,first)
    assert.equal(uploads,2)
    await button("移除图片").click()
    await apply()
    assert.equal((await read()).background,"")
    console.log("PASS deferred image save, retry with one upload, same-name replacement and removal")

    await category("AI 设置")
    const address=p.locator("#aiUrl")
    await address.fill("https://example.invalid/v1")
    await p.locator("#aiProvider").selectOption("ollama")
    assert.equal(await address.inputValue(),"http://localhost:11434/v1")
    assert.equal(scans,0)
    await p.locator("#aiProvider").selectOption("online")
    assert.equal(await address.inputValue(),"https://example.invalid/v1")
    await p.locator("#aiProvider").selectOption("ollama")
    await button("保存并测试").click()
    await p.getByText(/模拟断开/).waitFor()
    await p.getByText("检测到 1 个本地模型").waitFor()
    assert.equal(scans,1)
    await button("保存并测试").click()
    await p.getByText(/已恢复/).waitFor()
    assert.equal(tests,2)
    assert.equal((await read()).ai.provider,"ollama")
    console.log("PASS separate online and local drafts, saved address scan and connection retry")

    await category("外观")
    await p.locator("#pref-size").focus()
    await press("End")
    assert.equal(await p.locator("#pref-size").inputValue(),"130")
    for (const [width,height] of [[1376,880],[768,768],[390,824],[320,568],[844,390]]) {
      await p.setViewportSize({width,height})
      for (const [id,name] of [["path","数据路径"],["data","数据管理"],["ai","AI 设置"],["look","外观"]]) {
        await category(name)
        await snapshot(id+"-"+width)
      }
    }
    await button("撤销预览").click()
    assert.equal(await p.locator("#pref-size").inputValue(),"100")
    assert.deepEqual(errors,[])
    console.log("PASS settings layout at desktop, narrow and landscape widths, 130% font preview")

    // 用程序自带请求接口的替身模拟桌面版。禁止启动实际服务、选择真实路径或接触项目库。
    await p.setViewportSize({width:1376,height:880})
    await p.addInitScript(() => {
      const installed = {
        home:"C:\\Users\\Demo\\AppData\\Local\\Programs\\PartsStudio",
        dataDir:"C:\\Users\\Demo\\AppData\\Local\\PartsStudio\\data",
        source:"installed", release:{kind:"desktop", version:"2.7.0-beta.1", build:121, date:"2026-12-16"}
      }
      const portable = {
        home:"D:\\Demo\\Portable\\PartsStudio",
        dataDir:"D:\\Demo\\Portable\\PartsStudio\\data",
        source:"hint",release:{kind:"portable",version:"2.6.0-beta.3", build:74}
      }
      const desktop = window.fixture = {target:"",starts:0,connects:0,scans:0,reads:0,available:false}
      const status = () => ({
        ok:true, ...(desktop.target===portable.home ? portable : installed),
        catalog:{parts:123456,brands:25}, projects:[{id:"a",name:"示例项目",items:4}],
        connection:desktop.target||"auto",lastQuote:"2026-12-05",catalogMismatch:true
      })
      window.__TP_DESKTOP__ = true
      window.pywebview = {api:{
        choose_dir:async () => portable.home,
        request:async (method,url,body) => {
          if (url==="/api/studio/discover") {
            desktop.scans++
            if (desktop.scans===1) return {ok:false,error:"未能读取安装信息"}
            return {ok:true,candidates:[installed,portable],automatic:installed}
          }
          if (url==="/api/studio/status") {
            desktop.reads++
            return desktop.available ? status() : {ok:false,error:"工作台暂时无响应"}
          }
          if (url==="/api/studio/connect") {
            desktop.connects++
            if (desktop.connects===1) return {ok:false,error:"连接未成功，仍使用原目录"}
            desktop.target = body.path
            desktop.available = true
            return status()
          }
          if (url.startsWith("/api/studio/")) throw new Error("测试不应访问真实工作台")
          if (url.startsWith("/api/update")) return {ok:false,error:"离线示例"}
          if (url==="/api/market/desktop") {
            if (body.action==="studio-window") desktop.starts++
            return {ok:true}
          }
          if (url==="/api/taobao/status") return {ok:true,clientRunning:false}
          const headers = body===null ? {} : {"Content-Type":"application/json"}
          const data = await (await fetch(url,{method,headers,body:body===null ? undefined : JSON.stringify(body)})).json()
          if (url==="/api/settings") data.settings.studio_dir = desktop.target
          return data
        }
      }}
    })
    await p.reload()
    await button("采购与收货",p.locator(".rail")).click()
    await button("设置连接").click()
    await p.getByText("未能读取安装信息",{exact:true}).waitFor()
    await button("重新检测").click()
    const pathInput = p.locator("#studio-home")
    await p.locator(".preference-section h4").filter({hasText:"安装版"}).waitFor()
    await snapshot("studio-dark")
    await button("测试连接").click()
    await p.locator(".preferences [role=alert]").filter({hasText:"工作台暂时无响应"}).waitFor()
    // 同目录重试恢复后，采购页不应继续显示原错误或重新发起一次请求。
    await p.evaluate(() => { window.fixture.available = true })
    const beforeRecovery = await p.evaluate(() => window.fixture.reads)
    await button("测试连接").click()
    await p.locator(".preferences [role=status]").filter({hasText:"已连接"}).waitFor()
    await press("Escape")
    const link = p.locator(".purchase-page button[title='工作台连接设置']")
    await p.locator(".preferences").waitFor({state:"hidden"})
    assert.match(await link.innerText(), /PartsStudio · 已连接 · b121/)
    assert.equal(await p.locator(".purchase-page").getByText("设置连接",{exact:true}).count(),0)
    assert.equal(await p.evaluate(() => window.fixture.reads), beforeRecovery+1)
    await link.click()
    await p.locator(".preference-section h4").filter({hasText:"安装版"}).waitFor()
    console.log("PASS same-directory reconnect immediately updates purchase without another status request")
    await button("浏览").click()
    assert.match(await pathInput.inputValue(), /Portable/)
    await press("Escape")
    await button("取消").click()
    assert.match(await pathInput.inputValue(), /Portable/)
    await button("连接并保存").click()
    await button("取消").click()
    assert.equal(await p.evaluate(() => window.fixture.connects), 0)
    await button("连接并保存").click()
    await button("连接并保存",p.locator(".modal-mask:not([inert])")).click()
    await p.getByText("连接未成功，仍使用原目录",{exact:true}).waitFor()
    assert.equal(await p.evaluate(() => window.fixture.target),"")
    assert.match(await link.textContent(), /PartsStudio · 已连接 · b121/)
    for (const width of [768,390,320]) {
      await p.setViewportSize({width,height:824})
      await snapshot("studio-retry-"+width)
    }
    await button("连接并保存").click()
    await button("连接并保存",p.locator(".modal-mask:not([inert])")).click()
    await p.locator(".preferences [role=status]").filter({hasText:"已连接"}).waitFor()
    await snapshot("studio-portable")
    await button("自动查找").click()
    await button("连接并保存").click()
    await button("连接并保存",p.locator(".modal-mask:not([inert])")).click()
    await button("打开工作台").click()
    assert.equal(await p.evaluate(() => window.fixture.starts),1)
    assert.equal(await p.evaluate(() => window.fixture.target),"")
    await p.setViewportSize({width:1376,height:880})
    await snapshot("studio-connected")
    await press("Escape")
    await p.locator(".purchase-page").getByText(/PartsStudio · 已连接 · b121/).waitFor()
    await p.getByText("查看版本",{exact:true}).waitFor()
    assert.equal(await p.evaluate(() => window.fixture.reads), beforeRecovery+1)
    assert.deepEqual(errors,[])
    console.log("PASS mock desktop PartsStudio discovery retry, cancel, switch, auto path, narrow and purchase refresh")

    await p.setViewportSize({width:1280,height:720})
    await button("＋ 添加一行").click()
    await p.locator('.cart-table tr:last-child [aria-label="采购型号"]:focus').waitFor()
    assert.match(await p.locator("#studio-submit-hint").innerText(), /1 行需核对立创 C 编码/)
    assert(await button("提交至 PartsStudio").isDisabled())
    assert(await p.evaluate(() => {
      const box = selector => document.querySelector(selector).getBoundingClientRect()
      const table = document.querySelector(".table-wrap:has(.cart-table)")
      return table.scrollHeight <= table.clientHeight + 1 &&
        box(".cart-overview").top >= box(".bar").bottom - 1 &&
        box(".cart-table th").top >= box(".cart-overview").bottom - 1 &&
        box(".cart-table :focus").top >= box(".cart-table th").bottom &&
        box(".cart-table :focus").bottom <= innerHeight
    }),"long cart should only scroll the page with its heading and current field visible")
    await snapshot("cart-long")
    await p.setViewportSize({width:944,height:770})
    await p.waitForFunction(() => {
      const field = document.querySelector('.cart-table [aria-label="采购型号"]')
      return getComputedStyle(field.closest("tr")).display === "grid" &&
        getComputedStyle(field).borderTopColor !== "rgba(0, 0, 0, 0)"
    })
    await p.setViewportSize({width:1280,height:720})
    await p.locator(".cart-table .iconbtn").last().click()
    await button("撤销移除").waitFor()
    console.log("PASS long purchase sheet, pinned progress, focus and editable card styling")

    const size = (width,height) => p.setViewportSize({width,height})
    const dialog = p.getByRole("dialog")
    const verifyDialog = async label => {
      await snapshot(label)
      assert(await dialog.evaluate(n => {
        const rect = n.getBoundingClientRect()
        const footer = n.querySelector(".modal-actions").getBoundingClientRect()
        return n.scrollHeight <= n.clientHeight + 1 && footer.bottom <= rect.bottom &&
          footer.bottom <= innerHeight && footer.top >= 0
      }), "inaccessible modal actions " + label)
    }
    await button("入库",p.locator(".rail")).click()
    await button("＋ 手动录入").click()
    await p.locator(".smart-pick").first().click()
    const list = p.locator(".chooser-options")
    await list.getByRole("option").first().waitFor()
    await size(844,390)
    await verifyDialog("category-landscape")
    await size(320,320)
    await verifyDialog("category-short")
    await list.evaluate(n => n.scrollTop = n.scrollHeight)
    await list.getByRole("option").nth(50).waitFor()
    const height = await dialog.evaluate(n => n.clientHeight)
    await p.getByLabel("搜索分类或型号").fill("无结果测试xyz")
    await list.getByText(/未找到匹配项/).waitFor()
    assert.equal(await dialog.evaluate(n => n.clientHeight),height)
    await press("Escape")
    await size(1280,720)
    await button("核料出库",p.locator(".rail")).click()
    await button("＋ 手动添加").click()
    await dialog.getByLabel("型号 / 数值").fill("10kΩ")
    for (const [width,height] of [[1280,720],[320,568],[844,390],[320,320]]) {
      await size(width,height)
      await verifyDialog("bom-"+width+"-"+height)
    }
    await press("Escape")
    assert.deepEqual(errors,[])
    console.log("PASS category keyboard search, incremental options, stable empty state and BOM form actions")
  } finally { await browser.close() }
}
run().catch(e => {console.error(e);process.exitCode=1})
