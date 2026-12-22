// 两个入口共用状态与交接提示。没有 mode 的历史记录沿用当时的归还约定。
export const shareStates = {
  asking:"待核对库存",requested:"等待同意",ready:"等待交接",completed:"已共享",
  borrowed:"借用中",returning:"归还待确认",returned:"已归还",cancelled:"已取消",rejected:"已拒绝"
}
export const finished = row => ["completed","returned","cancelled","rejected"].includes(row.state)
export const grantNames = ["仅联系","仅共享箱","可查有无","可看数量"]
export function availableActions(row,uid,desktop=true) {
  if (row.owner!==uid) return ({asking:["cancel"],requested:["cancel"],ready:["receive","cancel"],borrowed:["return"]})[row.state]||[]
  return ({
    asking:desktop?["direct","reject"]:["reject"],requested:["approve","reject"],
    ready:["reject"],returning:["confirm","not_yet"]
  })[row.state]||[]
}
export const needsAttention = (row,uid) => !!row.unread || (row.owner===uid
  ? ["asking","requested","returning"].includes(row.state) : row.state==="ready")
export const pickupMessage = rows => {
  const first=rows[0]
  if(!first)return ""
  const name=first.borrower_name||first.borrower_handle
  return name+" 领用了 "+first.name+" × "+first.qty+(rows.length>1?"，共 "+rows.length+" 笔新领用":"")
}
export const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("")
export const modeName = row => row.mode === "share" ? "直接共享" : "用完归还"
export const terms = row => row.mode === "share"
  ? "直接共享。对方确认收到后即完成，已交付的数量不会回到共享箱。"
  : "用完归还。对方用完后发起归还，由你核实并确认收回。"
export const receipt = row => row.mode === "share"
  ? "请核对实物。确认后本次共享完成，收到的元件不会自动写入个人库存。"
  : "请核对实物。用完后请发起归还，收到的元件不会计入个人库存。"
export const shareActions = {
  direct:"核对并共享",approve:"同意共享",reject:"拒绝申请",cancel:"取消申请",receive:"确认收到",
  return:"发起归还",confirm:"确认收回",not_yet:"尚未收到"
}
export function shareMessage(row, action) {
  if (action === "approve") return terms(row) + " 请与好友约好交接方式。"
  if (action === "receive") return receipt(row)
  if (action === "return") return "请先把这批物料交还给好友，等对方确认收回。"
  if (action === "not_yet") return "记录将回到借用中，请先与好友核实。"
  if (action === "confirm") return row.direct
    ? "请核实已收回全部实物。之后可从原仓库的共享箱放回原库位。"
    : "请核实已收回全部实物。确认后这批数量将重新开放申请。"
  if (action === "reject" || action === "cancel") {
    if (row.state === "asking") return "这笔申请未扣减库存。"
    return "仅在还没有交接实物时操作。" + (row.direct
      ? "结束后由提供方从原仓库的共享箱取回物料。" : "这批数量将重新开放申请。")
  }
  return ""
}
