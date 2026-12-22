// 扩展和桌面端共用。只在本人点击读取时传递可见的券名、面额、使用门槛和状态。
(() => {
  "use strict"
  const member = "https://member.szlcsc.com/member/couponList.html"
  const center = "https://www.szlcsc.com/huodong.html"
  const source = location.origin + location.pathname
  if (window !== window.top || ![member, center].includes(source)) return
  const amount = text => Math.round(Number(text) * 100)
  const compact = el => el.innerText.normalize("NFKC").replace(/\s+/g, "")
  const held = /^(已领取|已领|立即使用|去使用|去下单|未使用)$/
  const used = /^(已使用|已用)$/
  const visible = el => {
    if (!el.getClientRects().length || !el.innerText) return false
    if (el.checkVisibility) return el.checkVisibility({opacityProperty:true,visibilityProperty:true})
    const style = getComputedStyle(el)
    return style.visibility === "visible" && Number(style.opacity) > 0
  }

  function readCard(node, status) {
    for (let el = node.parentElement; el && el !== document.body; el = el.parentElement) {
      if (!visible(el)) continue
      const text = compact(el)
      if (text.length > 650) break
      // 人数、已抢完、已失效、待领取不是持券证据。每个容器必须恰好一张。
      if (/已过期|已失效|未生效|已领完|已抢完|立即领取|立即抢券|去领取|不可使用|不可用|已作废|未领取/.test(text)) break
      if (/^已领(?:取)?$/.test(compact(node)) && /已领(?:取)?(?:人数|:?\d)/.test(text)) break
      const minima = [...text.matchAll(/满(?:订单金额)?¥?(\d{1,7}(?:\.\d{1,2})?)(?![\d.])元?/g)]
      if (minima.length > 1) break
      if (!minima.length) continue
      // 名称中的资格限定也参与匹配，不能把同金额的普通券当成新人券或 PLUS 券。
      const body = text.replace(minima[0][0], "|")
      const names = [...body.matchAll(/(?:(?:(?:学生认证|PLUS(?:会员)?|品牌新人|新人专享|商城新人)\||<(?:品牌新人|商城新人)>)?(\d{1,7}(?:\.\d{1,2})?)元(?!可用|可使用|使用|满)[^¥|<>]{1,80}?品牌(?:指定类目|开发板|首单)?(?:商品)?券|<[^¥|<>@]{1,30}>(\d{1,7}(?:\.\d{1,2})?)元PLUS专属券)/g)]
      if (!names.length) continue
      if (names.length !== 1 || /(?:已使用|已用)/.test(text) && /立即使用|去使用|去下单|未使用|已领取/.test(text)) break
      const title = names[0]
      if (/满|可用|使用|已领|订单|电话|账号|用户|地址|@/.test(title[0])) continue
      const face = text.match(/¥(\d{1,7}(?:\.\d{1,2})?)元?满/)
      const value = amount(title[1] || title[2])
      if (face && amount(face[1]) !== value) break
      return {name:title[0], amount:value, threshold:amount(minima[0][1]), status}
    }
  }

  function collect() {
    const cards = new Map()
    for (const el of document.querySelectorAll("a,button,span,em,i,b,strong,p,div,td,label,small")) {
      if (el.childElementCount > 3 || el.textContent.length > 48 || !visible(el)) continue
      const text = compact(el)
      const status = used.test(text) ? "used" : held.test(text) ? "held" : null
      if (!status || (source === center && /未使用|去下单/.test(text))) continue
      const row = readCard(el, status)
      if (row) cards.set(JSON.stringify(row), row)
      if (cards.size > 500) throw new Error("本页券面太多，请分批读取。")
    }
    if (!cards.size) throw new Error("本页没有可确认的已领或已用品牌券。请登录后打开「我的优惠券」，也可以在软件里粘贴券面。")
    return [...cards.values()]
  }

  const snapshot = () => ({format:"tuangparts-coupons-v1", source, capturedAt:Date.now(), rows:collect()})
  // 桌面端的局部变量仅在核对过地址后执行的包装函数中声明，官网窗口没有扩展或应用桥。
  if (typeof tuangDesktopRead !== "undefined" && tuangDesktopRead === true) {
    try { return snapshot() } catch { return null }
  }
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message !== "read-selected-cart" || sender.id !== chrome.runtime.id ||
        sender.url !== chrome.runtime.getURL("popup.html")) return false
    try {
      respond({wallet:snapshot()})
    } catch (e) { respond({error:e.message}) }
    return false
  })
})()
