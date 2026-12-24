import { computed, ref, watch } from "vue"
import { state, ask, toast } from "../../state.js"
import { number } from "../../flows.js"
import { money, shortMoney } from "../../market.js"

const priority={applied:0,available:1,short:2,partial:3,sameBrand:4,orderLimit:4}
const categories=[
 ["matches","与我相关",c=>c.mark==="held"||c.mark==="public"&&!c.blocked&&(c.relevant||c.offer)],
 ["held","我已领",c=>c.mark==="held"],
 ["bargains","低门槛",c=>c.bargain&&c.eligible],
 ["all","全部品牌券",c=>!["used","ignore"].includes(c.mark)],
 ["archive","已用和忽略",c=>["used","ignore"].includes(c.mark)]
]
const focused=(c,id)=>id==="expiry"?c.mark==="held"&&c.expiring:c.offer?.status===id
function matchingLabel(c){
 const first=c.matches[0]
 if(!first)return c.categories.join(" / ")||(c.watched?"已关注品牌":c.name)
 return first.label+" · "+first.name+" × "+number(first.qty)+(first.review?"（待核对）":c.matches.length>1?" 等 "+c.matches.length+" 项":"")
}

// 列表只消费版本有效的试算，搜索、分页和详情选择属于当前缓存页。
export function useCouponList(props) {
  const q = ref(""), tab = ref(state.marketTab || "matches"), page = ref(1), per = 10
  const filter = ref("all"), focus = ref(""), qualKey = ref(null)
  const options = computed(() => new Map((props.quote?.opportunities || []).map(x => [x.key, x])))
  const source=computed(()=>(props.board?.coupons||[]).map(c=>{
   const offer=options.value.get(c.key)
   const rank=priority[offer?.status]??(c.mark==="held"&&c.expiring?5:6)
   return {...c,offer,rank}
  }).sort((a,b)=>a.rank-b.rank||(a.rank===1?b.offer.extraSavingCents-a.offer.extraSavingCents:
   a.rank===2?a.offer.gapCents-b.offer.gapCents:0)))
  const qual=computed(()=>source.value.find(c=>c.key===qualKey.value))
  const availableLines=computed(()=>{
   const c=qual.value
   if(!c?.offer||!props.quote)return []
   return props.quote.lines.filter(x=>!x.excluded&&x.couponBrandId===c.offer.brandId&&(!c.categories.length||c.categories.includes(x.category)))
  })
  const groups=computed(()=>categories.map(([id,title,match])=>({id,title,items:source.value.filter(match)})))
  const current=computed(()=>groups.value.find(t=>t.id===tab.value)?.items||[])
  const shortcuts=computed(()=>[["applied","已计入"],["available","领后可省"],["short","门槛未满"],["expiry","48 小时内到期"]]
   .map(([id,label])=>({id,label,count:source.value.filter(c=>focused(c,id)).length})).filter(s=>s.count||s.id===focus.value))
  const results=computed(()=>{
   const term=q.value.trim().toLowerCase()
   return current.value.filter(c=>(filter.value!=="watch"||c.watched)&&(!focus.value||focused(c,focus.value))
     &&(!term||[c.name,c.brand,c.id,...c.matches.flatMap(n=>[n.name,n.code])].join(" ").toLowerCase().includes(term)))
  })
  const items=computed(()=>results.value.slice((page.value-1)*per,page.value*per))
  watch([q,tab,filter,focus],()=>page.value=1)
  watch(()=>results.value.length,n=>{page.value=Math.min(page.value,Math.max(1,Math.ceil(n/per)))})
  function choose(id,quick="",search=""){tab.value=id;page.value=1;filter.value="all";q.value=search;focus.value=quick}
  function jump(){choose(state.marketTab||"matches")}
  watch(() => state.marketJump, jump)

  // 首次没有相关券时展示全部。后续刷新不重置用户自己选择的页签。
  watch(() => props.board.coupons.length, (n, before) => {
    if (n && !before && !props.hasCoded && tab.value === "matches" && !q.value &&
        filter.value === "all" && !focus.value && !current.value.length) choose("all")
  }, {immediate:true})

  async function mark(c,kind){
   if(kind==="held"&&!await ask([c.name,c.brand+" · 满 "+shortMoney(c.threshold)+" 减 "+shortMoney(c.amount),
     c.condition?"请确认满足「"+c.condition+"」，且这张券已在本人立创账号中领取、尚未使用。":"请确认这张券已在本人立创账号中领取、尚未使用。",
     "只在本机标为已领，对应的估算会更新。"].join("\n"),{okText:"确认已领"}))return
   if(await props.save({key:c.key,mark:kind,qualified:kind==="held"&&!!c.condition})){
     qualKey.value=null
     if(focus.value&&!results.value.length)focus.value=""
     toast(c.brand+" · "+({held:"已记录持券",public:"已恢复为公开券",used:"已标为已用，可在已用和忽略中恢复",ignore:"已忽略，可在已用和忽略中恢复"})[kind])
   }
  }
  function losesShipping(offer){
   return offer.status==="available"&&props.quote.reachesShippingAmount&&
      props.quote.payCents-offer.extraSavingCents<props.quote.shippingThresholdCents
  }
  function verdict(c){
   if(c.mark==="ignore"||c.mark==="used")return "不参与试算"
   if(c.blocked)return c.blocked
   if(props.board.stale||c.offer?.status==="stale")return "刷新活动后核对"
   if(c.condition&&c.mark==="public")return "需确认"+c.condition
   const x=c.offer
   if(x){
    if(x.status==="applied")return (props.quote.complete?"已计入 ":"已核行抵扣 ")+money(x.savingCents)
    if(x.status==="available")return (x.replacesKey?"换券多省 ":"领后可省 ")+money(x.extraSavingCents)
    if(x.status==="short")return (props.quote.complete?"还差 ":"已核行差 ")+money(x.gapCents)
    if(x.status==="sameBrand")return "同品牌已选更优或等额券"
    if(x.status==="orderLimit")return "已选其他 5 张券"
    return "待核完整清单"
   }
   if(props.quote){
    const brand=props.quote.lines.filter(x=>x.couponBrandId&&x.couponBrandId===String(c.brandId))
    if(brand.length)return brand.every(x=>x.excluded)?"商品已排除":"类目未匹配"
   }
   return matchingLabel(c)
  }
  return { q, tab, page, per, filter, focus, qualKey, qual, options, availableLines,
    groups, current, shortcuts, results, items, choose, mark, matchingLabel, verdict, losesShipping }
}
