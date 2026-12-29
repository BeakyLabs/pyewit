<script setup lang="ts">
import { customThemeSchema } from "#shared/appearance/themes";
const model = defineModel<string>({ required: true });
function input(event: Event) {
  const parsed = customThemeSchema.shape.accent.safeParse(
    (event.target as HTMLInputElement).value,
  );
  if (parsed.success) model.value = parsed.data;
}
</script>
<template>
  <input
    type="color"
    :value="customThemeSchema.shape.accent.safeParse(model).data ?? '#000000'"
    class="ds-color-input"
    @input="input"
  />
</template>
