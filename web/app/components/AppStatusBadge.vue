<script setup lang="ts">
import UBadge from "@nuxt/ui/components/Badge.vue";
withDefaults(
  defineProps<{
    icon: string;
    status?: "success" | "warning" | "neutral" | "info" | "primary" | "error";
  }>(),
  {
    status: "success",
  },
);
</script>

<template>
  <UBadge
    class="max-w-full whitespace-normal"
    :color="status"
    variant="soft"
    :icon="icon"
    ><slot
  /></UBadge>
</template>
