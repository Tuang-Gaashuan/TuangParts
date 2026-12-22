import assert from "node:assert/strict"
import {listed,previewCart,resizeSources} from "../frontend/src/cartSources.js"

const row={name:"10k",package:"0603",spec:"1%",qty:6,batchId:"p1",rootIndex:0}
const start=[{name:"10k",package:"0603",spec:"1%",qty:2}]
const placeholder={name:"",brand:"",package:"",spec:"",code:"",qty:1}
assert.deepEqual(previewCart([placeholder],[row],"样板").items,previewCart([],[row],"样板").items)
assert.equal(previewCart([{...placeholder,qty:3}],[row],"样板").items.length,2)
assert.equal(previewCart([{...placeholder,spec:"待核"}],[row],"样板").items.length,2)
const first=previewCart(start,[row],"主板")
assert.equal(first.items[0].qty,8)
assert.equal(first.added,6)
assert.equal(listed(first.items,row),6)
assert.equal(listed(first.items,{...row,spec:"5%"}),0)
assert.equal(start[0].qty,2)
const again=previewCart(first.items,[row],"主板")
assert.equal(again.added,0)
assert.deepEqual(again.items,first.items)
const twice=previewCart(again.items,[{...row,batchId:"p2"}],"主板")
assert.equal(twice.items[0].qty,14)
assert.equal(twice.items[0].sources.length,2)
const lower=previewCart(twice.items,[{...row,qty:3}],"主板")
assert.equal(lower.items[0].qty,11)
assert.equal(lower.removed,3)
const moved=previewCart(lower.items,[{...row,spec:"5%"}],"主板")
assert.deepEqual(moved.items.map(i=>i.qty),[8,6])
assert.equal(moved.replaced,1)
const coded=previewCart([], [{...row,original:row,code:"C12345",brand:"甲厂"}],"主板")
assert.deepEqual(previewCart(coded.items,[row],"主板").items,coded.items)
const other=previewCart(coded.items,[{...row,original:row,code:"C22222",brand:"乙厂"}],"主板")
assert.equal(other.items[0].code,"C22222")
assert.equal(other.items.length,1)
const it=twice.items[0]
it.qty=9
resizeSources(it)
assert.deepEqual(it.sources.map(s=>s.qty),[6,3])
const low={name:"1k",qty:8,lowKey:"slot-a"}
const replenished=previewCart([],[low],"补货")
assert.equal(previewCart(replenished.items,[low],"补货").added,0)
assert.equal(previewCart(replenished.items,[{...low,lowKey:"slot-b"}],"补货").added,8)
console.log("PASS cart sources, quantity updates, changed specs, explicit part choices, manual stock and two bins")
