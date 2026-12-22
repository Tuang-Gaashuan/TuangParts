<script setup>
import { onMounted, onBeforeUnmount } from "vue";

defineProps({ wide: Boolean });
const emit = defineEmits(["close"]);
const onKey = (e) => e.key === "Escape" && emit("close");
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <div class="modal-mask" @mousedown.self="emit('close')">
    <div class="modal" :class="{ 'modal-lg': wide }" role="dialog" aria-modal="true"><slot /></div>
  </div>
</template>
