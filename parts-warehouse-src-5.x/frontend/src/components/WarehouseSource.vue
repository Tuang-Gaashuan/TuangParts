<script setup>
import { ref } from "vue";

defineProps({ busy: Boolean });
const emit = defineEmits(["preview", "cancel"]);
const handle = ref("");
const password = ref("");
function preview() {
  emit("preview", { handle: handle.value, password: password.value });
  password.value = "";
}
</script>

<template>
  <form class="stack sheet" @submit.prevent="preview">
    <b>验证旧本机账号</b>
    <p class="hint">输入此前在「仅本机」下使用的账号和密码。只在本机验证，预览不会切换仓库。</p>
    <label>旧本机账号<input v-model.trim="handle" maxlength="32" autocomplete="off" required :disabled="busy"></label>
    <label>旧本机密码<input v-model="password" type="password" minlength="8" maxlength="128" autocomplete="off" required :disabled="busy"></label>
    <div class="modal-actions">
      <button class="btn" type="button" :disabled="busy" @click="emit('cancel')">取消</button>
      <button class="btn btn-blue" :disabled="busy">{{busy?"正在核对…":"验证并预览"}}</button>
    </div>
  </form>
</template>
