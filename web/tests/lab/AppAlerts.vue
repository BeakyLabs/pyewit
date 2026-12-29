<script setup lang="ts">
import { ref } from "vue";
import { useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import AppPageHeading from "~/components/AppPageHeading.vue";
import AppToolbar from "~/components/AppToolbar.vue";
import UButton from "@nuxt/ui/components/Button.vue";
const { tx } = useAppLocale();
const notice = useAppNotification();
const count = ref(0);
const detail = new URLSearchParams(location.search).has("long")
  ? " Δ12345".repeat(70)
  : "";
function show() {
  count.value++;
  notice.show({
    color: "error",
    title: tx("Errore"),
    description:
      tx("Operazione {count} non riuscita.", { count: count.value }) + detail,
  });
}
</script>
<template>
  <AppPageHeading :title="tx('Notifiche')" />
  <AppToolbar>
    <UButton @click="show">{{ tx("Simula errore") }}</UButton>
    <UButton
      color="neutral"
      variant="outline"
      @click="
        notice.show({ title: tx('Operazione completata'), color: 'success' })
      "
      >{{ tx("Operazione completata") }}</UButton
    >
    <UButton color="neutral" variant="outline" @click="notice.clear">{{
      tx("Chiudi tutte")
    }}</UButton>
  </AppToolbar>
  <p role="status">
    {{ count === 1 ? tx("Un errore") : tx("{count} errori", { count }) }}
  </p>
</template>
