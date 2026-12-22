// 好友码只用于同一服务内的已注册账号。不要把一段邀请链接截成 12 位。
export function friendCode(text) {
  const code = text.trim().replace(/[\s-]+/g, "").toUpperCase()
  if (!/^[A-F0-9]{12}$/.test(code)) {
    throw Error(/https?:|#invite=/i.test(text)
      ? "这是注册链接。请让新朋友打开这个链接注册，系统会自动发出好友申请。"
      : "请填写对方的 12 位好友码。注册邀请只在登录页使用。")
  }
  return code
}

// 单次邀请放在片段中。只把服务根地址交给连接设置，不保存邀请码。
export function parseInvite(text) {
  const raw = text.trim().split(/\s+/).find(s=>/^https:\/\//i.test(s))
  if (!raw) return null
  let url
  try { url = new URL(raw) } catch { throw Error("邀请地址不完整，请重新复制链接。") }
  if (url.username || url.password || url.search || url.pathname!=="/" || url.protocol!=="https:") {
    throw Error("请粘贴完整的共享站邀请链接或 HTTPS 根地址。")
  }
  const fragment = url.hash.slice(1)
  const pin = /^[a-fA-F0-9]{64}$/.test(fragment)
  const ticket = fragment.match(/^invite=([\w-]{8,120})$/)
  if (fragment && !pin && !ticket) throw Error("邀请链接不完整，请重新复制。")
  const invite = ticket?.[1] || text.match(/注册邀请码[\s：:]+([\w-]{8,120})/)?.[1] || ""
  return {server:url.origin+(pin?url.hash:""),invite}
}
