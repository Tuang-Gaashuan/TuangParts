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
  await p.locator(".voucher").filter({hasText:"满 ¥21 可用"}).getByText("标为已领").first().click()
  await btn("确认已领").click()
  await p.locator(".estimate-sheet .good").filter({hasText:"已计入"}).first().waitFor()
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
