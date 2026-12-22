<script setup>
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from "vue"
import { upload } from "../api.js"
import { number, stamp } from "../flows.js"
import { money } from "../market.js"
import { state } from "../state.js"
import SheetExport from "./SheetExport.vue"

const input=ref(null), choose=ref(null), lines=ref(null), overview=ref(null)
const book=shallowRef(null), filename=ref(""), loading=ref(false), error=ref(""), drag=ref(false)
const index=ref(0), mode=ref("quote"), filter=ref("all"), batch=ref(""), search=ref(""), limit=ref(30)
const pending=ref(""), adjustmentError=ref("")
const fileRef=shallowRef(null)
const sheet=computed(()=>book.value?.sheets[index.value])
const quote=computed(()=>sheet.value?.[mode.value])
const options=computed(()=>sheet.value?.simulation ? ["quote","simulation"] : ["quote"])
const labels={quote:"只算已领券",simulation:"假设领到指定公开券"}
const kinds={mall:"商城采购",external:"另计外购",stock:"库存取用",pending:"待询"}
const firstLoss=computed(()=>quote.value?.scenarios.find(s=>s.lost.length))
const reverses=computed(()=>quote.value?.scenarios.find(s=>s.lost.length&&s.netSavingCents<0))
const known=n=>n!=null&&n>0
const priced=computed(()=>known(quote.value?.subtotalCents))
const otherCost=computed(()=>{
  const rows=sheet.value.rows.filter(r=>r.kind==="external")
  return rows.every(r=>known(r.amountCents))?money(sheet.value.externalCents)
    :sheet.value.externalCents?"已知 "+money(sheet.value.externalCents)+" · 有缺价":"待核价"
})
const modelChanged=r=>r.original&&r.model&&r.original.toLowerCase()!==r.model.toLowerCase()
const status={held:"已领抵扣",simulated:"假设领券",excluded:"已回退",unavailable:"未抵扣"}
const details=computed(()=>mode.value==="quote"?sheet.value?.heldCouponDetails:sheet.value?.couponDetails)
const coupons=computed(()=>(details.value||[]).map(c=>({
  ...c,active:!sheet.value.excludedIds.includes(c.id),blocked:sheet.value.blockedIds.includes(c.id),
  low:quote.value?.lighter?.ids.includes(c.id)
})))
const difference=cents=>{
  if(cents==null)return "差额待核实"
  return cents>0?"多付 "+money(cents):cents<0?"少付 "+money(-cents):"金额持平"
}
const heldIds=computed(()=>new Set(sheet.value?.quote?.batches.flatMap(b=>b.applied.map(c=>c.id))))
const unclaimed=computed(()=>coupons.value.filter(c=>!heldIds.value.has(c.id)))
const budget=q=>priced.value||sheet.value.externalCents?money(q.payCents+sheet.value.externalCents):"待核价"
const actual=computed(()=>quote.value?.batches.reduce((sum,b)=>sum+b.actual,0))
const net=x=>x==null?"待核实":x<0?"多付 "+money(-x):x>0?"净省 "+money(x):"持平"
const qty=n=>n==null?"—":number(n)
const unit=value=>value==null||value===""?"—":"¥"+value
const warnings=computed(()=>{
  const result=new Map()
  for(const row of sheet.value?.rows||[]){
    const notes=new Set(row.issues)
    if(notes.size||modelChanged(row))result.set(row.line,notes)
  }
  for(const item of sheet.value?.issues||[]){
    if(!result.has(item.line))result.set(item.line,new Set())
    result.get(item.line).add(item.error)
  }
  return result
})
const choices=computed(()=>{
  const rows=sheet.value?.rows||[]
  const tabs=[["all","全部",rows.length]]
  for(const [id,label] of Object.entries(kinds))tabs.push([id,label,rows.filter(r=>r.kind===id).length])
  tabs.push(["issues","需核对",warnings.value.size])
  return tabs.filter(([, ,count])=>count)
})
const filtered=computed(()=>{
  const term=search.value.trim().toLowerCase()
  return (sheet.value?.rows||[]).filter(r=>{
    if(batch.value&&(r.kind!=="mall"||r.batch!==batch.value))return false
    if(filter.value==="issues"?!warnings.value.has(r.line):filter.value!=="all"&&r.kind!==filter.value)return false
    return !term||[r.model,r.original,r.brand,r.code,r.refs,r.couponId,r.batch,r.note].join(" ").toLowerCase().includes(term)
  })
})
let serial=0
function resetFilter(){
  filter.value="all"
  batch.value=search.value=""
  limit.value=30
}
function resetSheet(){
  adjustmentError.value=""
  mode.value="quote"
  resetFilter()
}
watch(index,resetSheet)
watch([search,batch,filter],()=>{limit.value=30})
function clear(){
  serial++
  fileRef.value=null
  pending.value=""
  book.value=null
  filename.value=error.value=""
  loading.value=drag.value=false
  index.value=0
  resetSheet()
}
watch(()=>state.profileVersion,clear)
onBeforeUnmount(clear)
async function read(files){
  drag.value=false
  if(!files?.length||loading.value)return
  const file=files[0]
  clear()
  if(files.length!==1){error.value="一次请选择一份采购表。";return}
  if(!/\.(csv|tsv|xlsx)$/i.test(file.name)){error.value="请选择 CSV、TSV 或 XLSX 格式的采购表。";return}
  if(file.size>8*1024*1024){error.value="采购表超过 8 MB，请拆分工作簿后重试。";return}
  if(!file.size){error.value="采购表为空，请检查文件后重试。";return}
  const id=++serial
  filename.value=file.name
  loading.value=true
  try{
    const result=await upload("/api/market/sheets",{file},{},{quiet:true})
    if(id!==serial)return
    if(!result.sheets?.length)throw Error("没有可复核的工作表，请核对表头和数据行。")
    fileRef.value=file
    book.value={...result,sheets:result.sheets.map(s=>({...s,stale:result.stale,fetchedAt:result.fetchedAt}))}
  }catch(e){
    if(id===serial)error.value=e.message
  }finally{
    if(id===serial)loading.value=false
  }
}
async function recalculate(ids,action){
  if(!fileRef.value||pending.value)return
  const id=++serial, target=index.value, sheetName=sheet.value.name
  pending.value=action
  adjustmentError.value=""
  try{
    const result=await upload("/api/market/sheets",{file:fileRef.value},
      {sheetName,excludedIds:JSON.stringify(ids)},{quiet:true})
    if(id!==serial)return
    const current=result.sheets?.find(s=>s.name===sheetName)
    if(!current)throw Error("重算结果与当前工作表不符，请重新选表。")
    const sheets=[...book.value.sheets]
    sheets[target]={...current,stale:result.stale,fetchedAt:result.fetchedAt}
    book.value={...book.value,sheets}
    if(!current.simulation)mode.value="quote"
  }catch(e){
    if(id===serial)adjustmentError.value=e.message+"。已保留上次结果。"
  }finally{
    if(id===serial)pending.value=""
  }
}
function toggle(event,c){
  // 保留上一次有效勾选，整张券的关联行都可回退时才采用新状态。
  event.target.checked=c.active
  const ids=sheet.value.excludedIds
  recalculate(c.active?[...ids,c.id]:ids.filter(id=>id!==c.id),c.id)
}
function pick(e){
  const files=Array.from(e.target.files)
  e.target.value=""
  read(files)
}
function clearFile(){
  clear()
  nextTick(()=>choose.value?.focus())
}
function jump(target){
  target?.focus({preventScroll:true})
  target?.scrollIntoView({block:"start"})
}
function show(kind,name=""){
  resetFilter()
  filter.value=kind
  batch.value=name
  nextTick(()=>jump(lines.value))
}
</script>

