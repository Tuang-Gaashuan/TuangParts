const {chromium}=require(process.env.PLAYWRIGHT_MODULE)
const assert=require("node:assert/strict")
const base="http://127.0.0.1:"+process.argv[2]+"/"
;(async()=>{
 const b=await chromium.launch({executablePath:process.env.TP_CHROMIUM,headless:true})
 const p=await b.newPage({viewport:{width:1440,height:930},locale:"zh-CN"})
 const errs=[]
 p.on("pageerror",e=>errs.push(e.message))
 p.on("console",m=>{if(m.type()==="error")errs.push(m.text())})
 const btn=(s,ctx=p)=>ctx.getByRole("button",{name:s,exact:true}).first()
 p.setDefaultTimeout(9500)
 try{
  await p.addInitScript(()=>{
   window.__TP_DESKTOP__=true
   window.readCalls=0
   window.pywebview={api:{request:async(method,path,body,files,session)=>{
    if (path==="/api/market/cart"){
      window.readCalls++
      const snapshot = structuredClone(window.testSnapshot)
      if(window.readDelay)await new Promise(r=>setTimeout(r,window.readDelay))
      return snapshot??{ok:false,error:"未保存"}
    }
    if (files)throw Error("unexpected form")
    const headers=session?{"X-TP-Session":session}:{}
    if (body!==null)headers["Content-Type"]="application/json"
    return (await fetch(path,{method,headers,body:body===null?undefined:JSON.stringify(body)})).json()
   }}}
  })
  await p.goto(base)
  await p.locator(".metrics strong").first().waitFor()
  await btn("立创领券",p.locator(".rail")).click()
  await btn("核对商城折后价").waitFor()
  await p.locator(".voucher").filter({hasText:"满 ¥21 可用"}).getByText(/用券后低于 ¥9.90/).waitFor()
  await p.locator(".voucher").filter({hasText:"满 ¥21 可用"}).getByText("标为已领").first().click()
  await btn("确认已领").click()
  await p.locator(".estimate-sheet .good").filter({hasText:"已计入"}).first().waitFor()
  const vouchers=p.locator(".voucher")
  assert.match(await vouchers.first().innerText(),/已计入 ¥20.00/)
  assert.equal(await vouchers.first().locator(".value-stub strong").innerText(),"¥20")
  assert.match(await vouchers.first().locator(".deal-status").innerText(),/已领/)
  assert.equal(await vouchers.getByText("公开券",{exact:true}).count(),3)
  await vouchers.first().getByText(/即将到期/).waitFor()
  await vouchers.getByText("换券多省 ¥1.00").click()
  const detail=p.getByRole("dialog")
  await detail.getByText(/替换.*测试优惠1/).waitFor()
  await detail.getByText(/C17702047 × 70/).waitFor()
  await btn("关闭",detail).click()
  await vouchers.getByText("还差 ¥0.93").waitFor()
  await vouchers.getByText("同品牌已选更优或等额券").waitFor()
  await p.locator(".coupon-shortcuts button").filter({hasText:"48 小时内到期"}).click()
  assert.equal(await vouchers.count(),1)
  await btn("清除筛选").click()
  const checkRail=async (width,height,bottom)=>{
    await p.setViewportSize({width,height})
    const layout=await p.evaluate(async end=>{
      const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve))
      await frame()
      scrollTo({top:end?document.documentElement.scrollHeight:0,behavior:"instant"})
      await frame()
      await frame()
      const rect=s=>document.querySelector(s).getBoundingClientRect()
      const visible=el=>{
        const box=el.getBoundingClientRect()
        return el.contains(document.elementFromPoint(box.x+box.width/2,box.y+box.height/2))
      }
      const nav=rect(".nav-end"),sheet=rect(".estimate-sheet")
      return {gap:innerHeight-rect('.nav-end [aria-label="设置"]').bottom,
        footer:nav.bottom,rail:rect(".rail").bottom,hit:[...document.querySelectorAll(".nav-end button")].every(visible),
        sheetTop:sheet.top,sheetBottom:sheet.bottom,sheetHeight:sheet.height,bar:rect(".bar").bottom,
        total:visible(document.querySelector(".receipt-total")),scroll:scrollY}
    },bottom)
    assert.equal(layout.rail,height)
    assert.equal(layout.footer,height)
    assert(layout.hit&&layout.gap>=0&&layout.gap<=18,JSON.stringify(layout))
    if(bottom){
      assert(layout.sheetBottom<=height+1,JSON.stringify(layout))
      if(layout.sheetHeight+90<=height)assert(layout.total&&layout.sheetTop>=layout.bar,JSON.stringify(layout))
    }
    return layout
  }
  for(const [width,height] of [[1440,1415],[1440,900],[1366,720],[970,480]]){
    await checkRail(width,height,false)
    const end=await checkRail(width,height,true)
    if(height===480)assert(end.scroll>0)
  }
  const prices=p.locator(".receipt-breakdown summary")
  await prices.focus()
  await p.keyboard.press("Enter")
  await p.locator(".receipt-breakdown details[open]").waitFor()
  assert(await prices.evaluate(async el=>{
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
    const box=el.getBoundingClientRect()
    return document.activeElement===el && box.top>=document.querySelector(".bar").getBoundingClientRect().bottom && box.bottom<=innerHeight
  }),"price summary obscured by toolbar after expanding")
  await checkRail(970,480,true)
  await checkRail(1440,900,false)
  await prices.click()
  console.log("PASS fixed navigation, reachable footer and checkout summary across resize and scroll")
  for(const width of [1440,970,768,390,352]){
    await p.setViewportSize({width,height:900})
    await p.waitForTimeout(100)
    const overflow=await p.evaluate(()=>[document.documentElement,...document.querySelectorAll(".voucher,.market-page,.coupon-book,.coupon-impact,.deal-mid,.coupon-shortcuts,.deal-controls,.coupon-actions,.value-stub,.deal-source")]
      .filter(x=>x.scrollWidth>x.clientWidth+3).map(x=>x.className))
    assert.deepEqual(overflow,[],width+"px "+JSON.stringify(overflow))
    // 整页拼接会把固定导航留在首屏，截图按实际窗口尺寸生成。
    if(process.env.TP_SCREENSHOTS) await p.screenshot({path:process.env.TP_SCREENSHOTS+"/coupon-"+width+".png",animations:"disabled"})
  }
  await p.locator(".estimate-toggle").click()
  await btn("核对商城折后价").waitFor()
  await p.locator(".estimate-toggle").click()
  await p.setViewportSize({width:1440,height:930})
  console.log("PASS applied vs incremental savings, threshold gap, expiry filter and responsive coupon list")
  const send=(qty,amountCents,age=0,delay=0)=>p.evaluate(({qty,amountCents,age,delay})=>{
    window.testSnapshot={ok:true,source:"https://cart.szlcsc.com/cart/display.html",rows:[{code:"C17702047",qty,amountCents}],capturedAt:Date.now()-age,selectedCount:1,subtotalCents:amountCents}
    window.readDelay=delay
    window.dispatchEvent(new Event("focus"))
    document.dispatchEvent(new Event("visibilitychange"))
  },{qty,amountCents,age,delay})
  await send(70,1750)
  await btn("核对商城折后价").click()
  const modal=p.getByRole("dialog")
  const val=p.getByLabel("C17702047 折后券前小计")
  await val.waitFor()
  await send(70,1999,30000)
  await p.waitForTimeout(740)
  assert.equal(await val.inputValue(),"")
  await send(70,2056)
  await modal.getByText(/未满门槛.*0.44/).waitFor()
  assert.equal(await val.inputValue(),"20.56")
  assert.equal(await p.evaluate(()=>window.readCalls),2)
  await btn("按新数量复核").click()
  await modal.getByText(/C17702047 × 80/).waitFor()
  await send(80,2303)
  await modal.getByText(/较原单券后/).waitFor()
  assert.equal(await modal.locator(".checkout-pay b").innerText(),"¥3.03")
  await btn("返回原单").click()
  assert.equal(await modal.locator(".checkout-pay b").innerText(),"¥20.56")
  await send(70,2112,0,700)
  await p.waitForFunction(()=>window.readCalls>=4)
  await val.fill("18.30")
  await p.waitForTimeout(850)
  assert.equal(await val.inputValue(),"18.30")
  await send(70,2122)
  await p.waitForTimeout(700)
  assert.equal(await val.inputValue(),"18.30")
  assert.equal(await p.evaluate(()=>window.readCalls),4)
  await btn("读取购物车").click()
  await modal.locator(".checkout-pay b").filter({hasText:"¥1.22"}).waitFor()
  await btn("完成").click()
  await send(70,1800)
  await p.waitForTimeout(700)
  assert.equal(await p.evaluate(()=>window.readCalls),5)
  assert(!errs.length,errs.join("\n"))
  console.log("PASS focus + visibility dedup, old file ignored, fresh recompute, proposed 80, original unchanged, edits during and after read protected, explicit read, closed modal does not read")
 }catch(e){
  console.log(errs,(await p.locator("body").innerText()).slice(-830))
  throw e
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
