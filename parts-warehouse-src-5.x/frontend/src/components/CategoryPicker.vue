<script>
let cache = null; // 分类表是代码里写死的，全应用共享一份
</script>

<script setup>
// 子分类下拉：按一级分类分组；同名子分类挂在多个一级分类下时只列第一次（实际存储也只有一份）。
import { ref, onMounted } from "vue";
import { get } from "../api.js";

defineProps({ withUncat: Boolean, placeholder: { type: String, default: "选择子分类…" } });
const model = defineModel({ type: String, default: "" });
const groups = ref([]);

onMounted(async () => {
  cache ||= get("/api/categories").then((r) => {
    const seen = new Set();
    return r.cards.map((c) => ({ name: c.name, subs: c.subs.map((s) => s.name).filter((s) => !seen.has(s) && seen.add(s)) }));
  }).catch(() => (cache = null, []));
  groups.value = await cache;
});
</script>

<template>
  <select v-model="model" class="form-select">
    <option value="">{{ placeholder }}</option>
    <option v-if="withUncat" value="未分类">未分类</option>
    <optgroup v-for="g in groups" :key="g.name" :label="g.name">
      <option v-for="s in g.subs" :key="s" :value="s">{{ s }}</option>
    </optgroup>
  </select>
</template>
