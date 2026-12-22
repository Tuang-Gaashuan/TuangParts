<script setup>
import { computed, ref, watch, onActivated } from "vue";
import {get,post} from "../api.js";
import {state,toast,ask,changed} from "../state.js";
import {openBom,createBom,stamp,quantity,number} from "../flows.js";
import "../styles/project-polish.css";
const hasPending=id=>Object.values(remaining.value).some(b=>b.projectId===id);
const items=ref([]), remaining=ref({}),copies=ref({});
const loading=ref(false), error=ref(""), loaded=ref(false), query=ref(""), pendingDelete=ref("");
const term=computed(()=>query.value.trim().toLocaleLowerCase());
const matches=(b,batch="")=>[b.name,b.source,b.batchId||batch].some(x=>String(x||"").toLocaleLowerCase().includes(term.value));
const projects=computed(()=>items.value.filter(b=>matches(b)));
const tasks=computed(()=>Object.entries(remaining.value).filter(([k,b])=>matches(b,k)).sort((a,b)=>String(b[1].time).localeCompare(String(a[1].time))));
let version=0;
async function load(){
  const n=++version;
  loading.value=true;error.value="";
  try{
    const r=await get("/api/boms",null,{quiet:true});
    if(n!==version)return;
    const old=new Map(items.value.map(i=>[i.id,i]));
    for(const i of r.items){
      const prev=old.get(i.id);
      if(!prev||i.held||prev.held||i.revision!==prev.revision)copies.value[i.id]=i.copies;
    }
    items.value=r.items;remaining.value=r.remaining;loaded.value=true;
  }catch(e){if(n===version)error.value=e.message}
  finally{if(n===version)loading.value=false}
}
onActivated(load);
watch(()=>state.dataVersion,()=>{if(state.page==="boms")load()});
function start(b){
 if(!b.excelConflictCount&&!quantity(copies.value[b.id]))return;
 openBom(b,copies.value[b.id]);
}
async function del(b){
 if(pendingDelete.value||!await ask("删除项目「"+b.name+"」？库存和账本会保留。"+(hasPending(b.id)?"待补领批次仍可继续领料。":""),{danger:true,okText:"删除"})) return;
 pendingDelete.value=b.id;
 try{await post("/api/boms/delete",{id:b.id,revision:b.revision});changed();toast("已删除项目")}
 catch(e){error.value=e.message}
 finally{pendingDelete.value=""}
}
</script>
<template>
<section class="project-list" :aria-busy="loading">
  <div class="page-title"><div><h1>BOM 项目</h1><p>继续上次的补领，或按单板用量新开一批。</p></div>
    <div class="actions">
      <input v-model="query" class="project-search" type="search" aria-label="搜索项目或批次" placeholder="搜索项目或批次" @keydown.esc="query=''">
      <button class="btn" :disabled="loading" @click="load">刷新</button>
      <button class="btn btn-blue" @click="createBom"><svg class="ic"><use href="#i-plus"/></svg>新建项目</button>
    </div>
  </div>
  <div v-if="error" role="alert" class="notice">{{error}} {{loaded?"当前保留上次列表。":""}} <button class="link" @click="load" :disabled="loading">重新读取</button></div>
  <p v-if="loading&&!loaded" role="status" class="hint">正在读取项目…</p>
  <div v-if="tasks.length" class="panel breathing project-pending">
    <div class="row-title"><h2>待补领 <small>{{tasks.length}} 批</small></h2><small>打开后核对最新库存</small></div>
    <div v-for="[k,b] in tasks" :key="k" class="line">
      <div><b>{{b.name}}</b><small><span class="batch-ref" :title="b.batchId||k">批次 {{(b.batchId||k).slice(-6)}}</span> · {{stamp(b.time)}}</small></div>
      <div class="pending-total"><b class="numeric">{{b.outstanding?'未领 '+number(b.outstanding)+' 件':'待结单'}}</b><small>{{b.items.length}} 行<span v-if="b.friendQty"> · 好友实领 {{number(b.friendQty)}} 件</span></small></div>
      <button class="btn btn-sm" @click="openBom({remaining:k})">继续领料</button>
    </div>
  </div>
  <div class="panel" v-if="loaded">
    <div class="row-title"><h2>{{term?"匹配项目":"全部项目"}} <small>{{projects.length}}</small></h2><small v-if="items.some(i=>i.held)">已预留项目需先释放，才能改套数或删除</small></div>
    <div v-if="projects.length" class="scroll-x">
      <table class="flat project-table"><thead><tr><th>项目名称</th><th>物料行</th><th>已预留</th><th>最后修改</th><th>计划套数</th><th>操作</th></tr></thead>
        <tbody><tr v-for="b in projects" :key="b.id">
          <td><button class="link strong" @click="start(b)" :disabled="!b.excelConflictCount&&!quantity(copies[b.id])">{{b.name}}</button><small>{{b.source}}</small><small class="warn" v-if="b.excelConflictCount">表格有 {{b.excelConflictCount}} 处差异，点击核对</small>
            <small v-else-if="hasPending(b.id)">上次未领的数量保留在待补领批次中</small></td>
          <td class="numeric" data-caption="物料">{{b.count}} 行</td><td data-caption="预留"><span v-if="b.held" class="tag green">{{b.held}} 件</span><span v-else>—</span></td>
          <td data-caption="修改">{{stamp(b.updated_at||b.created_at)}}</td>
          <td data-caption="计划套数"><input v-model.number="copies[b.id]" type="number" aria-label="计划套数" min="1" class="short" :disabled="!!b.held||!!b.excelConflictCount" :aria-invalid="!quantity(copies[b.id])" @keydown.enter.prevent="start(b)">
            <small v-if="!quantity(copies[b.id])" class="warn">请输入正整数</small></td>
          <td><div class="actions"><button class="btn btn-sm" :disabled="!b.excelConflictCount&&!quantity(copies[b.id])" @click="start(b)">{{b.excelConflictCount?"核对表格":!b.held&&hasPending(b.id)?"另开一批":"打开核料"}}</button>
          <button class="btn btn-sm btn-ghost" :title="b.held?'请先释放预留':''" :disabled="!!b.held||!!pendingDelete" @click="del(b)">删除</button></div></td>
        </tr></tbody>
      </table>
    </div>
    <div v-else-if="term" class="blank"><b>未找到匹配项目</b><button class="link" @click="query=''">清空搜索</button></div>
    <div v-else class="blank"><svg class="ic"><use href="#i-folder"/></svg><b>还没有保存的 BOM</b><p>支持从表格、文本和手工录入开始。</p><button class="link" @click="createBom">新建第一份 BOM →</button></div>
  </div>
</section>
</template>
