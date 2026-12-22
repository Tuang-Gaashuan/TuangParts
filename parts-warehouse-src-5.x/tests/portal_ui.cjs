const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path')
const {origin,password}=JSON.parse(fs.readFileSync(0,'utf8'))
assert.match(origin,/^https:\/\/127\.0\.0\.1:\d+$/)
const errors=[]
const click=async(p,text)=>p.getByRole('button',{name:text,exact:true}).first().click()
const label=(p,n)=>p.getByLabel(n,{exact:true}).first()
const see=async(p,n)=>p.getByText(n,{exact:false}).first().waitFor()
async function shot(p,n){
 await p.waitForTimeout(160)
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1&&[...document.querySelectorAll('dialog[open],nav')].every(el=>el.scrollWidth<=el.clientWidth+1)),n+' overflow')
 if(process.env.TP_SCREENSHOTS)await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,'phone-'+n+'.png'),fullPage:true})
}
async function open(browser,handle){
 const p=await browser.newPage({viewport:{width:393,height:852},locale:"zh-CN",isMobile:true,hasTouch:true,ignoreHTTPSErrors:true})
 p.setDefaultTimeout(16000)
 p.on('pageerror',e=>errors.push(e.message))
 await p.goto(origin)
 assert.equal(await p.title(),'好友共享 · TuangParts')
 await label(p,'账号').fill(handle)
 await label(p,'密码').fill(password)
 await click(p,'登录')
 await see(p,'上次读取')
 return p
}
const records=p=>p.locator('nav button').nth(1).click()
const friends=p=>p.locator('nav button').nth(2).click()
async function confirm(p,name){
 await click(p,name)
 await click(p.locator('dialog'),'确认')
}
async function run(){
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||undefined})
 try{
  const a=await open(browser,'owner_demo'), b=await open(browser,'friend_demo')
  await click(a,'我的库存');await see(a,'1 种 · 21 件')
  await label(b,'搜索物料').fill('0.1µF 0603')
  await see(b,'21 件');await shot(b,'stock')
  await click(b,'直接领用');await label(b,'领用数量').fill('4')
  assert(!await label(b,'用完归还').isChecked())
  await label(b,'留言').fill('焊接电源板');await shot(b,'pickup')
  let requests=0;b.on('request',r=>{if(r.url().endsWith('/v1/web/pickup'))requests++})
  await b.getByRole('button',{name:'确认已领用'}).evaluate(el=>{el.click();el.click()})
  await see(b,'已共享');assert.equal(requests,1)
  assert.equal(await b.getByRole('button',{name:'发起归还'}).count(),0)
  await see(a,'好友领用 · 1');await see(a,'1 种 · 17 件');await shot(a,'cloud')
  await click(a,'知道了');await a.locator('.pickup-feed').waitFor({state:'hidden'})
  console.log("PASS mobile live count, no approval, replay prevention, automatic reminder")
  await click(b,'找物料');await label(b,'搜索物料').fill('10k')
  await click(b,'直接领用');await label(b,'用完归还').check();await label(b,'领用数量').fill('2')
  await click(b,'确认已领用');await see(b,'借用中')
  await confirm(b,'发起归还');await see(b,'归还待确认')
  await records(a);await click(a,'刷新');await see(a,'归还待确认')
  await confirm(a,'确认收回');await see(a,'这里暂无共享记录')
  await click(a,'知道了')
  await friends(a);await confirm(a,'关闭直接领用');await see(a,'允许直接领用')
  await click(b,'刷新');await click(b,'找物料');await see(b,'申请共享')
  await click(b,'申请共享');await label(b,'申请数量').fill('3');await shot(b,'request')
  await click(b,'提交申请');await see(b,'等待同意')
  await records(a);await click(a,'刷新');await confirm(a,'同意共享');await see(a,'等待交接')
  await click(b,'刷新');await confirm(b,'确认收到');await see(b,'已确认收到')
  for(const width of [320,360,393,768,1280]){
   await b.setViewportSize({width,height:812});await shot(b,'size-'+width)
  }
  assert.deepEqual(errors,[])
  console.log("PASS mobile optional return, revocation, approval and 5 viewport sizes")
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
