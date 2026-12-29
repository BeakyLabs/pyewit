<script setup lang="ts">
import { watch, onMounted } from "vue";
import { useAppNotification } from "~/composables/useAppNotification";
import type { ToastProps } from "@nuxt/ui";
defineOptions({ inheritAttrs: false });
const props = defineProps<{
  trigger?: unknown;
  title?: string;
  description?: string;
  color?: string;
  icon?: string;
  actions?: ToastProps["actions"];
}>();
const notification = useAppNotification();
function notify() {
  notification.show(props);
}
onMounted(notify);
watch(
  () => [props.title, props.description, props.color, props.trigger],
  notify,
  {
    flush: "post",
  },
);
</script>
<template><span hidden aria-hidden="true" /></template>
