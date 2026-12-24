const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright")
const assert=require("node:assert/strict")
const path=require("node:path")

async function run(){
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN})
  const page=await browser.newPage({viewport:{width:1376,height:900},locale:"zh-CN"})
  page.setDefaultTimeout(6500)
  const errors=[]
  page.on("pageerror",e=>errors.push(e.message))
  const click=name=>page.getByRole("button",{name,exact:true}).click()
  const dialog=page.getByRole("dialog")
  const open=()=>page.locator(".sub-trigger").click()
  const boxes=dialog.getByRole("checkbox")
  const shot=async name=>{
    if(process.env.TP_SCREENSHOTS)await page.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"bom-sub-"+name+".png"),scale:"css"})
  }
  try{
    await page.goto("http://127.0.0.1:"+Number(process.argv[2])+"/")
    await page.locator(".metrics").waitFor()
    await page.locator(".rail").getByRole("button",{name:"核料出库",exact:true}).click()
    await click("＋ 手动添加")
    for(const [name,value] of [["型号 / 数值","10kΩ"],["品牌","国巨"],["封装","0603"],["单板用量","7"],
                               ["规格参数","±1% 1/8W"],["立创 C 编码","C12345"]]){
      await dialog.getByLabel(name).fill(value)
    }
    await click("确定")
    await page.getByText("核对替代料 · 2 项").waitFor()
    await shot("row")
    await open()
    assert.equal(await boxes.count(),2)
    assert(!(await dialog.innerText()).includes("C99999"))
    assert(await dialog.getByText("确认替代",{exact:true}).isDisabled())
    await boxes.first().check()
    await dialog.getByText(/仍缺 1 件/).waitFor()
    await page.keyboard.press("Escape")
    await dialog.waitFor({state:"hidden"})
    assert.equal(await page.locator('[data-caption="缺口"]').innerText(),"5")
    await open()
    assert(!(await boxes.first().isChecked()))
    await boxes.first().check()
    await boxes.last().check()
    for(const [width,height] of [[1376,820],[900,820],[390,820],[352,820],[844,390],[320,568]]){
      await page.setViewportSize({width,height})
      await page.waitForTimeout(220)
      if(width===1376||width===390)await shot(width)
      assert(await page.evaluate(()=>[document.documentElement,...document.querySelectorAll(".modal,.sub-body,.sub-list,.sub-option,.project-sheet")]
        .every(n=>n.scrollWidth<=n.clientWidth+2)), "horizontal overflow at "+width)
      assert(await dialog.evaluate(n=>n.scrollHeight<=n.clientHeight+1 &&
        n.querySelector(".modal-actions").getBoundingClientRect().bottom<=innerHeight), "clipped confirm at "+width)
    }
    await click("确认替代")
    await page.getByText("全部齐料").waitFor()
    await page.getByText("替代已配 5 件 · 核对").waitFor()
    assert.equal(await page.locator('[data-caption="缺口"]').innerText(),"0")
    assert((await page.locator('[data-caption="需求"]').innerText()).includes("C12345"))
    await open()
    await boxes.first().uncheck()
    await boxes.last().uncheck()
    await click("移除替代")
    await page.getByText("核对替代料 · 2 项").waitFor()
    assert.equal(await page.locator('[data-caption="缺口"]').innerText(),"5")
    await page.setViewportSize({width:1280,height:820})
    await page.getByLabel("项目名称").fill("核料示例")
    await click("保存项目")
    await page.getByRole("button",{name:"更新项目",exact:true}).waitFor()
    await page.locator(".rail").getByRole("button",{name:"备料助手",exact:true}).click()
    await page.locator(".local-alt").click()
    await dialog.getByText(/核对替代料/).waitFor()
    assert.equal(await boxes.count(),2)
    assert(!(await boxes.first().isChecked()))
    assert.deepEqual(errors,[])
    console.log("PASS BOM review, cancel, multi-slot confirmation, removal, assistant and responsive layout")
  }catch(e){
    console.error(errors,await page.locator("body").innerText())
    await shot("error")
    throw e
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
