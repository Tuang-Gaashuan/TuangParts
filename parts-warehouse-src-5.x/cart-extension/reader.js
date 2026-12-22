// 内容脚本只响应扩展自身的弹窗。商品编号、数量和小计来自三列，绝不把划线价或应付总额分摊给商品。
(() => {
  "use strict"
  const source = "https://cart.szlcsc.com/cart/display.html"
  const retry = "请等购物车计算完成后重试。"
  const layout = "无法识别完整的购物车明细。请展开商品分组，或到工作台手动核价。"
  const rowSelector = 'ul[id^="product-item-"]'

  function requireValue(valid, message = layout) {
    if (!valid) throw new Error(message)
  }

  function one(node, selector) {
    const matches = node.querySelectorAll(selector)
    requireValue(matches.length === 1)
    return matches[0]
  }

  function integer(raw) {
    requireValue(/^(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(raw))
    return Number(raw.replaceAll(",", ""))
  }

  function cents(raw) {
    const match = /^[￥¥]\s*([\d,]+)(?:\.(\d{1,2}))?$/.exec(raw.trim())
    requireValue(match)
    const amount = integer(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0"))
    requireValue(Number.isSafeInteger(amount) && amount > 0, "赠品和零金额行请分开核对。")
    return amount
  }

  function selectedRows() {
    const rows = []
    const codes = new Set()
    for (const item of document.querySelectorAll(rowSelector)) {
      const cells = item.children
      requireValue(cells.length === 8 && [...cells].every(cell => cell.tagName === "LI"))
      const box = one(cells[0], 'input[type="checkbox"]')
      requireValue(!box.indeterminate, retry)
      if (!box.checked) continue
      requireValue(!box.disabled && /^现货/.test(cells[4].innerText.trim()), "请仅勾选可购买的现货商品。")
      const code = cells[1].innerText.trim().split(/\s+/)[0]
      requireValue(/^C\d{3,12}$/.test(code))
      requireValue(!codes.has(code), code + " 有多行，请每次只勾选其中一行。")
      codes.add(code)
      const field = one(cells[5], 'input[type="text"],input[type="number"]')
      requireValue(!field.disabled && field.getAttribute("aria-invalid") !== "true", retry)
      const qty = integer(field.value.trim())
      const amountCents = cents(cells[6].innerText)
      requireValue(qty > 0 && qty <= 10000000 && amountCents <= 1000000000)
      rows.push({code, qty, amountCents})
      requireValue(rows.length <= 100, "每批最多核价 100 行，请分批勾选。")
    }
    requireValue(rows.length, "请在购物车勾选要核价的一批现货商品。")
    return rows
  }

  function totals() {
    // 只在结算栏内识别已选种数和应付金额。缺少合计时不猜测，也不读取全页文本。
    let panel = one(document, "#accout_lcsc").parentElement
    while (panel && panel !== document.body && !panel.querySelector(rowSelector)) {
      const text = panel.innerText.replace(/\s/g, "")
      if (/券后|已用券|用券抵扣|优惠券(?:抵扣|减免|[:：]-?[¥￥])|红包抵扣/.test(text)) {
        throw new Error("页面已显示抵扣，无法确认券前金额。请先取消用券再核价。")
      }
      const count = [...text.matchAll(/已选中?[:：]?(\d+)种商品/g)]
      const pay = [...text.matchAll(/应付金额[:：]([￥¥][\d,.]+)/g)]
      if (count.length && pay.length) {
        requireValue(count.length === 1 && pay.length === 1)
        return {selectedCount: Number(count[0][1]), subtotalCents: cents(pay[0][1])}
      }
      panel = panel.parentElement
    }
    throw new Error("未找到完整的结算栏，" + retry)
  }

  function snapshot() {
    requireValue(location.origin + location.pathname === source && window === window.top,
      "仅支持立创商城购物车。")
    const rows = selectedRows()
    const summary = totals()
    requireValue(rows.length === summary.selectedCount &&
      rows.reduce((sum, row) => sum + row.amountCents, 0) === summary.subtotalCents,
      "已选种数或商品小计与结算栏不符。请核对跨页商品、优惠和赠品后重试。")
    return {format: "tuangparts-cart-v1", source, rows, ...summary}
  }

  async function read() {
    const first = snapshot()
    await new Promise(resolve => setTimeout(resolve, 500))
    const second = snapshot()
    requireValue(JSON.stringify(first) === JSON.stringify(second), "购物车有变化，" + retry)
    return {...second, capturedAt: Date.now()}
  }

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message !== "read-selected-cart" || sender.id !== chrome.runtime.id ||
        sender.url !== chrome.runtime.getURL("popup.html")) return false
    read().then(cart => respond({cart}), e => respond({error: e.message}))
    return true
  })
})()
