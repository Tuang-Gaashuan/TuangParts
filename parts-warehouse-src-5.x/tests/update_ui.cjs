const assert = require("node:assert/strict")
const path = require("node:path")
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright")
async function run() {
  const b = await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN})
  const p = await b.newPage({locale:"zh-CN",viewport:{width:1376,height:880}})
  const errors = []
  p.on("pageerror",e=>errors.push(e.message))
  p.setDefaultTimeout(9500)
  const url = "http://127.0.0.1:"+Number(process.argv[2])
  const btn = (name,root=p)=>root.getByRole("button",{name,exact:true})
  const snap = async name=>{
    await p.waitForTimeout(170)
    const problem=await p.evaluate(()=>[...document.querySelectorAll('.modal,.preferences,.preference-content,.preference-scroll,.preference-section')].filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>e.className))
    assert.deepEqual(problem, [], name)
    if (process.env.TP_SCREENSHOTS) await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"update-"+name+".png")})
  }
  try {
    await p.addInitScript(()=>{
      if(new URL(location.href).searchParams.get("mode")==="browser"){
        window.open=url=>{window.openedReleasePage=url}
        return
      }
      window.__TP_DESKTOP__=true
      const mode=new URL(location.href).searchParams.get("mode")||"installed"
      const file=mode==="installed"?"TuangParts-5.99.2-Setup.exe":"TuangParts-5.99.2-Portable.zip"
      const d=window.updateFixture={status:"empty",checks:0,downloads:0,applies:0,releasePage:0}
      window.pywebview={api:{request:async(method,path,body)=>{
        const forward=async()=> (await fetch(path,{method,headers:{"Content-Type":"application/json"},body:method==="GET"?undefined:JSON.stringify(body)})).json()
        if(path==="/api/update")return {...await forward(),mode,frozen:true}
        if(path==="/api/update/latest"){
          d.checks++
          if(d.status==="offline")return {ok:false,error:"无法连接 GitHub"}
          return {ok:true,status:d.status,has_update:d.status==="available",latest_version:"5.99.2",
            assets:[{name:file,size:106000000,sha256:"0".repeat(64)}],release_notes:"模拟更新\n"+("内容".repeat(130))}
        }
        if(path==="/api/update/download"){
          if(body.version!=="5.99.2")throw Error("version")
          d.downloads++
          if(d.downloads===1) return new Promise(done=>{ d.cancel=()=>done({ok:false,error:"已取消下载"}) })
          if(d.downloads===2) return {ok:false,error:"校验失败"}
          return {ok:true,package:{version:body.version,path:"C:\\临时目录\\本机更新测试\\"+file,sha256:"0123456789abcdef".repeat(4)}}
        }
        if(path==="/api/update/progress")return {ok:true,active:true,done:25000,total:100000}
        if(path==="/api/update/cancel"){d.cancel();return {ok:true}}
        if(path==="/api/update/apply"){d.applies++;return {ok:true,action:mode==="installed"?"wizard":"folder"}}
        if(path==="/api/update/releases"){d.releasePage++;return {ok:true}}
        if(path.startsWith("/api/update"))throw Error("unexpected")
        return forward()
      }}}
    })
    await p.clock.install()
    await p.goto(url)
    await p.locator(".metrics").waitFor()
    await p.clock.fastForward(6200)
    await p.waitForFunction(()=>window.updateFixture?.checks===1)
    const open = async()=>{
      await p.keyboard.press("Control+,")
      await btn("关于与更新",p.locator(".preference-nav")).click()
    }
    await open()
    const status=p.locator(".preferences [role=status]")
    await status.filter({hasText:"暂无适用的正式版"}).waitFor()
    await p.getByText("Tuang-Gaashuan/TuangParts",{exact:true}).waitFor()
    assert.equal(await btn("下载并校验安装包").count(),0)
    await snap("empty")
    await p.setViewportSize({width:390,height:880})
    await snap("empty-390")
    await p.setViewportSize({width:1376,height:880})
    await p.clock.fastForward(12*60*60*1000)
    await p.waitForFunction(()=>window.updateFixture.checks===2)
    const toggle=p.getByRole("switch",{name:"自动检查更新"})
    assert(await toggle.isChecked())
    await toggle.click()
    await p.waitForFunction(()=>!document.querySelector("[role=switch][aria-label='自动检查更新']").checked)
    await p.clock.fastForward(12*60*60*1000 + 10000)
    assert.equal(await p.evaluate(()=>window.updateFixture.checks),2)
    console.log("PASS 12-hour recheck after initial delay, no check after opt-out")
    const check=async state=>{
      await p.evaluate(v=>window.updateFixture.status=v,state)
      await btn("检查更新").click()
    }
    await check("offline")
    await p.getByText("无法连接 GitHub",{exact:true}).waitFor()
    await check("current")
    await status.filter({hasText:"已是最新版本"}).waitFor()
    await check("available")
    await p.locator(".rail .update-ready").waitFor()
    await btn("GitHub 发布页").click()
    assert.equal(await p.evaluate(()=>window.updateFixture.releasePage),1)
    await p.keyboard.press("Escape")
    await btn("设置",p.locator(".rail")).click()
    await status.filter({hasText:"发现新版本"}).waitFor()
    await btn("下载并校验安装包").click()
    await p.waitForFunction(()=>document.querySelector("progress")?.value===25000)
    await btn("取消下载").click()
    await p.getByText("已取消下载",{exact:true}).waitFor()
    await btn("下载并校验安装包").click()
    await p.getByText("校验失败",{exact:true}).waitFor()
    await btn("下载并校验安装包").click()
    await btn("打开安装向导").waitFor()
    for(const width of [1376,390,320]) {
      await p.setViewportSize({width,height:820})
      await snap("verified-"+width)
    }
    await btn("打开安装向导").click()
    await btn("取消").click()
    assert.equal(await p.evaluate(()=>window.updateFixture.applies),0)
    await btn("打开安装向导").click()
    await btn("打开安装向导",p.locator(".modal-mask:not([inert])")).click()
    await p.waitForFunction(()=>window.updateFixture.applies===1)
    console.log("PASS automatic check, toggle persistence, empty, offline, current, available, cancellation, failure, explicit confirmation")
    await p.goto(url+"?mode=portable")
    await p.locator("body[data-theme=dark]").waitFor()
    await open()
    await p.clock.fastForward(6250)
    assert.equal(await p.evaluate(()=>window.updateFixture.checks),0)
    await p.evaluate(()=>window.updateFixture.downloads=2)
    await check("available")
    await btn("下载并校验便携包").click()
    await btn("打开下载目录").click()
    assert.equal(await btn("打开安装向导").count(),0)
    await p.goto(url+"?mode=browser")
    await p.locator(".metrics").waitFor()
    await open()
    await p.getByText("Tuang-Gaashuan/TuangParts",{exact:true}).waitFor()
    await btn("GitHub 发布页").click()
    assert.equal(await p.evaluate(()=>window.openedReleasePage),"https://github.com/Tuang-Gaashuan/TuangParts/releases")
    console.log("PASS upstream repository shown on desktop and opened in browser")
    assert.deepEqual(errors,[])
    console.log("PASS disabled automatic checks after restart, portable folder, no installation")
  } finally {await b.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
