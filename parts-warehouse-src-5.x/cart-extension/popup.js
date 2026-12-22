"use strict"

const result = document.getElementById("result")
const message = document.getElementById("message")

async function capture() {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true})
  const response = await chrome.tabs.sendMessage(tab.id, "read-selected-cart", {frameId: 0})
    .catch(() => null)
  if (!response) throw new Error("请先打开立创商城购物车。刚加载扩展时，请刷新购物车页面再试。")
  if (response.error) throw new Error(response.error)
  const cart = response.cart
  const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(cart))
  try {
    await chrome.downloads.download({
      url, filename: "TuangParts/cart-v1.json", conflictAction: "overwrite", saveAs: false
    })
  } catch {
    throw new Error("浏览器未允许保存文件。请检查下载设置后重试。")
  }
  result.textContent = cart.selectedCount + " 种 · 券前 ¥" + (cart.subtotalCents / 100).toFixed(2)
  message.textContent = "下载完成后切回已打开的「折后核价」窗口，或点「读取购物车」。文件 10 分钟内有效。"
}

capture().catch(error => {
  result.className = "error"
  result.textContent = "本次未更新"
  message.textContent = error.message
})
