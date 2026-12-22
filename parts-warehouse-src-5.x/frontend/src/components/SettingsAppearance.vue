<script setup>
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from "vue";
import { post, upload, dataUrl } from "../api.js";
import { state, toast } from "../state.js";
import { THEMES, ACCENTS, COMBOS, FONT_NAMES, HEADING_NAMES, applyLook, bgImage } from "../theme.js";

const props = defineProps({active:Boolean});
const busy = defineModel("busy", { type:Boolean });
const emit = defineEmits(["dirty"]);
const KEYS = ["theme", "accent", "font_size", "dark_strength", "font_family", "heading_font", "line_weight",
  "background", "bg_brightness", "bg_opacity", "card_opacity", "bg_fill"];
const SLIDERS = [["bg_brightness","图片亮度",30,200], ["bg_opacity","图片不透明度",0,100],
  ["dark_strength","背景遮罩强度",0,100], ["card_opacity","面板不透明度",0,100]];
const saved = () => Object.fromEntries(KEYS.map(k => [k, state.settings[k]]));
const look = reactive(saved());
const dark = computed(() => look.theme === "dark");
const palettes = computed(() => COMBOS.filter(c => (c.theme === "dark") === dark.value));
const color = computed(() => look.accent || THEMES[look.theme]?.[1] || THEMES["light-blue"][1]);
const filePicker = ref();
const pending = shallowRef(null);
const previewUrl = ref("");
const thumbnail = ref("");
const dirty = computed(() => !!pending.value || KEYS.some(k => look[k] !== state.settings?.[k]));
let lastLight = dark.value ? "light-blue" : look.theme;
let uploaded = "";

watch(dirty, value => emit("dirty", value));
watch(() => look.background, async rel => {
  thumbnail.value = bgImage(rel);
  if (!thumbnail.value && rel) {
    try {
      const url = await dataUrl(rel);
      if (look.background === rel) thumbnail.value = url;
    } catch { /* 保留路径和移除按钮 */ }
  }
}, {immediate:true});
watch([look, previewUrl, () => props.active], () => {
  if (props.active) applyLook({...look}, previewUrl.value);
  else if (state.settings) applyLook(state.settings);
});

function selectTheme(theme, accent) {
  look.theme = theme;
  look.accent = accent;
  if (theme !== "dark") lastLight = theme;
}

function releasePreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
  previewUrl.value = "";
  uploaded = "";
  pending.value = null;
}

function revert() {
  releasePreview();
  Object.assign(look, saved());
  lastLight = dark.value ? "light-blue" : look.theme;
}

function chooseImage(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (!/\.(png|jpe?g|webp|bmp)$/i.test(file.name)) return toast("请选择 PNG、JPG、WebP 或 BMP 图片", "error");
  const url = URL.createObjectURL(file);
  releasePreview();
  pending.value = file;
  previewUrl.value = url;
}

async function save() {
  if (busy.value || !dirty.value) return;
  busy.value = true;
  try {
    if (pending.value && !uploaded) {
      uploaded = (await upload("/api/settings/background", {file:pending.value}, {defer:"1"})).background;
    }
    state.settings = (await post("/api/settings", {...look, background:uploaded || look.background})).settings;
    revert();
    toast("外观已保存");
  } catch { /* 设置写入失败时保留草稿和已上传的图片，重试复用。 */ }
  finally { busy.value = false; }
}

onBeforeUnmount(() => {
  releasePreview();
  if (state.settings) applyLook(state.settings);
});
</script>

