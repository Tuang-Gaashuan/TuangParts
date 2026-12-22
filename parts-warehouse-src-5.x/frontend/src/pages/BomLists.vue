<script setup>
import { ref, watch } from "vue";
import {get,post} from "../api.js";
import {state,toast,go,ask,changed} from "../state.js";
import {openBom,createBom,stamp} from "../flows.js";
const items=ref([]), remaining=ref({}),copies=ref({});
async function load(){
  try{
    const r=await get("/api/boms");items.value=r.items;remaining.value=r.remaining;
    for(const i of r.items) copies.value[i.id]=i.copies;
  }catch{}
}
watch(()=>state.dataVersion,load,{immediate:true});
async function del(b){
 if(!await ask("删除项目「"+b.name+"」？库存和账本会保留。",{danger:true,okText:"删除"})) return;
 try{await post("/api/boms/delete",{id:b.id,revision:b.revision});changed();toast("已删除项目")}catch{}
}
</script>
<template>
<section>
  <div class="page-title"><div><h1>BOM 项目</h1><p>保存单板用量，按本次计划套数核料。预留后，其他项目只能使用剩余库存。</p></div>
  <button class="btn btn-blue" @click="createBom"><svg class="ic"><use href="#i-plus"/></svg>新建项目</button></div>
  <div v-if="Object.keys(remaining).length" class="panel breathing">
    <div class="row-title"><h2>待补领</h2><small>按缺少的总数继续领用</small></div>
    <div v-for="(b,k) in remaining" :key="k" class="line">
      <div><b>{{b.name}}</b><small>{{stamp(b.time)}} · {{b.items.length}} 行未领</small></div>
      <button class="btn btn-sm" @click="go('outbound',{bom:{...b,remaining:k,copies:1}})">继续领料</button>
    </div>
  </div>
  <div class="panel">
    <div class="row-title"><h2>全部项目 <small>{{items.length}}</small></h2></div>
    <div v-if="items.length" class="scroll-x">
      <table class="flat"><thead><tr><th>项目名称</th><th>物料行</th><th>已预留</th><th>最后修改</th><th>计划套数</th><th>操作</th></tr></thead>
        <tbody><tr v-for="b in items" :key="b.id">
          <td><button class="link strong" @click="openBom(b,copies[b.id])">{{b.name}}</button><small>{{b.source}}</small></td>
          <td class="numeric">{{b.count}}</td><td><span v-if="b.held" class="tag green">{{b.held}} 件</span><span v-else>—</span></td>
          <td>{{stamp(b.updated_at||b.created_at)}}</td>
          <td><input v-model.number="copies[b.id]" type="number" aria-label="计划套数" min="1" class="short" :disabled="!!b.held"></td>
          <td><div class="actions"><button class="btn btn-sm" @click="openBom(b,copies[b.id])">打开核料</button>
          <button class="btn btn-sm btn-ghost" :disabled="!!b.held" @click="del(b)">删除</button></div></td>
        </tr></tbody>
      </table>
    </div>
    <div v-else class="blank"><svg class="ic"><use href="#i-folder"/></svg><b>还没有保存的 BOM</b><p>支持从表格、文本和手工录入开始。</p><button class="link" @click="createBom">新建第一份 BOM →</button></div>
  </div>
</section>
</template>
