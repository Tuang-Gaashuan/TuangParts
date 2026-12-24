// 在没有浏览器的环境验证状态边界，避免把错误的跨页参数带入用户数据。
import assert from "node:assert/strict"

globalThis.window = {__TP_UI__: {}}
const {
  accountState, answer, ask, cartState, changed, go, inventory, locate, marketState,
  route, setProfile, sharing, state, toast, ui, uiGet, uiSet, workspace,
} = await import("../frontend/src/state.js")
const {pageNames, visit} = await import("../frontend/src/state/navigation.js")
const {get, ApiError} = await import("../frontend/src/api.js")

const keys = [accountState, cartState, marketState, route, sharing, ui, workspace].flatMap(Object.keys)
assert.equal(new Set(keys).size, keys.length, "兼容入口不允许重名字段")
assert.deepEqual(new Set(Object.keys(state)), new Set(keys))
assert.equal(go("unknown", {page:"purchase",session:"other"}),false)
assert.equal(go("toString"),false)
assert.equal(route.page,"home")
assert.equal(go("search",{q:"F103",session:"other",cart:[{}],page:"friends",settingsOpen:true}),true)
assert.equal(route.page,"search")
assert.equal(state.q,"F103")
assert.equal(accountState.session,"")
assert.deepEqual(cartState.cart,[])
assert.equal(ui.settingsOpen,false)
assert.equal(pageNames.get(route.page),"全库搜索")
const part = {sub:"电阻",key:["R01","测试","0603","10k"]}
locate(part)
assert.equal(route.targetKey,JSON.stringify(part.key))
assert.equal(route.itemJump,1)
visit("brands")
visit("browse")
assert.equal(route.itemJump,1)
locate(part)
assert.equal(route.itemJump,2)
inventory("无源")
assert.equal(route.targetKey,null)
assert.equal(route.group,"无源")
assert.equal(route.groupRoute,1)
console.log("PASS navigation allowlist, sidebar restore and repeated explicit jumps")

setProfile({session:"warehouse-a",user:{name:"A"}},"purchase")
state.cart = [{name:"A",qty:6}]
assert.equal(cartState.cart[0].qty,6)
cartState.cartDirty=true
assert.equal(state.cartDirty,true)
Object.assign(marketState,{marketNotice:{count:1},couponVersion:4,marketCount:1})
Object.assign(sharing,{inbox:{name:"A"},sharedOffer:part,socialFailed:"error"})
Object.assign(route,{stageCovered:["C1"],marketJump:1,borrowItem:part,shareItem:part,cartLabel:"A"})
Object.assign(ui,{settingsOpen:true,settingsTab:"studio",recentOpen:true})
workspace.device={setup:true}
workspace.lowCount=1
workspace.settings={studio_dir:"A"}
uiSet("test","local")
changed()
const oldData=workspace.dataVersion, oldProfile=workspace.profileVersion
const first=ask("确认 A？"), second=ask("确认 B？")
assert.equal(await first,false)
toast("A")
let finish
globalThis.fetch = async (url,options)=>{
  assert.equal(options.headers["X-TP-Session"],"warehouse-a")
  return new Promise(resolve=>{
    finish=()=>resolve({headers:{get:()=>"application/json"},json:async()=>({ok:false,error:"登录已过期"})})
  })
}
const late = get("/api/cart")
setProfile({session:"warehouse-b",user:{name:"B"}})
finish()
await assert.rejects(late,e=>e instanceof ApiError && e.message==="仓库已切换")
assert.equal(await second,false)
assert.equal(workspace.profileVersion,oldProfile+1)
assert.equal(workspace.dataVersion,oldData+1)
assert.equal(state.page,"home")
assert.equal(state.session,"warehouse-b")
assert.equal(state.user.name,"B")
assert.equal(state.device.setup,true)
assert.equal(uiGet("test"),"local")
assert.deepEqual(state.cart,[])
for (const field of ["settings","confirm","toast","inbox","sharedOffer","marketNotice","stageCovered","shareItem","borrowItem"])
  assert.equal(state[field],null,field)
for (const field of ["settingsOpen","recentOpen","authOpen","cartDirty","cartReady","cartBusy","cartConflict"])
  assert.equal(state[field],false,field)
for (const field of ["marketCount","marketJump","lowCount","couponVersion","cartVersion","itemJump"])
  assert.equal(state[field],0,field)
for (const field of ["socialFailed","cartLabel","q","sub","group"]) assert.equal(state[field],"",field)
const next = ask("B")
answer(true)
assert.equal(await next,true)
console.log("PASS profile reset, confirmation cleanup and delayed response isolation")

const {checkStudio, switchStudio, studio, linkError} = await import("../frontend/src/services/studio.js")
const reply = data => ({headers:{get:()=>"application/json"}, json:async()=>data})
workspace.settings = {studio_dir:""}
let reads = 0, respond
globalThis.fetch = async (url,options) => {
  if (url === "/api/studio/status") {
    reads++
    return new Promise(resolve => { respond = data => resolve(reply(data)) })
  }
  assert.equal(url,"/api/studio/connect")
  const path = JSON.parse(options.body).path
  return reply(path==="missing" ? {ok:false,error:"目录不存在"} : {ok:true,home:path,connection:path})
}
const firstRead = checkStudio()
assert.equal(checkStudio(),firstRead)
assert.equal(reads,1)
await switchStudio("new")
respond({ok:false,error:"旧目录报错"})
await assert.rejects(firstRead)
assert.equal(studio.value.connection,"new")
assert.equal(linkError.value,"")
await assert.rejects(switchStudio("missing"))
assert.equal(studio.value.connection,"new")
const lateStudio = checkStudio()
setProfile({session:"warehouse-c",user:{name:"C"}})
respond({ok:true,connection:"old",projects:[{id:"old"}]})
await assert.rejects(lateStudio)
assert.equal(studio.value,null)
assert.equal(linkError.value,"")
console.log("PASS shared Studio single request, stale check, failed switch and warehouse isolation")
