// 扩展按次读取当前页。独立桌面窗口只在个人券包核对可见券面和翻页控件。
(() => {
  "use strict"
  const member = "https://member.szlcsc.com/member/couponList.html"
  const center = "https://www.szlcsc.com/huodong.html"
  const source = location.origin + location.pathname
  if (window !== window.top || ![member, center].includes(source)) return
  const desktop = typeof tuangDesktopRead !== "undefined"
  if (desktop && source !== member) return
  const amount = text => Math.round(Number(text) * 100)
  const compact = el => el.innerText.normalize("NFKC").replace(/\s+/g, "")
  const held = /^(已领取|已领用|已领|立即使用|去使用|去下单|可使用|去选购|未使用|马上使用)$/
  const used = /^(已使用|已用)$/
  const visible = el => {
    if (!el.getClientRects().length) return false
    if (el.checkVisibility) return el.checkVisibility({opacityProperty:true,visibilityProperty:true})
    const style = getComputedStyle(el)
    return style.visibility === "visible" && Number(style.opacity) > 0
  }

  const excluded = /已过期|已失效|未生效|已领完|已抢完|已领(?:取)?(?:人数|:?\d)|立即领取|立即抢券|去领取|不可使用|不可用|已作废|未领取|尚未使用过|已用完/
  const cardSelector = ".lc-member-coupon-item,article,section,li,tr,.coupon-item,.coupon-card,.couponItem,.coupon-box,[data-coupon]"
  function readCard(node, status, skipped) {
    for (let el = node.parentElement; el && el !== document.body; el = el.parentElement) {
      if (!visible(el)) continue
      const text = compact(el)
      if (text.length > 650) break
      // 人数、已抢完、已失效、待领取不是持券证据。每个容器必须恰好一张。
      if (excluded.test(text)) break
      const minima = [...text.matchAll(/满(?:订单金额)?¥?(\d{1,7}(?:\.\d{1,2})?)(?![\d.])元?/g)]
      if (minima.length > 1) break
      if (!minima.length) {
        if (el.matches(cardSelector) && /券/.test(text)) { skipped.add(el); break }
        continue
      }
      // 名称中的资格限定也参与匹配，不能把同金额的普通券当成新人券或 PLUS 券。
      const body = text.replace(minima[0][0], "|")
      const names = [...body.matchAll(/(?:(?:(?:学生认证|PLUS(?:会员)?|品牌新人|新人专享|商城新人)\||<(?:品牌新人|商城新人)>)?(\d{1,7}(?:\.\d{1,2})?)元(?!可用|可使用|使用|满)[^¥|<>]{1,80}?品牌(?:指定类目|开发板|首单|专享|优惠|满减|元器件)?(?:商品)?券|<[^¥|<>@]{1,30}>(\d{1,7}(?:\.\d{1,2})?)元PLUS专属券)/g)]
      if (!names.length && !el.matches(cardSelector)) continue
      if (names.length !== 1 || /已使用|已用/.test(text) && /立即使用|去使用|马上使用|去下单|去选购|未使用|已领/.test(text)) {
        skipped.add(el); break
      }
      const title = names[0]
      if (/满|可用|使用|已领|订单|电话|账号|用户|地址|@|\d{11}/.test(title[0]) ||
          /学生认证|PLUS(?:会员)?|品牌新人|新人专享|商城新人/i.test(body.replace(title[0], ""))) {
        skipped.add(el); break
      }
      const face = text.match(/¥(\d{1,7}(?:\.\d{1,2})?)元?满/)
      const value = amount(title[1] || title[2])
      if (!value || (face && amount(face[1]) !== value)) { skipped.add(el); break }
      return {name:title[0], amount:value, threshold:amount(minima[0][1]), status}
    }
  }

  function collect(skipped) {
    const cards = new Map()
    const official = source === member ? shown(".lc-member-coupon-item") : []
    const choices = "a,button,span,em,i,b,strong,p,div,td,label,small"
    const nodes = official.length ? official.flatMap(c => [...c.querySelectorAll(choices)]) : document.querySelectorAll(choices)
    const seen = new Set()
    for (const el of nodes) {
      if (el.childElementCount > 3 || el.textContent.length > 48 || !visible(el)) continue
      const text = compact(el)
      const status = used.test(text) ? "used" : held.test(text) ? "held" : null
      if (!status || (source === center && /未使用|去下单/.test(text))) continue
      if (el.closest('[role="tab"],.el-tabs__item,.tabs,.pagination')) continue
      const owner = el.closest(".lc-member-coupon-item")
      if (owner && seen.has(owner)) continue
      const row = readCard(el, status, skipped)
      if (row) {
        cards.set(JSON.stringify(row), row)
        if (owner) seen.add(owner)
      }
      if (cards.size > 500) throw new Error("本页券面太多，请分批读取。")
    }
    for (const item of official) {
      if (!seen.has(item) && !excluded.test(compact(item))) skipped.add(item)
    }
    return [...cards.values()]
  }

  // 个人券包还会列出运费券、工业品券和不能关联到唯一品牌的商品券。
  // 只返回这些分类的数量。不将它们套到元器件品牌或估算抵扣。
  function others(skipped) {
    const counts = {}
    for (const item of skipped) {
      if (!item.matches(".lc-member-coupon-item")) continue
      const text = compact(item)
      if (!/立即使用|去使用|未使用|已使用/.test(text) || excluded.test(text)) continue
      const kind = text.includes("运费券") ? "shipping" : text.includes("工业品券") ? "industrial" :
        /商品券/.test(text) && !/品牌|PLUS专属/.test(text) ? "product" : ""
      if (kind) {
        counts[kind] = (counts[kind] || 0) + 1
        skipped.delete(item)
      }
    }
    return counts
  }

  const snapshot = rows => ({format:"tuangparts-coupons-v1", source, capturedAt:Date.now(), rows})
  const shown = selector => [...document.querySelectorAll(selector)].filter(visible)

  function pagination() {
    const container = '.pagination,.el-pagination,.pager,.paging,.page-bar,.page-box,.ant-pagination,.layui-laypage,nav[aria-label*="分页"]'
    const bars = shown(container).filter(el => !el.parentElement.closest(container))
    const uncertain = {page:0, next:"uncertain"}
    if (!bars.length) {
      const more = shown('a,button,[role="button"]').some(el => /^(下一页|加载更多|查看更多优惠券)$/.test(compact(el)))
      return more ? uncertain : {page:0, next:"end"}
    }
    if (bars.length !== 1) return uncertain
    const bar = bars[0]
    const number = bar.querySelector('[aria-current="page"],.active,.is-active,.current,.layui-laypage-curr,.ant-pagination-item-active')
    const page = number && /^\d{1,4}$/.test(compact(number)) ? Number(compact(number)) : 0
    const last = [...bar.querySelectorAll(".ant-pagination-item")].filter(visible).at(-1)
    const totalPages = last && /^\d{1,4}$/.test(compact(last)) ? Number(compact(last)) : 0
    const controls = [...bar.querySelectorAll('a,button,[role="button"]')].filter(el => {
      if (!visible(el)) return false
      const label = compact(el) || (el.getAttribute("aria-label") || el.title || "").trim()
      const antNext = el.matches('.ant-pagination > li.ant-pagination-next > button.ant-pagination-item-link')
      return (antNext && !compact(el)) || /^下一页[›»>]*$/.test(label) || (el.matches('.btn-next,.next,.layui-laypage-next') &&
        /^([›»>]|Next( page)?|下一页)?$/i.test(label))
    })
    if (controls.length !== 1) return {page, next:"uncertain"}
    const control = controls[0]
    if (control.closest('[disabled],[aria-disabled="true"],.disabled,.is-disabled,.ant-pagination-disabled,.layui-disabled'))
      return {page, totalPages, next:"end"}
    if (control.closest("form") || control.hasAttribute("form") || control.hasAttribute("download") ||
        (control.target && control.target !== "_self")) return uncertain
    if (control.hasAttribute("href")) {
      const href = control.getAttribute("href").trim()
      if (href && href !== "#" && !/^javascript:void\(0\);?$/i.test(href)) {
        let url
        try { url = new URL(href, location.href) } catch { return uncertain }
        if (url.origin + url.pathname !== member || url.username || url.password || url.hash ||
            ![...url.searchParams].some(([k,v]) => /^(page|pageNo|pageNum|pageIndex|currentPage)$/i.test(k)
              && /^\d{1,4}$/.test(v) && (!page || Number(v) === page+1))) return uncertain
      }
    }
    return {page, totalPages:totalPages > page ? totalPages : 0, next:"more", control}
  }

  function inspect() {
    if (shown('.login-init-card,.scan-login,input[type="password"]').length) return {state:"login"}
    if (document.readyState !== "complete" ||
        shown('[aria-busy="true"],.el-loading-mask,.ant-spin-spinning,.loading-mask,.skeleton').length)
      return {state:"waiting"}
    const skipped = new Set()
    const rows = collect(skipped)
    if (!rows.length && !skipped.size) {
      const empty = shown("div,p,section,span,li,td").some(el => el.textContent.length < 45 &&
        /^(?:暂无|暂时没有|还没有|您还没有|没有)(?:任何|可用的?|未使用的?|符合条件的?)?优惠券[!。~]*$/.test(compact(el)))
      return {state:empty ? "empty" : "waiting"}
    }
    const other = others(skipped)
    const {page, totalPages=0, next, control} = pagination()
    // 只比较可见的券面和页码。窗口再次核对后才允许点一次明确的「下一页」。
    let stamp = 0
    for (const c of JSON.stringify([rows, skipped.size, other, page, totalPages, next]))
      stamp = (Math.imul(stamp, 31) + c.charCodeAt(0)) >>> 0
    if (tuangDesktopRead.next != null) {
      if (control && stamp === tuangDesktopRead.next) { control.click(); return {advanced:true} }
      return {advanced:false}
    }
    const result = {state:"ready", page, totalPages, next, stamp, skipped:skipped.size, other}
    if (rows.length) result.snapshot = snapshot(rows)
    return result
  }
  if (desktop) {
    try { return inspect() } catch { return {state:"failed"} }
  }
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message !== "read-selected-cart" || sender.id !== chrome.runtime.id ||
        sender.url !== chrome.runtime.getURL("popup.html")) return false
    try {
      const skipped = new Set()
      const rows = collect(skipped)
      if (!rows.length) throw new Error("本页没有可确认的已领或已用品牌券。请登录后打开「我的优惠券」，也可以在软件里粘贴券面。")
      const other = others(skipped)
      const {page, next} = pagination()
      const heldCount = rows.filter(r => r.status === "held").length
      const usedCount = rows.length - heldCount
      respond({
        wallet: snapshot(rows),
        meta: {heldCount, usedCount, skippedCount: skipped.size, other, page, hasMore: next === "more"}
      })
    } catch (e) { respond({error:e.message}) }
    return false
  })
})()