<template>
  <fieldset class="preference-scroll appearance-options" :disabled="busy">
    <section class="preference-section">
      <div class="preference-row">
        <h4>主题</h4>
        <div class="mode-seg" role="group" aria-label="明暗模式">
          <button :aria-pressed="!dark" :class="{active:!dark}" @click="look.theme=lastLight">浅色</button>
          <button :aria-pressed="dark" :class="{active:dark}" @click="look.theme='dark'">深色</button>
        </div>
      </div>
      <div class="palette-list">
        <button v-for="c in palettes" :key="c.id" type="button" class="palette-choice"
          :aria-pressed="look.theme===c.theme && look.accent===c.accent" @click="selectTheme(c.theme,c.accent)">
          <span aria-hidden="true" class="palette-sample" :style="{'--sample':THEMES[c.theme][0], '--sample-ink':c.accent||THEMES[c.theme][1]}">
            <i></i><i></i><i></i>
          </span>
          <span>{{c.name}}</span>
        </button>
      </div>
      <div class="color-options">
        <span>主体色</span>
        <div class="swatches">
          <button v-for="[hex,name] in ACCENTS" :key="name" :aria-label="name" :title="name"
            :aria-pressed="look.accent===hex" :style="{'--swatch':hex||THEMES[look.theme]?.[1]}"
            @click="look.accent=hex"><i></i>
            <svg v-if="look.accent===hex" class="ic" aria-hidden="true"><use href="#i-check"/></svg>
          </button>
        </div>
        <label class="custom-color" title="自定义主体色">
          <input type="color" aria-label="自定义主体色" :value="color" @input="look.accent=$event.target.value">
          {{color.toUpperCase()}}
        </label>
      </div>
    </section>
    <section class="preference-section">
      <h4>字体与线条</h4>
      <div class="preference-fields">
        <div class="input-field"><label for="pref-face">正文字体</label><select id="pref-face" v-model="look.font_family"><option v-for="[k,n] in FONT_NAMES" :key="k" :value="k">{{n}}</option></select></div>
        <div class="input-field"><label for="pref-heading">标题字体</label><select id="pref-heading" v-model="look.heading_font"><option v-for="[k,n] in HEADING_NAMES" :key="k" :value="k">{{n}}</option></select></div>
        <div class="input-field">
          <label for="pref-size">界面字号 <output for="pref-size">{{look.font_size}}%</output></label>
          <input id="pref-size" v-model.number="look.font_size" type="range" min="80" max="130" :aria-valuetext="look.font_size+'%'">
        </div>
        <div class="input-field"><label for="pref-line">线框粗细</label><select id="pref-line" v-model.number="look.line_weight">
          <option :value="1">细 · 1 px</option><option :value="1.5">标准 · 1.5 px</option><option :value="2">粗 · 2 px</option>
        </select></div>
      </div>
    </section>
    <section class="preference-section">
      <div class="preference-row">
        <div>
          <h4>背景图片</h4>
          <p class="hint">{{pending?.name || look.background?.split('/').at(-1) || '支持 PNG、JPG、WebP 和 BMP'}}</p>
        </div>
        <div class="actions">
          <button class="btn btn-sm" @click="filePicker.click()">{{pending||look.background?"更换图片":"选择图片"}}</button>
          <input ref="filePicker" type="file" hidden accept=".png,.jpg,.jpeg,.webp,.bmp" @change="chooseImage">
          <button v-if="pending||look.background" class="btn btn-ghost btn-sm" @click="releasePreview();look.background=''">移除图片</button>
        </div>
      </div>
      <template v-if="pending||look.background">
        <img v-if="previewUrl||thumbnail" class="preference-thumbnail" :src="previewUrl||thumbnail" alt="背景图预览">
        <div class="input-field">
          <label for="pref-fill">图片填充</label>
          <select id="pref-fill" v-model="look.bg_fill">
            <option value="cover">铺满，裁剪边缘</option><option value="contain">完整显示，四周留边</option>
            <option value="stretch">拉伸填满</option><option value="repeat">平铺重复</option><option value="original">原始尺寸居中</option>
          </select>
        </div>
        <div class="preference-fields">
          <div class="input-field" v-for="[key,name,min,max] in SLIDERS" :key="key">
            <label :for="key">{{name}} <output :for="key">{{look[key]}}%</output></label>
            <input v-model.number="look[key]" type="range" :id="key" :min="min" :max="max" :aria-valuetext="look[key]+'%'">
          </div>
        </div>
      </template>
    </section>
  </fieldset>
  <footer class="preference-footer">
    <span role="status" class="file-hint">{{dirty?'关闭将撤销':'已应用'}}</span>
    <span class="spacer"></span>
    <button class="btn btn-ghost" :disabled="busy||!dirty" @click="revert">撤销预览</button>
    <button class="btn btn-blue" :disabled="busy||!dirty" @click="save">{{busy?'保存中…':'保存外观'}}</button>
  </footer>
</template>
