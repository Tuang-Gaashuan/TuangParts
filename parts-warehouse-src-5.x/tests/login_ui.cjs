const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path')
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const {origin,host,peer,password,marker,browser}=JSON.parse(fs.readFileSync(0,'utf8'))
for(const x of [host,peer,origin])assert.match(x,/^https?:\/\/127\.0\.0\.1:\d+$/)
const errors=[],launch={executablePath:process.env.CHROME_BIN||undefined,headless:true}
const button=(p,name)=>p.getByRole('button',{name,exact:true}).first()
const click=(p,name)=>button(p,name).click()
const see=(p,s)=>p.getByText(s,{exact:false}).first().waitFor()
const keep=p=>p.getByRole('checkbox',{name:/保持登录/})
async function form(p,who){
 await p.locator('input[autocomplete=username]').fill(who)
 await p.locator('input[type=password]').fill(password)
 await click(p,"登录")
}
async function shot(p,name){
 await p.waitForTimeout(400)
 if(await keep(p).count()){
  const box=await keep(p).boundingBox()
  assert(box&&box.width>=14&&box.width<=22&&Math.abs(box.width-box.height)<=1,"unexpected checkbox proportions")
 }
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1&&[...document.querySelectorAll('.modal')].every(el=>el.scrollWidth<=el.clientWidth+1)))
 if(process.env.TP_SCREENSHOTS)await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,'restore-'+name+'.png')})
}
function monitor(p){
 p.setDefaultTimeout(11500)
 p.on("pageerror",e=>errors.push(e.message))
}
async function shelf(p,owner){
 await see(p,"共享站已连接")
 await see(p,owner?'我的原仓库':'peer_demo 的个人仓库')
 const qty=p.locator('.stock-summary strong').nth(1)
 await qty.waitFor()
 assert.equal(await qty.textContent(),owner?'73':'41')
}
async function desktop(br,isOwner){
 const u=isOwner?host:peer
 let p=await br.newPage({viewport:{width:1330,height:840},locale:"zh-CN"})
 monitor(p);await p.goto(u)
 await click(p,"连接共享站")
 if(!isOwner)await click(p,"已有账号，返回登录")
 await keep(p).waitFor()
 assert(await keep(p).isChecked())
 await shot(p,isOwner?"owner":"peer")
 if(!isOwner){
  await p.setViewportSize({width:375,height:760});await shot(p,"narrow")
  await p.setViewportSize({width:1330,height:840})
 }
 const name=isOwner?"host_demo":"peer_demo"
 await form(p,name)
 await see(p,"共享站已连接")
 await click(p.locator('.rail'),'工作台');await shelf(p,isOwner)
 await p.close()
 p=await br.newPage({viewport:{width:1330,height:840},locale:'zh-CN'});monitor(p)
 const prelogin=[]
 p.on('request',r=>{if(r.url().endsWith('/api/dashboard'))prelogin.push(Boolean(r.headers()['x-tp-session']))})
 await p.goto(u);await shelf(p,isOwner)
 await p.reload();await shelf(p,isOwner)
 if(!isOwner)assert(prelogin.length>=2&&prelogin.every(Boolean))
 console.log("PASS",name,"reopened in fresh browser context, then reloaded with correct inventory")
 fs.writeFileSync(marker,"outage")
 try{
  await p.reload()
  if(isOwner){
    await see(p,"等待重连")
    await see(p,"本机仓库")
    await click(p.locator('.rail'),'入库')
    await p.locator('textarea:visible').first().fill("keep my draft")
  }else{
    await see(p,"正在等待共享站")
    assert.equal(await p.locator('.stock-summary').count(),0)
    await shot(p,'offline')
  }
 }finally{fs.unlinkSync(marker)}
 await p.evaluate(()=>window.dispatchEvent(new Event("online")))
 await see(p,"共享站已连接")
 if(isOwner){
   assert.equal(await p.locator("textarea:visible").first().inputValue(),"keep my draft")
   await click(p.locator('.rail'),'工作台')
 }
 await shelf(p,isOwner)
 await p.locator(".account").click();await see(p,"已保持登录")
 await click(p,"退出登录");await click(p,"退出账号");await see(p,"连接共享站")
 await p.reload();await see(p,"连接共享站");await p.locator('.stock-summary').waitFor()
 assert.equal(await p.locator('.stock-summary strong').nth(1).textContent(),isOwner?'73':'2')
 await click(p,"连接共享站")
 if(await button(p,"已有账号，返回登录").count())await click(p,"已有账号，返回登录")
 await keep(p).uncheck();await form(p,name);await see(p,"共享站已连接")
 await p.reload();await see(p,"连接共享站")
 await click(p,"连接共享站");await keep(p).waitFor()
 assert(!await keep(p).isChecked())
 await p.close()
 console.log('PASS',name,'outage, recovery without losing drafts or showing guest inventory, logout and opt-out')
}
async function phone(){
 const options={...launch,viewport:{width:393,height:852},locale:"zh-CN",ignoreHTTPSErrors:true,isMobile:true,hasTouch:true}
 let ctx=await chromium.launchPersistentContext(browser,options)
 try{
  let p=ctx.pages()[0]||await ctx.newPage();monitor(p);await p.goto(origin)
  await keep(p).waitFor();assert(await keep(p).isChecked());await shot(p,'phone')
  await form(p,'peer_demo');await see(p,"上次读取")
  assert.equal(await p.evaluate(()=>document.cookie),'')
  assert(await p.evaluate(()=>Object.keys(localStorage).every(k=>['tp.keep','tp.signedOut'].includes(k))))
  await p.reload();await see(p,"上次读取")
  await ctx.close()
  ctx=await chromium.launchPersistentContext(browser,options)
  p=ctx.pages()[0]||await ctx.newPage();monitor(p);await p.goto(origin)
  await see(p,"上次读取");await see(p,'peer_demo')
  console.log("PASS phone page refresh and full browser process restart without re-login")
  let offline=true
  await p.route('**/v1/web/identity',r=>offline?r.abort():r.continue())
  await p.reload();await see(p,'等待网络恢复')
  offline=false;await p.evaluate(()=>window.dispatchEvent(new Event("online")))
  await see(p,'上次读取')
  const second=await ctx.newPage();monitor(second);await second.goto(origin);await see(second,"上次读取")
  await click(p,'退出');await see(p,"登录共享站");await see(second,"登录共享站")
  await p.reload();await see(p,"登录共享站")
  await keep(p).uncheck();await form(p,'host_demo');await see(p,"上次读取")
  await p.reload();await see(p,"登录共享站");assert(!await keep(p).isChecked())
  await keep(p).check();await form(p,'peer_demo');await see(p,"上次读取")
  await p.route('**/v1/web/logout',r=>r.abort())
  await click(p,'退出');await see(p,'登录共享站')
  await p.unroute('**/v1/web/logout');await p.reload();await see(p,'登录共享站')
  await p.reload();await see(p,'登录共享站')
  console.log("PASS phone outage and auto-retry, logout across tabs, opt-out and interrupted logout")
 }finally{await ctx.close()}
}
;(async()=>{
 const br=await chromium.launch(launch)
 try{await desktop(br,true);await desktop(br,false)}finally{await br.close()}
 await phone();assert.deepEqual(errors,[])
})().catch(e=>{console.error(e.message,e.stack.split('\n').filter(l=>l.includes('login_ui.cjs')).slice(0,3));process.exitCode=1})
