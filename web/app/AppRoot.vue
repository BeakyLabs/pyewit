<script setup lang="ts">
import { useAppLocale } from "~/composables/preferences";
import UApp from "@nuxt/ui/components/App.vue";
import { it, en } from "@nuxt/ui/locale";
import Entry from "#entry";
const { locale } = useAppLocale();
</script>
<template>
  <UApp
    :locale="locale === 'en' ? en : it"
    :toaster="{
      max: 3,
      duration: 6000,
      position: 'bottom-right',
      ui: { viewport: 'ds-toast-viewport' },
    }"
    ><Entry
  /></UApp>
</template>
