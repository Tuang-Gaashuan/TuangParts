// 快速筛选已获授权的物料。只处理本机内存，不向好友服务发送搜索词。
const clean = t=>String(t||"").normalize("NFKC").replace(/[μµ]/g,"u");
const value = text=>{
 const m=clean(text).match(/^(\d+(?:\.\d+)?)\s*([pPnNuUmMkKrR]?)(\d*)(Ω|ω|欧|[oO][hH][mM]s?|[fFhH])?$/);
 if(!m||!m[2]&&!m[4]||m[3]&&(!m[2]||m[3].length>3||m[1].includes(".")))return null;
 const suffix=m[4]?.toLowerCase(),unit=m[2];
 const n=Number(m[1]+(m[3]?"."+m[3]:""));
 const cat=suffix==="h"?"L":suffix==="f"||(!suffix&&/[pPnNuU]/.test(unit))?"C":"R";
 const mult=({C:{p:1,n:1e3,u:1e6,m:1e9,"":1e12},L:{n:1,u:1e3,m:1e6,"":1e9},R:{r:1,k:1e3,m:1e-3,M:1e6,"":1}})[cat][unit==="M"?"M":unit.toLowerCase()];
 return mult==null?null:cat+":"+Math.round(n*mult*1e6)/1e6;
};
const split=t=>clean(t).replace(/(\d)\s+(?=(?:[mMunpkKrR]?(?:Ω|ω|欧|[oO][hH][mM]s?|[FfHh])|[rRkKM])(?:\s|$))/g,"$1").split(/\s+/).filter(Boolean);
export function partFilter(query){
 const words=split(query).map(t=>({q:t.toLowerCase(),v:value(t)}));
 return o=>{
  if(!words.length)return true;
  const text=clean([o.name,o.brand,o.package,o.spec,o.display,o.handle].join(" ")).toLowerCase();
  let params;
  return words.every(({q,v})=>{
   if(/^c\d{3,12}$/.test(q))return new RegExp("(?:^|[^a-z0-9_-])"+q+"(?![a-z0-9_-])").test(text);
   if(v){
    params??=split(o.name+" "+o.spec).map(value).filter(Boolean);
    const actual=params.find(k=>k[0]===v[0]);
    if(actual)return actual===v;
   }
   return text.includes(q);
  })
 }
}
