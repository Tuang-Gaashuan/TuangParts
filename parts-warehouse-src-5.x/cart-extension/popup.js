"use strict"

const WALLET_URL = "https://member.szlcsc.com/member/couponList.html"
const STASH_KEY = "tuangparts-wallet-stash-v1"
const STASH_TTL = 10 * 60 * 1000
const STASH_LIMIT = 500
const OTHER_LABELS = {shipping: "运费券", industrial: "工业品券", product: "通用商品券"}

const result = document.getElementById("result")
const breakdown = document.getElementById("breakdown")
const ignored = document.getElementById("ignored")
const message = document.getElementById("message")
const stashActions = document.getElementById("stash-actions")
const stashAdd = document.getElementById("stash-add")
const stashClear = document.getElementById("stash-clear")

const rowKey = row => [row.name, row.amount, row.threshold, row.status].join("|")

function readStash() {
  try {
    const raw = localStorage.getItem(STASH_KEY)
    if (!raw) return null
    const data = JSON.parse(raw)
    if (!data || typeof data.updatedAt !== "number" || !Array.isArray(data.rows)) {
      localStorage.removeItem(STASH_KEY)
      return null
    }
    const age = Date.now() - data.updatedAt
    if (age < -5000 || age > STASH_TTL) {
      localStorage.removeItem(STASH_KEY)
      return null
    }
    return {
      updatedAt: data.updatedAt,
      pages: Number.isInteger(data.pages) && data.pages > 0 ? data.pages : 0,
      seenPages: Array.isArray(data.seenPages) ? data.seenPages.filter(x => typeof x === "string") : [],
      rows: data.rows
    }
  } catch {
    try { localStorage.removeItem(STASH_KEY) } catch {}
    return null
  }
}

function writeStash(stash) {
  localStorage.setItem(STASH_KEY, JSON.stringify(stash))
}

function clearStash() {
  localStorage.removeItem(STASH_KEY)
}

function pageToken(wallet, meta) {
  if (meta && Number.isInteger(meta.page) && meta.page > 0) return "p:" + meta.page
  return "r:" + wallet.rows.map(rowKey).sort().join(";")
}

async function downloadJson(data, filename) {
  const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(data))
  try {
    await chrome.downloads.download({url, filename, conflictAction: "overwrite", saveAs: false})
  } catch {
    throw new Error("浏览器未允许保存文件。请检查下载设置后重试。")
  }
}

function renderMeta(wallet, meta) {
  const heldCount = meta && typeof meta.heldCount === "number"
    ? meta.heldCount
    : wallet.rows.filter(r => r.status === "held").length
  const usedCount = meta && typeof meta.usedCount === "number"
    ? meta.usedCount
    : wallet.rows.length - heldCount
  breakdown.textContent = "已领 " + heldCount + " 张 · 已用 " + usedCount + " 张"
  breakdown.hidden = false

  const parts = []
  const other = (meta && meta.other && typeof meta.other === "object") ? meta.other : {}
  for (const [kind, label] of Object.entries(OTHER_LABELS)) {
    if (other[kind] > 0) parts.push(label + " " + other[kind] + " 张")
  }
  if (meta && meta.skippedCount > 0) parts.push("其他 " + meta.skippedCount + " 张")
  if (parts.length) {
    ignored.textContent = "已忽略 " + parts.join(" · ")
    ignored.hidden = false
  } else {
    ignored.hidden = true
  }
}

function updateStashUI(stash) {
  if (stash && stash.pages > 0) {
    stashAdd.textContent = "合并本页到暂存（已有 " + stash.pages + " 页）"
    stashClear.hidden = false
  } else {
    stashAdd.textContent = "累计本页并合并保存"
    stashClear.hidden = true
  }
}

function bindStash(wallet, meta) {
  if (wallet.source !== WALLET_URL) return
  stashActions.hidden = false
  updateStashUI(readStash())

  stashAdd.onclick = async () => {
    stashAdd.disabled = true
    try {
      const current = readStash() || {updatedAt: Date.now(), pages: 0, seenPages: [], rows: []}
      const map = new Map()
      for (const row of current.rows) map.set(rowKey(row), row)
      for (const row of wallet.rows) map.set(rowKey(row), row)
      if (map.size > STASH_LIMIT) {
        throw new Error("暂存已超过 " + STASH_LIMIT + " 张，请先回软件核对后再清空暂存。")
      }
      const token = pageToken(wallet, meta)
      const seenPages = current.seenPages.includes(token) ? current.seenPages : [...current.seenPages, token]
      const mergedRows = [...map.values()]
      const payload = {
        format: wallet.format,
        source: wallet.source,
        capturedAt: Date.now(),
        rows: mergedRows
      }
      await downloadJson(payload, "TuangParts/coupons-v1.json")
      const nextStash = {updatedAt: payload.capturedAt, pages: seenPages.length, seenPages, rows: mergedRows}
      writeStash(nextStash)
      updateStashUI(nextStash)
      message.textContent = "已合并 " + nextStash.pages + " 页 · 共 " + mergedRows.length +
        " 张品牌券，翻完最后一页切回 TuangParts 一次核对。"
    } catch (error) {
      message.textContent = error.message
    } finally {
      stashAdd.disabled = false
    }
  }

  stashClear.onclick = () => {
    clearStash()
    updateStashUI(null)
    message.textContent = "已清空暂存。当前仍保留本页券面，可重新累计合并。"
  }
}

async function capture() {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true})
  const response = await chrome.tabs.sendMessage(tab.id, "read-selected-cart", {frameId: 0})
    .catch(() => null)
  if (!response) throw new Error("请先打开立创商城购物车或「我的优惠券」。刚加载扩展时，请刷新商城页面再试。")
  if (response.error) throw new Error(response.error)
  const {cart, wallet, meta} = response
  await downloadJson(wallet || cart, wallet ? "TuangParts/coupons-v1.json" : "TuangParts/cart-v1.json")
  if (wallet) {
    result.textContent = "本页识别到 " + wallet.rows.length + " 张品牌券"
    renderMeta(wallet, meta)
    message.textContent = "请在 10 分钟内回 TuangParts 的「同步我的券」核对。多页可点下方按钮合并。"
    bindStash(wallet, meta)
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
