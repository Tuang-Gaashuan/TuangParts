const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright")
const assert=require("node:assert/strict")
const path=require("node:path")

async function run(){
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN})
 const p=await browser.newPage({viewport:{width:1376,height:900},locale:'zh-CN'})
 p.setDefaultTimeout(8000)
 const errors=[],writes=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.on('request',req=>{if(req.url().endsWith('/api/intake/commit'))writes.push(req.postDataJSON())})
 const btn=(name)=>p.getByRole('button',{name,exact:true})
 const shot=async name=>{
  if(process.env.TP_SCREENSHOTS)await p.screenshot({path:path.join(process.env.TP_SCREENSHOTS,"orders-"+name+".png")})
 }
 const check=async screen=>{
  for(const width of [1376,900,390,352]){
   await p.setViewportSize({width,height:900})
   await p.waitForTimeout(100)
   if([1376,390].includes(width))await shot(screen+'-'+width)
   const bad=await p.evaluate(()=>[document.documentElement,...document.querySelectorAll('.page,.intake-page,.order-picker,.purchase-lines,.intake-page .table-wrap')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+3).map(n=>[n.className,n.scrollWidth-n.clientWidth]))
   assert.deepEqual(bad,[],screen+width+JSON.stringify(bad))
  }
  await p.setViewportSize({width:1376,height:900})
 }
 try{
  await p.goto("http://127.0.0.1:"+Number(process.argv[2])+"/")
  await p.locator('.metrics').waitFor()
  await p.locator('.rail').getByRole('button',{name:'采购与收货'}).click()
  await btn("导入淘宝订单 →").click()
  const input=p.getByLabel("淘宝购买记录")
  await btn("从淘宝桌面版读取").click()
  await p.locator(".order-picker [role=alert]").filter({hasText:"请先登录"}).waitFor()
  await input.fill("无效示例")
  await btn("解析购买记录").click()
  await p.locator('.order-picker [role=alert]').filter({hasText:"订单号"}).waitFor()
  assert.equal(await input.inputValue(),"无效示例")
  const text="订单编号\t商品标题\t购买数量\t规格\t订单状态\t每件数量\n9000000000000000001\t贴片电阻\t2\t0603 10k\t交易成功\t100\n9000000000000000001\t贴片电阻\t3\t0603 47k\t退款成功\t50\n9000000000000000002\t超长商品名USB1234567890ABCDEF电子电阻样例标题\t10\t0603 47k\t待收货\t50"
  await input.fill(text)
  await input.press("Control+Enter")
  await btn("核对已选 1 行").waitFor()
  assert(await p.locator(".purchase-line").nth(1).getByRole("checkbox").isDisabled())
  await check("pick")
  await p.getByLabel('筛选淘宝订单').fill('拟物无此词')
  await btn("清除筛选").click()
  await btn("核对已选 1 行").click()
  const qty=p.locator('.intake-preview').getByLabel('数量',{exact:true})
  assert.equal(await qty.inputValue(),"200")
  await qty.fill("192")
  await check("preview")
  await btn("确认入库").click()
  await btn("取消").click()
  assert.equal(writes.length,0)
  await btn("确认入库").click()
  await btn("确认实收").click()
  await p.locator(".purchase-line .order-tag").getByText("已入库").waitFor()
  assert.equal(writes.length,1)
  await btn("换一批记录").click()
  await p.locator('.order-picker input[type=file]').setInputFiles({name:'order.tsv',mimeType:'text/tab-separated-values',buffer:Buffer.from(text)})
  await p.locator(".purchase-line .order-tag").getByText("已入库").waitFor()
  assert.equal(writes.length,1)
  assert.deepEqual(errors,[])
  console.log("PASS orders-ui paste, invalid retry, desktop+mobile widths, refund disabled, corrected quantity, cancel/confirm once, file dedup")
 }catch(e){await shot("failure");console.error((await p.locator('body').innerText()).slice(-1400),errors);throw e}
 finally{await browser.close()}
}
run().catch(error=>{console.error(error);process.exitCode=1})