<template>
  <section class="purchase-review" :aria-busy="loading">
    <input ref="input" type="file" accept=".csv,.tsv,.xlsx" hidden aria-label="采购表文件" @change="pick">
    <div v-if="!book&&!loading" class="dropzone" :class="{over:drag}"
      @dragover.prevent="drag=true" @dragleave="drag=false" @drop.prevent="read($event.dataTransfer.files)">
      <svg class="ic" aria-hidden="true"><use href="#i-upload"/></svg>
      <div>
        <b>选择采购表，或将文件拖到这里</b>
        <p>CSV、TSV 或 XLSX，最大 8 MB。各工作表独立试算，不合并订单。</p>
      </div>
      <button class="btn btn-blue" ref="choose" @click="input.click()">选择采购表</button>
    </div>
    <div v-else class="actions file-tools" ref="overview" tabindex="-1">
      <span class="grow" role="status">{{loading?'正在复核… ':''}}{{filename}}</span>
      <button v-if="!loading" class="btn btn-sm" @click="input.click()">重新选表</button>
      <button class="link" @click="clearFile">清除</button>
    </div>
    <p v-if="error" role="alert" class="notice bad">{{error}}</p>
    <small class="privacy">只在本机复核。不修改原表、采购清单、库存或持券记录。</small>
    <details class="format" v-if="!book&&!loading">
      <summary>采购表格式与示例</summary>
      <p>可从「示例/分批采购核对.csv」开始。首行放列名，单价填折后、用券前的人民币金额。</p>
      <p>简表至少要有「批次、型号、需求、实购」。核价时请补充采购编码、品牌、单价、起订步长、库存和券号。也可以填位号、小计、无券量、无券单价、原厂型号。</p>
      <p>不会执行工作簿里的公式或开关。表里同时有用券量和无券量时，先读取用券量，请在这里重新勾选要使用的券。</p>
      <p>也识别「渠道或批次 / 去向」「采购或取用厂号 / 采购或取用型号」「净需 / 需求」「购取 / 购或取」「询价单价 / 含折扣单价元」「券号 / 活动号」。</p>
      <p>商城批次以数字或“立创”开头，如“01 电源”。外购、库存、待询单独标明。无券量填不凑券时的采购量，数量不同时还需填无券单价。</p>
    </details>
    <template v-if="sheet">
      <div class="sheet-picker actions">
        <select v-if="book.sheets.length>1" v-model="index" :disabled="!!pending" aria-label="切换工作表">
          <option v-for="(s,i) in book.sheets" :key="i" :value="i">{{s.name}}</option>
        </select>
        <h2 v-else>{{sheet.name}}</h2>
        <small v-if="book.sheets.length>1">{{index+1}} / {{book.sheets.length}} 张表 · 各表独立计券</small>
        <span class="spacer"></span>
        <span>{{number(sheet.rowCount)}} 行 · 需求 {{number(sheet.requested)}} 件</span>
      </div>
      <div class="actions sheet-sources">
        <button v-if="sheet.rows.some(r=>r.kind==='external')" class="link" @click="show('external')">另计外购 {{otherCost}}</button>
        <button v-if="sheet.rows.some(r=>r.kind==='stock')" class="link" @click="show('stock')">库存取用 {{number(sheet.stockQty)}} 件</button>
        <button v-if="sheet.pendingCount" class="link warn" @click="show('pending')">待询 {{sheet.pendingCount}} 行</button>
        <button v-if="warnings.size" class="link warn" @click="show('issues')">需核对 {{warnings.size}} 行</button>
      </div>
      <p class="notice" v-if="sheet.stale&&coupons.length">本机活动记录过期或不可用。请在「立创领券」刷新后重新选表复核。</p>
      <section class="plan" v-if="quote?.batches.length||coupons.length" :key="index">
        <div class="row-title">
          <h3>商城采购 <small>{{quote.batches.length}} 批 · 拟购 {{number(actual)}} 件</small></h3>
          <span v-if="quote.extraQty" class="warn">比无券量多购 {{number(quote.extraQty)}} 件</span>
        </div>
        <p v-if="quote.complete===false" class="warn">金额未核全。缺价行不计入，部分异常行仅计表内金额，未参与抵扣。</p>
        <div class="comparison" role="group" aria-label="选择核价方案">
          <button v-for="key in options" :key="key" :aria-pressed="mode===key" :aria-label="labels[key]"
            :aria-description="(priced?'券后 '+money(sheet[key].payCents):'待核价')+'，'+net(sheet[key].netSavingCents)+'，含外购已知合计 '+budget(sheet[key])"
            :disabled="options.length===1" @click="mode=key">
            <span class="method">{{labels[key]}}</span>
            <span><small>折后小计</small>{{priced?money(sheet[key].subtotalCents):'—'}}</span>
            <span><small>券抵扣</small>{{priced?money(sheet[key].discountCents):'—'}}</span>
            <span class="pay"><small>{{quote.complete?'预计券后':'已知部分券后'}}</small><b>{{priced?money(sheet[key].payCents):'待核价'}}</b></span>
            <span :class="{warn:sheet[key].netSavingCents<0,good:sheet[key].netSavingCents>0}">
              <small>相比无券量</small>{{net(sheet[key].netSavingCents)}}
            </span>
            <span class="budget"><small>含外购已知合计</small>{{budget(sheet[key])}}</span>
          </button>
        </div>
        <p v-if="mode==='simulation'" class="warn" role="status">假设已领到表中指定的公开券。领取资格和余量尚未核实，未修改持券记录。</p>
        <p v-if="quote.baseCents==null" class="warn">缺少可核实的无券报价，无法判断凑量后能否省钱。</p>
        <p v-else-if="quote.complete">按无券量采购需 {{money(quote.baseCents)}}。<template v-if="quote.extraCents&&quote.extraQty">按表内拟购量计算，券前支出{{quote.extraCents<0?'减少':'增加'}} {{money(Math.abs(quote.extraCents))}}。</template></p>
        <small>合计包含外购已知金额，不含运费、库存取用和待询项。{{sheet.fetchedAt?'活动记录 '+stamp(sheet.fetchedAt)+'，持券变化后请重新选表。':''}}</small>
        <p v-if="!quote.withinBindingLimit" class="warn">超出绑定订单批次上限，请另核运费。</p>
        <p v-else-if="quote.complete&&!quote.reachesShippingAmount" class="warn">单批均未达到免邮金额条件，请另核运费。</p>
        <section v-if="coupons.length" class="coupon-plan" :aria-busy="!!pending">
          <div class="actions">
            <b>拟用券与购量</b>
            <small>未领券仍保留拟购量。取消勾选后，相关行回退至无券量。</small>
            <button class="link" :disabled="!!pending||!unclaimed.some(c=>c.active)" @click="recalculate(unclaimed.map(c=>c.id),'held')">仅保留可抵的已领券</button>
            <button class="link" v-if="sheet.excludedIds.length||sheet.blockedIds.length" :disabled="!!pending" @click="recalculate([],'reset')">恢复原表</button>
          </div>
          <div class="coupon-list">
            <label v-for="c in coupons" :key="c.id" :class="{warn:c.blocked,low:c.low}">
              <input type="checkbox" :checked="c.active" :disabled="!!pending" :aria-label="'拟用券 '+c.id"
                :aria-description="[c.brand,status[c.status],c.extraQty==null?'增购量未知':'多购 '+number(c.extraQty)+' 件',net(c.netSavingCents)].join('，')" @change="toggle($event,c)">
              <span><strong>{{c.brand}}</strong> <span class="coupon-state">#{{c.id}} · {{c.blocked?'未回退':status[c.status]}}</span>
                <small>{{c.active?'':'原方案 · '}}{{c.extraQty==null?'增购量未知':c.extraQty?'多购 '+number(c.extraQty)+' 件':'未增购'}}
                  <template v-if="c.status!=='unavailable'&&c.netSavingCents!=null"> · {{net(c.netSavingCents)}}</template>
                  <template v-else-if="c.status==='unavailable'&&c.active&&c.extraQty"> · 未计优惠</template>
                </small>
              </span>
            </label>
          </div>
          <div class="lighter actions" v-if="quote.lighter">
            <span>{{quote.lighter.ids.length}} 张券每张净省不超过 ¥1。取消后少买 <b>{{number(quote.lighter.fewer)}} 件</b>，{{difference(quote.lighter.deltaCents)}}。<span v-if="quote.lighter.checkShipping" class="warn">回退后需另核运费。</span></span>
            <button class="link" :disabled="!!pending" @click="recalculate([...sheet.excludedIds,...quote.lighter.ids],'lighter')">取消小额凑单</button>
          </div>
          <p v-if="pending" role="status">正在复核购量和抵扣…</p>
          <p v-else-if="adjustmentError" role="alert" class="bad">{{adjustmentError}}</p>
          <p v-if="sheet.blockedIds.length" role="alert" class="warn">券号 {{sheet.blockedIds.join('、')}} 的无券量、单价或库存待核，回退金额未知。已保留这些券的原方案，请查看需核对行。</p>
          <p v-if="sheet.excludedIds.length" role="status" class="delta">已取消 {{sheet.excludedIds.length}} 张 · {{sheet.changedQty?'比原表'+(sheet.changedQty>0?'少购 ':'多购 ')+number(Math.abs(sheet.changedQty))+' 件':'购量不变'}} · 按已领券比较，{{difference(sheet.heldPayChangeCents)}}<template v-if="sheet.payChangeCents!==sheet.heldPayChangeCents"> · 假设指定券可领，{{difference(sheet.payChangeCents)}}</template></p>
        </section>
        <details v-if="quote.scenarios.length" class="price-drops" :class="{loss:firstLoss}">
          <summary>
            <template v-if="reverses">再降 {{reverses.dropPercent}}% 会少用 {{reverses.lost.length}} 张券，较同降幅无券量多付 {{money(-reverses.netSavingCents)}}</template>
            <template v-else-if="firstLoss">再降 {{firstLoss.dropPercent}}% 会少用 {{firstLoss.lost.length}} 张券，预计券后 {{money(firstLoss.payCents)}}
              <template v-if="firstLoss.payCents>quote.payCents">，反而多付 {{money(firstLoss.payCents-quote.payCents)}}</template>
            </template>
            <template v-else>降价模拟{{quote.discountCents?' · 未发现失券':''}}</template>
          </summary>
          <div v-for="s in quote.scenarios" :key="s.dropPercent">
            <b>降 {{s.dropPercent}}%</b><span>券后 {{money(s.payCents)}}</span>
            <span v-if="s.netSavingCents!=null" :class="{warn:s.netSavingCents<0}">较同降幅无券量{{net(s.netSavingCents)}}</span>
            <span v-if="s.lost.length" class="warn">{{s.lost.map(c=>(c.brand||'券')+' '+c.id+' 差 '+money(c.gapCents)).join('、')}}</span>
            <small v-else>未失券</small>
            <div class="rollback" v-if="s.rollbackIds?.length">
              <span>按此降幅，回退 {{s.rollbackIds.length}} 张失券的增购量可少买 {{number(s.rollbackQty)}} 件，再省 {{money(s.rollbackSavingCents)}}。</span>
              <button class="link" :disabled="!!pending"
                :aria-label="'按降价 '+s.dropPercent+'% 的失券情况回退增购量'"
                @click="recalculate([...sheet.excludedIds,...s.rollbackIds],'risk')">回退增购量</button>
              <small>只调整数量，汇总仍按表内单价计算。</small>
            </div>
          </div>
        </details>
        <div class="row-title batch-heading"><h3>分批核对</h3><span>{{labels[mode]}}</span></div>
        <section v-for="b in quote.batches" :key="b.name" class="batch">
          <div class="batch-summary">
            <button class="link" @click="show('mall',b.name)">{{b.name}} · {{b.rowCount}} 行 ↘</button>
            <span>{{number(b.actual)}} 件</span>
            <span>折后 {{b.subtotalCents?money(b.subtotalCents):'—'}}</span><span>抵扣 {{b.subtotalCents?money(b.discountCents):'—'}}</span>
            <b>券后 {{b.subtotalCents?money(b.payCents):'待核价'}}</b>
          </div>
          <small v-for="c in b.applied" :key="c.id" class="applied">
            {{c.brand}} · 券号 {{c.id}}<span class="warn" v-if="mode==='simulation'&&!heldIds.has(c.id)"> · 待领取</span>
            · 计券 {{money(c.subtotalCents)}} / 满 {{money(c.thresholdCents)}} · 抵扣 {{money(c.savingCents)}}
          </small>
          <small v-for="(text,i) in b.warnings" :key="i" class="warn">{{text}}</small>
          <SheetExport :sheet="sheet" :batch="b" :file="fileRef" :disabled="!!pending"/>
        </section>
      </section>
      <p v-else class="notice">本表没有可核价的商城商品。请查看下方去向和待核事项。</p>
      <div ref="lines" tabindex="-1" class="lines">
        <div class="row-title">
          <h3>表内明细 <small role="status">{{filtered.length}} / {{sheet.rows.length}} 行</small></h3>
          <button class="link" @click="jump(overview)">返回汇总 ↑</button>
          <input type="search" v-model="search" aria-label="筛选采购表明细" placeholder="搜型号、编码、位号或券号">
        </div>
        <div class="actions line-filters">
          <button v-for="[id,label,count] in choices" :key="id" :aria-pressed="filter===id&&!batch" @click="filter=id;batch=''">{{label}} {{count}}</button>
          <button v-if="batch" class="link" @click="batch=''">{{batch}} ×</button>
        </div>
        <table class="sheet-lines" v-if="filtered.length">
          <thead><tr><th>原行 / 去向</th><th>拟用型号 / 编码</th><th>需求 → 购取</th><th>折后单价</th><th>行小计</th><th>核对事项</th></tr></thead>
          <tbody>
            <tr v-for="row in filtered.slice(0,limit)" :key="row.line" :class="{attention:warnings.has(row.line)}">
              <td>第 {{row.line}} 行<small>{{row.batch||kinds[row.kind]}}</small></td>
              <td><b>{{row.model||'型号待补'}}</b>
                <small>{{[row.code,row.brand,row.refs].filter(Boolean).join(' · ')}}</small>
                <small class="warn" v-if="modelChanged(row)">原厂号 {{row.original}} · 请核对</small>
              </td>
              <td data-caption="需求 → 购取">{{qty(row.requested)}} → {{qty(row.actual)}}
                <small v-if="row.kind==='mall'&&row.baseQty!=null">无券量 {{number(row.baseQty)}}</small>
                <small v-if="row.minimum||row.multiple">{{[row.minimum?'起购 '+number(row.minimum):'',row.multiple?'倍数 '+number(row.multiple):''].filter(Boolean).join(' · ')}}</small>
              </td>
              <td data-caption="折后单价">{{unit(row.unit)}}<small v-if="row.baseUnit!=null&&row.baseUnit!==row.unit">无券 {{unit(row.baseUnit)}}</small></td>
              <td data-caption="行小计">{{row.kind==='stock'?'—':row.amountCents?money(row.amountCents):'待核价'}}</td>
              <td>
                <small v-if="row.couponId">指定券号 {{row.couponId}}{{row.excluded?" · 已回退":""}}</small>
                <small v-if="row.stock!=null">可用 {{number(row.stock)}} 件</small>
                <small v-for="note in warnings.get(row.line)" :key="note" class="warn">{{note}}</small>
                <small v-if="row.note">{{row.note}}</small>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else>没有匹配的明细。<button class="link" @click="resetFilter">清除筛选</button></p>
        <button v-if="filtered.length>limit" class="link next" @click="limit+=30">显示更多 · 还剩 {{filtered.length-limit}} 行</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.purchase-review {font-size:var(--fs-sm); font-variant-numeric:tabular-nums; line-height:1.65; margin-top:18px; overflow-wrap:anywhere}
