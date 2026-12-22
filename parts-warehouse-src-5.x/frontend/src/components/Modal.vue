<script setup>
import { onMounted, onBeforeUnmount } from "vue";

defineProps({ wide: Boolean });
const emit = defineEmits(["close"]);
import { ref, nextTick } from "vue";
const dialog=ref(null);
let focus;
const onKey = (e) => {
  if(document.querySelectorAll(".modal").item(document.querySelectorAll(".modal").length-1)!==dialog.value) return;
  if(e.key==="Escape") emit("close");
  if(e.key==="Tab"){
    const fields=[...dialog.value.querySelectorAll("input,select,button,textarea,[tabindex]")].filter(n=>n.offsetParent && !n.disabled && n.tabIndex>=0);
    if(!fields.length) return;
    if(e.shiftKey && (fields[0]===document.activeElement||document.activeElement===dialog.value)) {e.preventDefault();fields.at(-1).focus()}
    if(!e.shiftKey && fields.at(-1)===document.activeElement){e.preventDefault();fields[0].focus()}
  }
};
onMounted(()=>{focus=document.activeElement;nextTick(()=>dialog.value?.focus())});
onBeforeUnmount(()=>focus?.focus?.({preventScroll:true}));
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <div class="modal-mask" @mousedown.self="emit('close')">
    <div ref="dialog" tabindex="-1" class="modal" :class="{ 'modal-lg': wide }" role="dialog" aria-modal="true"><slot /></div>
  </div>
</template>
