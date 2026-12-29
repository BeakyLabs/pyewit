<script setup lang="ts">
import { useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import AppModal from "~/components/AppModal.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import ThemeEditor from "./account/ThemeEditor.vue";
import { appearance, saveAppearance } from "~/composables/preferences";
import type { CustomTheme } from "#shared/appearance/themes";
import type { InterfaceDensity } from "#shared/appearance/density";
const open = defineModel<boolean>("open", { required: true });
const { tx } = useAppLocale();
const notification = useAppNotification();
function save(
  theme: CustomTheme | null,
  mode: "light" | "dark",
  size: InterfaceDensity,
) {
  if (saveAppearance(theme, mode === "dark", size)) open.value = false;
  else
    notification.show({
      color: "error",
      title: tx("Impossibile salvare le preferenze."),
    });
}
</script>
<template>
  <AppModal
    v-model:open="open"
    variant="settings"
    :title="tx('Aspetto')"
    :description="
      tx('Personalizza colori, dimensioni e lingua dell’interfaccia.')
    "
  >
    <template #body
      ><ThemeEditor
        v-if="open"
        :initial="appearance.colors"
        :initial-density="appearance.density"
        @save="save"
    /></template>
    <template #footer
      ><UButton color="neutral" variant="outline" @click="open = false">{{
        tx("Annulla")
      }}</UButton
      ><UButton type="submit" form="appearance-form">{{
        tx("Salva tema")
      }}</UButton></template
    >
  </AppModal>
</template>
