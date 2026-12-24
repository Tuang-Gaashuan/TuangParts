<script setup>
import { DESKTOP } from "../../api.js"
import { money, native } from "../../market.js"
import StudioRisk from "../../components/StudioRisk.vue"
defineProps({stage:{type:Object,required:true}, studio:Object})
</script>

<template>
  <div class="sheet breathing">
    <div class="row-title"><h2>{{stage.name}}</h2><span class="tag amber">待工作台确认</span></div>
    <p>工作台项目金额 <b class="price">{{stage.amount==null?'待核实':money(stage.amount)}}</b><template v-if="stage.estimate&&stage.amount!=null"> · 原清单单批试算 <b>{{money(stage.estimate.payCents)}}</b></template> · 未含运费</p>
    <p v-if="stage.estimate&&stage.amount!=null" class="hint">项目按工作台阶梯价计算。单批试算按原清单的实购量和本机已领券计算，最终以商城结算为准。</p>
    <button v-if="DESKTOP&&studio?.release?.kind==='desktop'" class="btn btn-sm" @click="native('studio-window').catch(()=>{})">打开工作台确认</button>
    <p class="hint">请在 PartsStudio 打开同名项目，点击「外部 Agent 方案」复核并应用。实物到货后再登记收货。没有提交商城订单。</p><p v-if="stage.topupApplied" class="good">已在 PartsStudio 内应用自动凑券预览。</p><p v-else-if="stage.topupNote" class="hint">{{stage.topupNote}}</p><p v-if="stage.warning" class="warn">{{stage.warning}}</p>
    <StudioRisk :plan="stage" :key="stage.preview"/>
  </div>
  <div class="table-wrap"><table><thead><tr><th>料号</th><th>需求</th><th>起购 / 倍数</th><th>配单量</th><th>历史库存</th><th>小计</th></tr></thead>
    <tbody><tr v-for="it in stage.items" :key="it.itemId"><td>{{it.model}}<small>{{it.code}} · {{it.package}} · {{it.brand}}</small></td><td>{{it.requestedQuantity}}</td><td>{{it.minimumQuantity}} / {{it.quantityMultiple}}</td><td class="strong">{{it.actualQuantity}}</td><td :class="{warn:it.stock<it.actualQuantity}">{{it.stock}}</td><td>{{money(it.amountCents)}}</td></tr></tbody>
  </table></div>
</template>
