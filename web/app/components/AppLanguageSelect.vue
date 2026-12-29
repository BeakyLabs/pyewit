<script setup lang="ts">
import { useAppLocale } from "~/composables/preferences";
import AppSelectMenu from "~/components/AppSelectMenu.vue";
import { localeOptions } from "~/composables/preferences";
const { locale, tx } = useAppLocale();
</script>
<template>
  <AppSelectMenu
    :model-value="locale"
    @update:model-value="locale = String($event)"
    :aria-label="tx('Lingua')"
    :items="localeOptions"
    class="ds-w-compact-picker ds-min-w-compact-picker shrink-0"
  />
</template>
