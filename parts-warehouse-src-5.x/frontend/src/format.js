import { requestId } from "./shareTerms.js"

export const clone = (d) => JSON.parse(JSON.stringify(d));
export const newId = requestId;
export const quantity = v => /^[1-9]\d{0,7}$/.test(String(v));
export const number = v => Number(v || 0).toLocaleString("zh-CN");
export const stamp = t => String(t || "").replace("T"," ").slice(0,16);
export const partText = it => [it.brand, it.package, it.spec].filter(Boolean).join(" · ");
export const localTime=t=>t?new Date(t*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}):"";
