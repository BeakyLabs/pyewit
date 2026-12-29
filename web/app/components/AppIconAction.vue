<script setup lang="ts">
import UButton from "@nuxt/ui/components/Button.vue";
import UTooltip from "@nuxt/ui/components/Tooltip.vue";
defineProps<{ label: string; icon: string }>();
defineOptions({ inheritAttrs: false });
</script>
<template>
  <UTooltip :text="label" :disable-hoverable-content="true">
    <UButton
      v-bind="$attrs"
      :icon="icon"
      square
      color="neutral"
      variant="ghost"
      class="ds-icon-action"
      :aria-label="label"
    />
  </UTooltip>
</template>
