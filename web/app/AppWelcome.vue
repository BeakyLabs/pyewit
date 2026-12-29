<script setup lang="ts">
import { ref } from "vue";
import { useAppLocale } from "~/composables/preferences";
import AppAppearance from "~/components/AppAppearance.vue";
import AppShell from "~/components/AppShell.vue";
import UButton from "@nuxt/ui/components/Button.vue";
const { tx } = useAppLocale();
const open = ref(false);
</script>
<template>
  <AppShell
    ><UButton @click="open = true">{{ tx("Aspetto") }}</UButton>
    <AppAppearance v-model:open="open"
  /></AppShell>
</template>
