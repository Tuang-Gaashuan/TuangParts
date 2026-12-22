<script setup>
import { computed, reactive, ref, watch } from "vue";
import { post, get } from "../api.js";
import { state, toast, ask } from "../state.js";

const PRESETS = {
  deepseek: ["DeepSeek", "https://api.deepseek.com", "deepseek-chat"],
  glmflash: ["智谱 GLM-4-Flash", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"],
  glm: ["智谱 GLM-4.7", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7"],
  siliconflow: ["硅基流动 Qwen2.5-7B", "https://api.siliconflow.cn/v1", "Qwen/Qwen2.5-7B-Instruct"],
  qwen: ["通义千问 qwen-turbo", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-turbo"],
  openai: ["OpenAI gpt-4o-mini", "https://api.openai.com", "gpt-4o-mini"],
};

const busy = defineModel("busy", {type:Boolean});
const emit = defineEmits(["dirty"]);
const saved = computed(() => state.settings?.ai || {});
const provider = ref(saved.value.provider || "online");
const drafts = reactive({
  online: {base_url:PRESETS.deepseek[1], model:PRESETS.deepseek[2]},
  ollama: {base_url:"http://localhost:11434/v1", model:"qwen2.5:7b"},
});
const ai = computed(() => drafts[provider.value]);
const online = computed(() => provider.value === "online");
const key = ref("");
const reply = ref("");
const error = ref("");
const ollama = ref(null);
const loading = ref(false);
const canScan = computed(() => !online.value && saved.value.provider==="ollama" && saved.value.base_url===ai.value.base_url);
const dirty = computed(() => provider.value!==saved.value.provider || ai.value.model!==saved.value.model ||
  ai.value.base_url!==saved.value.base_url || (online.value && !!key.value));
function reset() {
  provider.value = saved.value.provider || "online";
  Object.assign(ai.value, {base_url:saved.value.base_url, model:saved.value.model});
  key.value = "";
}
reset();
watch(dirty, value => emit("dirty", value));
watch([provider, drafts, key], () => { reply.value = ""; error.value = ""; }, {flush:"sync"});
watch(canScan, value => { if (value) scan(); }, {immediate:true});
function preset(e) {
  const p = PRESETS[e.target.value];
  if (p) [ai.value.base_url, ai.value.model] = [p[1], p[2]];
  e.target.value = "";
}
async function scan() {
  if (!canScan.value || loading.value) return;
  loading.value = true;
  try { ollama.value = await get("/api/settings/ai/ollama-models", null, {quiet:true}); }
  catch (e) { ollama.value = {error:e.message}; }
  finally { loading.value = false; }
}
async function save(test=false) {
  if (busy.value) return;
  const patch = {provider:provider.value, base_url:ai.value.base_url.trim(), model:ai.value.model.trim()};
  if (online.value && key.value.trim()) patch.api_key = key.value.trim();
  if (!patch.base_url || !patch.model) {
    error.value = "请输入接口地址和模型名";
    return;
  }
  if (online.value && saved.value.api_key_set && !patch.api_key && patch.base_url!==saved.value.base_url &&
      !await ask("接口地址已改变，继续使用之前保存在本机的 API Key？", {okText:"继续使用"})) return;
  busy.value = true;
  error.value = "";
  reply.value = "";
  try {
    state.settings = (await post("/api/settings", {ai:patch})).settings;
    reset();
    if (!test) return toast("AI 配置已保存");
    reply.value = "已保存，正在测试连接…";
    try { reply.value = "连接成功 · " + (await post("/api/settings/ai/test", {}, {quiet:true})).reply; }
    catch (e) { reply.value = ""; error.value = "配置已保存，连接失败。" + e.message; }
  } catch (e) { error.value = e.message; }
  finally { busy.value = false; }
}
async function clearKey() {
  if (busy.value || !await ask("清除本机保存的 API Key？", {okText:"清除",danger:true})) return;
  busy.value = true;
  try {
    state.settings = (await post("/api/settings", {ai:{api_key:""}})).settings;
    key.value = "";
    toast("API Key 已清除");
  } catch (e) { error.value = e.message; }
  finally { busy.value = false; }
}
</script>

<template>
  <fieldset class="preference-scroll" :disabled="busy">
    <section class="preference-section">
      <h4>解析与填入</h4>
      <p class="hint">{{online?"调用在线服务时，待解析的内容将发送至所选接口。":"使用本机安装的 Ollama 模型。切换到本地服务后，在线密钥会保留在本机。"}}</p>
      <div class="preference-fields">
        <div class="input-field">
          <label for="aiProvider">AI 服务</label>
          <select id="aiProvider" v-model="provider">
            <option value="online">在线 API</option>
            <option value="ollama">本机 Ollama</option>
          </select>
        </div>
        <div class="input-field" v-if="online">
          <label for="aiPreset">快速填入</label>
          <select id="aiPreset" @change="preset"><option value="">选择服务模板</option><option v-for="(p,k) in PRESETS" :key="k" :value="k">{{p[0]}}</option></select>
        </div>
      </div>
    </section>
    <section class="preference-section">
      <div class="input-field">
        <label for="aiUrl">接口地址</label>
        <input id="aiUrl" v-model="ai.base_url" spellcheck="false" type="text" :placeholder="online?PRESETS.deepseek[1]:'http://localhost:11434/v1'">
      </div>
      <div v-if="online" class="input-field">
        <label for="aiKey">API Key</label>
        <input id="aiKey" v-model="key" type="password" autocomplete="off" :placeholder="saved.api_key_set?'已保存，留空保持不变':'输入 API Key'">
        <button v-if="saved.api_key_set" class="link" @click="clearKey">清除已保存的密钥</button>
      </div>
      <div class="input-field">
        <label for="aiModel">模型名</label>
        <div class="actions">
          <input id="aiModel" class="grow" v-model="ai.model" spellcheck="false" type="text" :list="canScan?'local-models':undefined">
          <template v-if="!online">
            <datalist id="local-models"><option v-for="m in ollama?.models||[]" :key="m.name" :value="m.name"/></datalist>
            <button class="btn" :disabled="!canScan||loading" @click="scan">刷新模型</button>
          </template>
        </div>
        <p class="file-hint" v-if="!online">{{!canScan?"保存本机地址后可检测模型":loading?"正在检测…":ollama?.running?"检测到 "+ollama.models.length+" 个本地模型":ollama?.error}}</p>
      </div>
      <p v-if="reply" role="status" class="hint">{{reply}}</p>
      <p v-if="error" role="alert" class="bad">{{error}}</p>
    </section>
  </fieldset>
  <footer class="preference-footer">
    <button v-if="dirty" class="btn btn-ghost" :disabled="busy" @click="reset">撤销修改</button>
    <span class="spacer"></span>
    <button class="btn" :disabled="busy" @click="save(true)">保存并测试</button>
    <button class="btn btn-blue" :disabled="busy||!dirty" @click="save()">保存 AI 配置</button>
  </footer>
</template>
