// 已列采购只表示意向，不能减少实物缺口。未带来源的旧清单保留为手工数量。
const norm = v => String(v || "").normalize("NFKC").trim()
const code = it => norm(it.code).toUpperCase()
const material = r => JSON.stringify([r.name,r.brand,r.package,r.spec,code(r)].map(norm))
const refKey = r => r.kind==="bom" ? JSON.stringify([r.batchId,r.rootIndex]) : r.lowKey
const count = n => /^[1-9]\d{0,7}$/.test(String(n)) ? Number(n) : 0
export const sourceTotal = it => (it.sources || []).reduce((n,s)=>n+count(s.qty),0)

function sourceFor(r,label) {
  const fields = {label:r.label||label||"临时需求",qty:count(r.qty),material:material(r.original || r)}
  if (r.batchId && Number.isInteger(r.rootIndex))
    return {...fields,kind:"bom",batchId:r.batchId,rootIndex:r.rootIndex}
  if (r.lowKey) return {...fields,kind:"low",lowKey:r.lowKey}
  return null
}

export function listed(cart,row) {
  const ref = sourceFor(row)
  if (!ref) return 0
  return cart.reduce((n,it)=>n+(it.sources||[]).reduce((sum,s)=>
    sum+(refKey(s)===refKey(ref) && s.material===ref.material ? count(s.qty) : 0),0),0)
}

// 手工减量先消耗未关联的部分，再从末尾调减来源。增量留作手工量。
export function resizeSources(it) {
  if (!it.sources || !count(it.qty)) return
  let left = Number(it.qty)
  for (const s of it.sources) {
    s.qty = Math.min(left,count(s.qty))
    left -= s.qty
  }
  it.sources = it.sources.filter(s=>s.qty)
}

export function previewCart(cart,rows,label) {
  // 旧清单中的空白编辑行不参与项目合并。用户已改量、输入过信息或关联过来源的草稿仍保留。
  const items = JSON.parse(JSON.stringify(cart)).filter(it=>it.sources?.length ||
    ![1,"1","",null,undefined].includes(it.qty) ||
    [it.code,it.name,it.brand,it.package,it.spec,it.confirmedModel].some(v=>norm(v)))
  const byMaterial = new Map(), bySource = new Map()
  let added=0, removed=0, updated=0, replaced=0
  for (const it of items) {
    if (!count(it.qty)) {
      if (it.sources?.length) throw new Error("请先修正清单中已关联需求的采购数量")
      continue
    }
    resizeSources(it)
    byMaterial.set(material(it),it)
    for (const s of it.sources || []) bySource.set(refKey(s),{it,s})
  }
  for (const r of rows) {
    const qty=count(r.qty)
    if(!qty) throw new Error("请先核对缺料数量")
    const ref=sourceFor(r,label)
    const old=ref && bySource.get(refKey(ref))
    if(old) {
      updated++
      if(old.s.material===ref.material && !(r.original && code(r) && code(old.it)!==code(r))) {
        // 买料时可能已选具体料号。刷新原缺口时沿用该选择。
        const delta=qty-old.s.qty
        old.it.qty=Number(old.it.qty)+delta
        added+=Math.max(0,delta)
        removed+=Math.max(0,-delta)
        Object.assign(old.s,ref)
        continue
      }
      replaced++
      old.it.qty-=old.s.qty
      removed+=old.s.qty
      old.it.sources=old.it.sources.filter(s=>s!==old.s)
    }
    let it=byMaterial.get(material(r))
    if(!it) {
      it={name:r.name,brand:r.brand||"",package:r.package||"",spec:r.spec||"",code:code(r),qty:0}
      byMaterial.set(material(r),it)
      items.push(it)
    }
    added+=qty
    it.qty=Number(it.qty)+qty
    if(ref) {
      it.sources ||= []
      it.sources.push(ref)
      bySource.set(refKey(ref),{it,s:ref})
    }
  }
  if(items.some(it=>Number(it.qty)>99999999))throw new Error("合并后数量超过上限，请分批采购")
  return {items:items.filter(it=>it.qty!==0 || !it.sources),added,removed,updated,replaced}
}
