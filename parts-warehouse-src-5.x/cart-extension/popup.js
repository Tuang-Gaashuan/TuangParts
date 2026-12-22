"use strict"

const result = document.getElementById("result")
const message = document.getElementById("message")

async function capture() {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true})
  const response = await chrome.tabs.sendMessage(tab.id, "read-selected-cart", {frameId: 0})
    .catch(() => null)
  if (!response) throw new Error("请先打开立创商城购物车或「我的优惠券」。刚加载扩展时，请刷新商城页面再试。")
  if (response.error) throw new Error(response.error)
  const {cart, wallet} = response
  const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(wallet || cart))
  try {
    await chrome.downloads.download({
      url, filename: wallet ? "TuangParts/coupons-v1.json" : "TuangParts/cart-v1.json",
      conflictAction: "overwrite", saveAs: false
    })
  } catch {
    throw new Error("浏览器未允许保存文件。请检查下载设置后重试。")
  }
  if (wallet) {
    result.textContent = "本页识别到 " + wallet.rows.length + " 张品牌券"
    message.textContent = "请在 10 分钟内回 TuangParts 的「同步我的券」核对。其他页面请逐页同步。"
    return
  }
  result.textContent = cart.selectedCount + " 种 · 券前 ¥" + (cart.subtotalCents / 100).toFixed(2)
  message.textContent = "下载完成后切回已打开的「折后核价」窗口，或点「读取购物车」。文件 10 分钟内有效。"
}

capture().catch(error => {
  result.className = "error"
  result.textContent = "本次未更新"
  message.textContent = error.message
})
