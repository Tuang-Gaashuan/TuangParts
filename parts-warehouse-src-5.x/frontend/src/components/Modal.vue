<script>
import { computed, shallowReactive } from "vue";

// 确认框、选择器和普通对话框可能来自不同页面，统一按实际打开顺序管理。
const layers = shallowReactive([]);
export const topDialog = computed(() => layers.at(-1));

export function trapTab(event, root) {
  const fields = [...root.querySelectorAll("input,select,button,textarea,a[href],summary,[tabindex],[contenteditable]")]
    .filter(el => !el.closest("[inert]") && !el.matches(":disabled") && el.tabIndex >= 0 &&
      el.getClientRects().length && getComputedStyle(el).visibility === "visible");
  const index = fields.indexOf(document.activeElement);
  if (index < 0 || (event.shiftKey ? index === 0 : index === fields.length - 1)) {
    event.preventDefault();
    (fields.at(event.shiftKey ? -1 : 0) || root).focus();
  }
}
</script>

<script setup>
import { onMounted, onBeforeUnmount, onActivated, onDeactivated, ref, nextTick, useId } from "vue";

defineProps({ wide: Boolean });
const emit = defineEmits(["close"]);
const dialog = ref(null);
const titleId = useId();
const visible = ref(true);
let previous, layer, pressedOutside = false;

function backdrop(event) {
  if (pressedOutside && event.target === event.currentTarget && layer === topDialog.value) emit("close");
  pressedOutside = false;
}

function key(event) {
  if (topDialog.value !== layer || event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  if (event.key === "Escape") {
    event.preventDefault();
    if (!event.repeat) emit("close");
  } else if (event.key === "Tab") trapTab(event, layer);
}

function open() {
  if (layer || !dialog.value) return;
  previous = document.activeElement;
  layer = dialog.value;
  const heading = layer.querySelector("h3,h2");
  if (heading) {
    heading.id ||= titleId;
    layer.setAttribute("aria-labelledby", heading.id);
  }
  layers.push(layer);
  window.addEventListener("keydown", key);
  nextTick(() => {
    if (layer && topDialog.value === layer && !layer.contains(document.activeElement)) {
      (layer.querySelector("[data-initial-focus]") || layer).focus({ preventScroll: true });
    }
  });
}

function release() {
  if (!layer) return;
  const restore = topDialog.value === layer;
  layers.splice(layers.indexOf(layer), 1);
  window.removeEventListener("keydown", key);
  layer = null;
  const target = previous;
  previous = null;
  if (restore) nextTick(() => {
    const parent = topDialog.value;
    if (parent?.contains(document.activeElement)) return;
    const usable = target?.isConnected && target !== document.body && !target.closest("[inert]") &&
      !target.matches(":disabled") && target.getClientRects().length && (!parent || parent.contains(target));
    (usable ? target : parent || document.querySelector(".bar [aria-controls=workspace-nav]"))?.focus({preventScroll:true});
  });
}

onMounted(open);
onBeforeUnmount(release);
// KeepAlive 缓存业务页面时，传送到 body 的对话框不能继续拦截其他页面。
onDeactivated(() => { visible.value = false; release(); emit("close") });
onActivated(() => {
  if (!visible.value) { visible.value = true; nextTick(open) }
});
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="modal-mask" :inert="topDialog !== dialog"
      :style="{zIndex: 100 + layers.indexOf(dialog)}"
      @pointerdown="pressedOutside=$event.target===$event.currentTarget" @click="backdrop">
      <div ref="dialog" tabindex="-1" class="modal" :class="{ 'modal-lg': wide }" role="dialog" aria-modal="true"><slot /></div>
    </div>
  </Teleport>
</template>