.purchase-review h2,.purchase-review h3 {font-size:var(--fs-base); color:var(--text); margin:0}
.purchase-review p {margin:7px 0; color:var(--text-2)}
.purchase-review small {color:var(--text-2)}
.dropzone {padding:clamp(15px,3vw,38px); margin-bottom:10px}
.dropzone b {font-size:var(--fs-base)}
.dropzone p {margin:3px 0 0}
.dropzone.over {border-color:var(--signal); background:var(--accent-soft)}
.privacy {display:block;margin:6px 0 12px}
.format {max-width:68em; margin-top:16px}
summary {cursor:pointer; color:var(--ink); font-weight:550}
.sheet-picker {padding-top:14px; border-top:var(--bd)}
.sheet-picker select {width:min(300px,100%); text-overflow:ellipsis}
.sheet-sources {gap:6px 24px; margin-top:8px}
.sheet-sources .link,.line-filters button,.coupon-list label {min-height:28px; white-space:normal}
.plan,.lines {margin-top:20px}
.row-title h3 small {margin-left:7px}
.comparison {margin:12px 0; border-block:var(--bd)}
.comparison button {width:100%; display:grid; gap:7px 14px; align-items:center; grid-template-columns:1.5fr repeat(5,minmax(0,1fr)); padding:12px 16px; text-align:right;
  font-size:var(--fs-base); font-weight:600; font-variant-numeric:tabular-nums}
