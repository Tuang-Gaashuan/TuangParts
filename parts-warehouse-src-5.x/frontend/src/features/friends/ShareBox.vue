<script setup>
import { partText } from "../../flows.js"
defineProps({ mine:Array, data:Object, busy:Boolean, error:Boolean, run:Function })
defineEmits(["publish"])
</script>

<template>
  <div class="panel">
    <div class="row-title"><h2>我的共享箱</h2><button class="btn btn-blue btn-sm" :disabled="!!error" @click="$emit('publish')">从库存转入</button></div>
    <p class="info-line">转入时从个人库存扣减。好友领用后会通知你。没有待交接或待归还的物料时，可以将剩余数量放回原库位。</p>
    <div v-for="o in mine" :key="o.id" class="line">
      <div class="spacer"><b>{{o.name}}</b><small>{{partText(o)}}</small></div>
      <span class="tag" v-if="o.direct">定向共享 · {{o.available?'待取回':'处理中'}} × {{o.total}}</span>
      <span v-else class="tag green">可用 {{o.available}} / {{o.remaining??o.total}}<template v-if="o.shared"> · 已共享 {{o.shared}}</template></span>
      <button v-if="o.local" class="btn btn-sm" :disabled="busy||o.available!==(o.remaining??o.total)||!!error||data.pending.some(p=>p.id===o.id)" @click="run('withdraw',{id:o.id},'已取回','将 '+o.name+' × '+(o.remaining??o.total)+' 放回原库位？'+(o.shared?' 已共享的 '+o.shared+' 件不计入。':''))">取回库存</button><small v-else>请从原仓库取回</small>
    </div>
    <div v-if="!mine.length" class="blank"><b>共享箱为空</b><p>从个人库存转入后，获准的好友可以直接领用，也可按权限发起申请。</p></div>
  </div>
</template>
