const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright")
const assert=require("node:assert/strict")
const fs=require("node:fs")
const path=require("node:path")
const url="http://127.0.0.1:"+Number(process.argv[2])+"/"
const filename="coupons-v1.json"
const regular={name:"20元华轩阳电子品牌商品券",threshold:2100,amount:2000,status:"held"}
const student={name:"21元华轩阳电子学生认证券",threshold:2200,amount:2100,status:"held"}
const card=(rows,age=0)=>Buffer.from(JSON.stringify({
  format:"tuangparts-coupons-v1",source:"https://member.szlcsc.com/member/couponList.html",
  capturedAt:Date.now()-age,rows
}))

async function run(){
 const b=await chromium.launch({headless:true,executablePath:process.env.TP_CHROMIUM||process.env.CHROME_BIN})
 const p=await b.newPage({viewport:{width:1440,height:900},locale:"zh-CN"})
 p.setDefaultTimeout(8000)
 const errors=[],writes=[]
 p.on("pageerror",e=>errors.push(e.message))
 p.on("request",req=>{if(req.url().endsWith("/api/market/wallet/apply"))writes.push(req.postDataJSON())})
 const dialog=p.getByRole("dialog")
 const btn=(name,ctx=p)=>ctx.getByRole("button",{name,exact:true})
 const total=amount=>p.locator(".receipt-total b").getByText(amount,{exact:true}).waitFor()
 const open=async()=>{
   await p.goto(url)
   await p.locator(".metrics").waitFor()
   await btn("立创领券",p.locator(".rail")).click()
   await p.locator(".receipt-total").waitFor()
 }
 const sync=()=>btn("同步我的券").click()
 const shot=async name=>{
   if(process.env.TP_SCREENSHOTS)await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"wallet-"+name+".png")})
 }
 const check=async stage=>{
   for(const width of [1440,768,390,352]){
     await p.setViewportSize({width,height:900})
     await p.waitForTimeout(170)
     const over=await p.evaluate(()=>[document.documentElement,...document.querySelectorAll(".modal,.modal-actions,.wallet,.wallet-actions,.wallet-login,.wallet-items,.wallet-items label,.coupon-actions")]
       .filter(x=>x.scrollWidth>x.clientWidth+3).map(x=>[x.className,x.scrollWidth-x.clientWidth]))
     if([1440,390].includes(width))await shot(stage+"-"+width)
     assert.deepEqual(over,[],stage+" "+width+" "+JSON.stringify(over))
   }
   await p.setViewportSize({width:1440,height:900})
 }
 const file=async rows=>{
   const chooser=p.waitForEvent("filechooser")
   await btn("选择文件",dialog).click()
   await (await chooser).setFiles({name:filename,mimeType:"application/json",buffer:card(rows)})
 }
 try{
   await open()
   await total("¥23.00")
   await sync()
   assert.equal(await btn("读取下载",dialog).count(),0)
   assert.equal(await btn("连接立创商城",dialog).count(),0)
   await btn("不用扩展，粘贴券面",dialog).click()
   const text=dialog.getByLabel("券面文字")
   assert(await text.evaluate(el=>document.activeElement===el))
   await text.fill("￥20 满21可用 "+regular.name+" 去使用")
   await btn("识别券面",dialog).click()
   await dialog.getByText(/暂时无法刷新公开活动/).waitFor()
   assert((await text.inputValue()).endsWith("去使用"))
   assert.equal(writes.length,0)
   console.log("PASS first sync without cache, offline preserves input and does not write")
   await text.fill("￥20 满21可用 "+regular.name+" 立即领取")
   await btn("识别券面",dialog).click()
   await dialog.getByRole("alert").waitFor()
   assert((await text.inputValue()).endsWith("立即领取"))
   await text.fill("￥20 满21可用 "+regular.name+" 去使用")
   assert.equal(await dialog.getByRole("alert").count(),0)
   await check("paste")
   await text.press("Control+Enter")
   await dialog.getByText(/粘贴券面.*1 张有变化/).waitFor()
   await btn("关闭",dialog).click()
   await total("¥23.00")
   assert.equal(writes.length,0)
   await sync()
   const archive=p.waitForEvent("filechooser")
   await btn("选择文件",dialog).click()
   const history=["活动编号,券名,类别,门槛元,面额元,持有张数","1,"+regular.name+",品牌商品,21,20,1","2,"+student.name+",品牌商品,22,21,1"].join("\n")
   await (await archive).setFiles({name:"券包.csv",mimeType:"text/csv",buffer:Buffer.from(history)})
   await dialog.getByText(/匹配 2 张品牌券/).waitFor()
   assert(await btn("确认同步 0 张",dialog).isDisabled())
   const search=dialog.getByLabel("筛选优惠券")
   await search.fill("学生")
   assert.equal(await dialog.getByRole("checkbox").count(),1)
   await dialog.getByRole("checkbox").check()
   await search.fill("品牌")
   assert.equal(await dialog.getByRole("checkbox").count(),1)
   assert(!(await dialog.getByRole("checkbox").isChecked()))
   assert(await btn("确认同步 1 张",dialog).isEnabled())
   await check("csv")
   await btn("关闭",dialog).click()
   assert.equal(writes.length,0)
   console.log("PASS voucher CSV, filter retains selection, no automatic claims or writes")
   await sync()
   await btn("不用扩展，粘贴券面",dialog).click()
   await text.fill("￥20 满21可用 "+regular.name+" 去使用")
   await btn("识别券面",dialog).click()
   await btn("确认同步 1 张",dialog).evaluate(el=>{el.click();el.click()})
   await p.locator(".deal-source").getByText(/粘贴核对/).waitFor()
   await total("¥3.00")
   assert.equal(writes.length,1)
   console.log("PASS paste, invalid retry, cancel without write, confirmed saving and recalculation")

   await sync()
   await file([regular,student,student,{...regular,name:"其他品牌券"}])
   await dialog.getByText(/学生认证条件/).waitFor()
   assert.equal(await dialog.getByRole("checkbox").count(),1)
   assert(await btn("确认同步 0 张",dialog).isDisabled())
   await dialog.getByText(/1 张未匹配/).click()
   await dialog.getByText(/其他品牌券/).waitFor()
   await check("review")
   await dialog.getByRole("checkbox").check()
   await btn("确认同步 1 张",dialog).click()
   await total("¥2.00")
   assert.equal(writes.length,2)
   assert.deepEqual(writes[1].qualified,writes[1].keys)
   await sync()
   await file([student,regular])
   await dialog.getByText(/本机记录已一致/).waitFor()
   assert.equal(await dialog.getByRole("button",{name:/确认同步/}).count(),0)
   await btn("关闭",dialog).click()
   assert.equal(writes.length,2)
   console.log("PASS file, duplicate and unmatched rows, restricted coupon opt-in, repeat sync without write")

   await p.addInitScript(()=>{
     window.__TP_DESKTOP__=true
     window.walletReads=0
     window.walletCalls=[]
     window.pywebview={api:{request:async(method,path,body,files,session)=>{
       if(path==="/api/market/desktop" && body.action.startsWith("wallet")){
         window.walletCalls.push(body)
         let result={}
         switch(body.action){
           case "wallet-state":
             if(window.holdState){
               window.holdState=false
               return new Promise(resolve=>{window.finishState=resolve})
             }
             if(window.stateFails)return {ok:false,error:"无法读取商城登录设置"}
             break
           case "wallet-forget":
             if(window.forgetFails)result.error="商城窗口仍在使用，请关闭后重试"
             break
           case "wallet-connect":
             result=await new Promise(resolve=>{window.finishWallet=resolve})
             delete window.finishWallet
             break
           case "wallet":return {ok:true}
         }
         path="/_test/desktop-window"
         body={body,result}
       }
       if(path==="/api/market/wallet"&&body?.after!==undefined){
         window.walletReads++
         path="/_test/desktop-wallet"
       }
       const headers=session?{"X-TP-Session":session}:{}
       if(files){
         const data=new FormData()
         for(const entry of files.files){
           const blob=new Blob([Uint8Array.from(atob(entry.b64),c=>c.charCodeAt(0))])
           data.append(entry.field,blob,entry.name)
         }
         return (await fetch(path,{method,headers,body:data})).json()
       }
       if(body!==null)headers["Content-Type"]="application/json"
       return (await fetch(path,{method,headers,body:body===null?undefined:JSON.stringify(body)})).json()
     }}}
   })
   const focus=()=>p.evaluate(()=>{
     window.dispatchEvent(new Event("focus"))
     document.dispatchEvent(new Event("visibilitychange"))
   })
   const download=age=>fs.writeFileSync(path.join(process.argv[3],filename),card([{...student,status:"used"}],age))
   const remember=dialog.getByRole("checkbox",{name:"在此仓库记住登录"})
   const connect=btn("连接立创商城",dialog)
   const connections=()=>p.evaluate(()=>window.walletCalls.filter(c=>c.action==="wallet-connect"))
   const finish=result=>p.evaluate(r=>window.finishWallet(r),result)
   const preview=()=>finish({snapshot:JSON.parse(card([{...regular,status:"used"}]))})
   const start=async()=>{
     await connect.click()
     await p.waitForFunction(()=>!!window.finishWallet)
   }
   await open()
   await total("¥2.00")
   await p.evaluate(()=>{window.holdState=true})
   await sync()
   await p.waitForFunction(()=>!!window.finishState)
   assert(await connect.isDisabled())
   await btn("关闭",dialog).click()
   await p.evaluate(()=>{window.stateFails=true})
   await sync()
   await dialog.getByRole("alert").filter({hasText:"无法读取商城登录设置"}).waitFor()
   await p.evaluate(()=>{window.stateFails=false;window.finishState({ok:true,remembered:true})})
   assert(await connect.isDisabled())
   assert(await btn("浏览器扩展",dialog).isEnabled())
   await btn("重试获取登录设置",dialog).click()
   await dialog.locator("input[type=checkbox]:enabled").waitFor()
   assert(await connect.isEnabled())
   await btn("关闭",dialog).click()
   await p.evaluate(()=>{window.holdState=true;delete window.finishState})
   await sync()
   await p.waitForFunction(()=>!!window.finishState)
   await file([])
   await dialog.getByRole("alert").filter({hasText:"券面文件格式不符"}).waitFor()
   await p.evaluate(()=>window.finishState({ok:true,remembered:false}))
   await dialog.locator("input[type=checkbox]:enabled").waitFor()
   assert(await connect.isEnabled())
   await btn("关闭",dialog).click()
   console.log("PASS failed state retry, stale dialog response ignored, state loading during invalid file")
   await sync()
   await connect.waitFor()
   assert.equal(await remember.isChecked(),false)
   assert.equal(await btn("读取下载",dialog).count(),0)
   await check("desktop")
   download(0)
   await connect.evaluate(el=>{el.click();el.click()})
   await p.waitForFunction(()=>!!window.finishWallet)
   assert(await btn("关闭",dialog).isDisabled())
   assert(await btn("浏览器扩展",dialog).isDisabled())
   assert.equal(await btn("等待商城窗口…",dialog).getAttribute("aria-busy"),"true")
   await dialog.getByRole("status").filter({hasText:"关闭该窗口可取消"}).waitFor()
   await shot("connecting")
   await p.keyboard.press("Escape")
   assert(await dialog.isVisible())
   await focus()
   await finish({cancelled:true})
   await dialog.getByText(/已取消读取/).waitFor()
   await focus()
   await p.waitForTimeout(550)
   assert.equal(await p.evaluate(()=>window.walletReads),0)
   assert.deepEqual(await connections(),[{action:"wallet-connect",remember:false}])
   assert.equal(writes.length,2)
   assert(await connect.evaluate(el=>document.activeElement===el))
   console.log("PASS native default, single connection, cancel, focus recovery without download or write")

   await start()
   await finish({error:"暂时无法打开商城窗口，请稍后重试"})
   await dialog.getByRole("alert").filter({hasText:"无法打开商城"}).waitFor()
   await btn("浏览器扩展",dialog).click()
   await btn("打开我的优惠券",dialog).click()
   await focus()
   await btn("返回商城连接",dialog).click()
   await p.waitForTimeout(550)
   assert.equal(await p.evaluate(()=>window.walletReads),0)
   assert.equal(await dialog.getByRole("alert").count(),0)
   await remember.check()
   await start()
   await finish({cancelled:true})
   await dialog.getByText(/此仓库已启用「记住登录」/).waitFor()
   assert.equal(await dialog.getByText(/已登录/).count(),0)
   await start()
   await preview()
   await dialog.getByText(/已领.*已用/).waitFor()
   assert.equal(writes.length,2)
   assert.deepEqual((await connections()).map(c=>c.remember),[false,false,true,true])
   await p.keyboard.press("Escape")
   await dialog.waitFor({state:"hidden"})
   await total("¥2.00")
   console.log("PASS native failure, browser fallback, remember on cancel, retry and review without write")

   await sync()
   await btn("清除登录",dialog).waitFor()
   await check("remembered")
   await p.evaluate(()=>{window.forgetFails=true})
   await btn("清除登录",dialog).click()
   await dialog.getByRole("alert").filter({hasText:"商城窗口仍在使用"}).waitFor()
   await p.evaluate(()=>{window.forgetFails=false})
   await btn("清除登录",dialog).click()
   await dialog.getByText(/持券记录已保留/).waitFor()
   assert.equal(await remember.isChecked(),false)
   await file([regular,student])
   await dialog.getByText(/本机记录已一致/).waitFor()
   await btn("重新读取",dialog).click()
   assert.equal(await dialog.getByText(/持券记录已保留/).count(),0)
   await btn("粘贴券面",dialog).click()
   await text.fill("临时输入")
   await btn("关闭",dialog).click()
   await sync()
   await btn("粘贴券面",dialog).click()
   assert.equal(await text.inputValue(),"")
   await btn("返回商城连接",dialog).click()
   assert.equal(writes.length,2)
   console.log("PASS forget failure and retry, saved coupons unchanged, desktop file and paste, transient state cleared")

   await file([{...regular,status:"used"}, ...Array.from({length:35},(_,i)=>({...regular,name:"x".repeat(80)+i}))])
   await dialog.getByText(/35 张未匹配/).click()
   await p.setViewportSize({width:352,height:420})
   const body=dialog.locator(".wallet")
   await body.evaluate(el=>{el.scrollTop=el.scrollHeight})
   await shot("compact-review")
   assert(await body.evaluate(el=>el.scrollTop>0&&el.scrollWidth<=el.clientWidth+2))
   assert(await dialog.evaluate(el=>el.scrollHeight<=el.clientHeight+2))
   const bounds=await btn("确认同步 1 张",dialog).boundingBox()
   assert(bounds && bounds.y+bounds.height<=420)
   await btn("重新读取",dialog).click()
   assert(await dialog.getByRole("heading").evaluate(el=>document.activeElement===el))
   await p.setViewportSize({width:1440,height:900})
   console.log("PASS long unmatched list scrolls independently with review actions visible")

   await btn("浏览器扩展",dialog).click()
   await btn("读取下载",dialog).waitFor()
   await check("extension")
   download(30000)
   await focus()
   await p.waitForFunction(()=>window.walletReads===1)
   await btn("读取下载",dialog).waitFor()
   assert.equal(await dialog.getByRole("checkbox").count(),0)
   download(0)
   await focus()
   await dialog.getByText(/已领.*已用/).waitFor()
   await focus()
   await p.waitForTimeout(550)
   assert.equal(await p.evaluate(()=>window.walletReads),2)
   await btn("确认同步 1 张",dialog).click()
   await total("¥3.00")
   await p.locator(".market-tabs").getByText(/已用和忽略/).click()
   await p.locator(".deal-source").getByText(/官网核对/).waitFor()
   await focus()
   await p.waitForTimeout(550)
   assert.equal(await p.evaluate(()=>window.walletReads),2)
   assert.equal(writes.length,3)
   assert.deepEqual(errors,[])
   console.log("PASS desktop bridge, ignore old download, focus dedup, refresh on apply, closed dialog stays idle")
   await sync()
   await start()
   assert.equal((await connections()).at(-1).remember,false)
   await preview()
   await dialog.getByText(/官网券面.*1 张有变化/).waitFor()
   assert.equal(writes.length,3)
   await dialog.getByRole("checkbox").uncheck()
   assert(await btn("确认同步 0 张",dialog).isDisabled())
   await dialog.getByRole("checkbox").check()
   await btn("确认同步 1 张",dialog).evaluate(el=>{el.click();el.click()})
   await total("¥23.00")
   assert.equal(writes.length,4)
   assert.deepEqual(writes[3].snapshot.rows,[{...regular,status:"used"}])
   assert.deepEqual(writes[3].qualified,[])
   assert.equal(writes[3].keys.length,1)
   assert.deepEqual(errors,[])
   console.log("PASS native explicit single apply, existing summary recalculated")
 }catch(e){await shot("failure");console.error((await p.locator("body").innerText()).slice(-1200),errors);throw e}
 finally{await b.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