.comparison button+button {border-top:var(--separator)}
.comparison .method {text-align:left; font-size:var(--fs-sm)}
.comparison button:enabled .method::before {content:""; display:inline-block; height:13px; width:13px; border:var(--bd); border-radius:50%; margin:0 8px -2px 0}
.comparison button[aria-pressed=true] .method::before {border:4px solid var(--signal)}
.comparison button[aria-pressed=true] {background:var(--accent-soft)}
.comparison button:enabled:hover {box-shadow:inset 3px 0 var(--signal)}
.comparison button:disabled {opacity:1; cursor:default}
.comparison small,.batch small {display:block}
.pay b {font:650 calc(21px * var(--scale))/1.4 var(--num);color:var(--ink)}
.coupon-plan,.price-drops,.batch-heading {margin-top:16px}
.coupon-plan {padding:12px 16px; border-radius:8px; background:var(--surface-2)}
.coupon-plan .link:first-of-type {margin-left:auto}
.coupon-list {display:grid; grid-template-columns:repeat(auto-fit,minmax(min(244px,100%),1fr)); gap:6px 16px; margin-top:10px}
.coupon-list small {display:block; font-variant-numeric:tabular-nums}
.coupon-list strong {font-weight:600}
.coupon-list .coupon-state {display:inline-block; color:var(--text-2); font-weight:400; font-size:var(--fs-xs)}
.coupon-list label {display:flex; gap:8px; align-items:flex-start; cursor:pointer; padding:5px 4px; border-radius:6px}
.coupon-list input {flex-shrink:0; margin-top:3px}
.coupon-list label:hover {background:var(--row-hover)}
.coupon-list label:has(:disabled) {cursor:progress}
.coupon-list label:not(:has(:checked)) {color:var(--text-2)}
.coupon-list label.low small {color:var(--warn)}
.lighter {margin-top:10px; border-top:var(--separator); padding:10px 4px 0}
.lighter span {min-width:0}
.lighter .link {flex-shrink:0}
.coupon-plan .delta {font-weight:600; color:var(--ink); margin-bottom:0}
.price-drops.loss summary {color:var(--warn)}
.price-drops>div {display:flex; flex-wrap:wrap; gap:4px 20px; padding:5px 0}
.price-drops>div b {min-width:4em}
.rollback {width:100%; display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px; padding:5px 0}
.batch-heading {color:var(--text-2); border-bottom:var(--bd); padding-block:6px}
.batch {padding:10px 0; border-bottom:var(--separator)}
.batch-summary {display:grid; align-items:baseline; grid-template-columns:minmax(0,1.6fr) repeat(4,minmax(0,1fr)); text-align:right; gap:5px 18px}
.batch-summary .link,.line-filters button {white-space:normal; overflow-wrap:anywhere}
.batch small {margin-top:4px}
.batch .batch-output {margin-top:8px}
.file-tools,.lines {scroll-margin-top:74px; outline:none}
.lines .row-title {justify-content:flex-start}
.lines .row-title input[type=search] {margin-left:auto; width:min(300px,100%)}
.line-filters {gap:5px 10px; margin:10px 0}
.line-filters button {padding:4px 8px; color:var(--text-2); border-radius:6px}
.line-filters button:hover {background:var(--row-hover)}
.line-filters button[aria-pressed=true],.line-filters .link {color:var(--ink);background:var(--accent-soft)}
.sheet-lines {table-layout:fixed}
.sheet-lines :is(th,td) {white-space:normal; overflow-wrap:anywhere; padding:10px 9px}
.sheet-lines th {top:60px; position:sticky; z-index:1}
.sheet-lines th:first-child {width:12%}
.sheet-lines th:nth-child(2) {width:23%}
.sheet-lines th:last-child {width:27%}
.sheet-lines :is(td,th):nth-child(n+3):nth-child(-n+5) {text-align:right}
.sheet-lines tr:hover td {background:var(--row-hover)}
.sheet-lines .attention td:first-child {box-shadow:inset 3px 0 var(--warn)}
.next {margin:12px 0}
@container purchase (max-width:800px){
 .comparison button {grid-template-columns:repeat(5,minmax(0,1fr)); padding:12px; gap:5px 12px; text-align:left}
 .comparison .method {grid-column:1/-1}
 .batch-summary {grid-template-columns:repeat(2,minmax(0,1fr)); gap:3px 12px; font-size:var(--fs-xs)}
 .batch-summary .link {grid-column:1/-1}
 .batch-summary>:nth-child(even) {text-align:left}
 .batch-summary>b {font-size:var(--fs-base)}
 .sheet-lines,.sheet-lines tbody {display:block}
 .sheet-lines thead {display:none}
 .sheet-lines tr {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; padding:12px; border-top:var(--separator)}
 .sheet-lines tr td {display:block; padding:0; border:0; min-width:0; text-align:left!important}
 .sheet-lines td:before {content:attr(data-caption); display:block; font-size:var(--fs-xs); color:var(--text-2)}
 .sheet-lines tr td:is(:first-child,:nth-child(2),:last-child) {grid-column:1/-1}
 .sheet-lines td:first-child small {display:inline; margin-left:10px}
 .sheet-lines .attention td:first-child {box-shadow:none}
 .sheet-lines .attention {box-shadow:inset 3px 0 var(--warn)}
 .sheet-lines td:empty {display:none}
}
@container purchase (max-width:530px){
 .dropzone {gap:11px}
 .dropzone>.ic {display:none}
 .comparison button {grid-template-columns:repeat(2,minmax(0,1fr))}
 .comparison button span:nth-child(odd):not(.method) {text-align:right}
 .comparison .budget {grid-column:1/-1; display:flex; justify-content:space-between; align-items:center; padding-top:6px; border-top:var(--bd)}
 .sheet-sources {gap:4px 16px}
 .sheet-picker .spacer {display:none}
 .sheet-picker select,.lines .row-title input[type=search] {width:100%}
 .coupon-plan,.sheet-lines tr {padding-inline:10px}
 .coupon-plan .link:first-of-type {margin:0}
 .sheet-lines tr {grid-template-columns:repeat(2,minmax(0,1fr))}
 .sheet-lines tr td:nth-child(3) {grid-column:1/-1}
}
@media(prefers-reduced-motion:no-preference){
 .comparison button,.line-filters button,.dropzone {transition:background-color .14s,border-color .14s}
}
</style>
