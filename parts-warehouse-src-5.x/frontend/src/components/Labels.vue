<script setup>
import {ref,onMounted,onBeforeUnmount,onActivated,onDeactivated} from "vue";
import {upload,post} from "../api.js";
import {toast,state} from "../state.js";
const emit=defineEmits(["parsed"]);
const list=ref([]), file=ref(), busy=ref(false),camera=ref(null),lens=ref(0);
let disposed=false;
function remove(i){
 URL.revokeObjectURL(list.value.splice(i,1)[0].preview);
}
function clear(){
 for(const row of list.value)URL.revokeObjectURL(row.preview);
 list.value=[];
}
async function read(files){
 const batch=Array.from(files).filter(f=>f.type.startsWith("image/")||/\.(jpe?g|png|bmp|webp)$/i.test(f.name));
 if(!batch.length||busy.value)return;
 if(batch.length>20||batch.some(f=>f.size>12*1024*1024)||batch.reduce((s,f)=>s+f.size,0)>48*1024*1024)return toast("每批最多 20 张，总计 48 MB，单张至多 12 MB","error");
 busy.value=true;
 try{
   const r=await upload("/api/intake/ocr",{file:batch});
   if(disposed)return;
   list.value.push(...r.results.map((x,i)=>({...x,text:x.lines?.join("\n")??x.text,preview:URL.createObjectURL(batch[i])})));
   if(r.results.some(x=>!x.text))toast("部分图片未识别到文字，可以手动补充","error");
 }catch{}finally{busy.value=false}
}
async function snap(){
 if(busy.value)return;
 busy.value=true;
 try{camera.value=(await post("/api/intake/camera",{index:lens.value})).image}
 catch{}finally{busy.value=false}
}
async function accept(){
 const bytes=Uint8Array.from(atob(camera.value),c=>c.charCodeAt(0));
 camera.value=null;
 await read([new File([bytes],"相机标签.jpg",{type:"image/jpeg"})]);
}
function paste(e){
 if(state.page!=="intake"||busy.value||state.settingsOpen||state.authOpen||state.confirm||state.recentOpen)return;
 if(e.clipboardData?.files.length){e.preventDefault();read(e.clipboardData.files)}
}
function start(){window.addEventListener("paste",paste)}
function stop(){window.removeEventListener("paste",paste);camera.value=null}
onMounted(start);onActivated(start);onDeactivated(stop);
onBeforeUnmount(()=>{disposed=true;stop();clear()});
async function parse(){
 const text=list.value.map(x=>x.layout==="single"?x.text.trim().replace(/\s*\n\s*/g," "):x.text.trim()).filter(Boolean).join("\n");
 if(!text||busy.value)return;
 busy.value=true;
 try{
   const r=await post("/api/intake/parse",{source:"ocr",text,mode:"rules"});
   if(!r.items?.length)return toast("没有可用的识别项，请核对文字","error");
   emit("parsed",r,"ocr");
 }catch{}finally{busy.value=false}
}
</script>
<template>
<div class="sheet">
  <div class="dropzone" @dragover.prevent @drop.prevent="read($event.dataTransfer.files)">
    <svg class="ic"><use href="#i-camera"/></svg>
    <div><b>拖入料袋照片，或按 Ctrl + V 粘贴截图</b><p>离线 OCR，每批最多 20 张。先校对文字，再核对数量与封装。</p></div>
    <button class="btn btn-blue" :disabled="busy" @click="file.click()">选择图片</button>
    <input type="file" hidden multiple ref="file" accept="image/png,image/jpeg,image/bmp,image/webp" @change="read($event.target.files);$event.target.value=''">
  </div>
  <div class="actions breathing">
    <label class="inline">摄像头序号<input class="short" type="number" min="0" max="9" v-model.number="lens"></label>
    <button class="btn" :disabled="busy" @click="snap">拍一张</button>
    <small>仅点击拍照时读取一帧，预览确认后再识别。</small>
  </div>
  <div v-if="camera" class="camera-shot">
    <img :src="'data:image/jpeg;base64,'+camera" alt="待识别的摄像头照片">
    <div class="actions"><button class="btn" @click="camera=null">丢弃照片</button><button class="btn btn-blue" @click="accept">识别这张</button></div>
  </div>
  <p v-if="busy" role="status">正在本机处理…首次加载 OCR 模型需要一点时间。</p>
  <template v-if="list.length">
    <div v-for="(r,i) in list" :key="r.preview" class="label-review">
      <div class="actions">
        <small>{{r.file}}</small>
        <select v-model="r.layout" :disabled="busy" aria-label="图片分行方式">
          <option value="rows">每行一种物料</option>
          <option value="single">单个料袋，合并各行</option>
        </select>
        <button class="iconbtn" :disabled="busy" @click="remove(i)" title="移除">×</button>
      </div>
      <textarea v-model="r.text" :disabled="busy" :rows="Math.min(8,Math.max(2,r.text.split('\n').length))" aria-label="识别文字"></textarea>
      <details><summary>对照原图</summary><img :src="r.preview" :alt="r.file"></details>
    </div>
    <div class="actions"><button class="btn btn-blue" :disabled="busy" @click="parse">解析成入库预览</button><button class="btn btn-ghost" :disabled="busy" @click="clear">清空文字</button></div>
  </template>
</div>
</template>
<style scoped>
.label-review {margin:12px 0}
.label-review textarea {width:100%;margin:6px 0;resize:vertical}
.label-review summary {cursor:pointer;font-size:13px}
.label-review img {display:block;max-width:100%;max-height:55vh;object-fit:contain;margin-top:6px}
</style>
