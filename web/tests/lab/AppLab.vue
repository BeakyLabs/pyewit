<script setup lang="ts">
import { computed, ref } from "vue";
import { useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import AppAppearance from "~/components/AppAppearance.vue";
import AppIconAction from "~/components/AppIconAction.vue";
import AppLanguageSelect from "~/components/AppLanguageSelect.vue";
import AppShell from "~/components/AppShell.vue";
import AppSidebar from "~/components/AppSidebar.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UDropdownMenu from "@nuxt/ui/components/DropdownMenu.vue";
import AppSamples from "./AppSamples.vue";
const samples = new URLSearchParams(location.search).has("samples");
const longName = new URLSearchParams(location.search).has("long")
  ? "Δοκιμή " + "β".repeat(150) + " <ϕ>"
  : "Atlante";
import Inventory from "./AppInventory.vue";
import Fields from "./AppFields.vue";
import Alerts from "./AppAlerts.vue";
const { tx } = useAppLocale();
const notice = useAppNotification();
const open = ref(false);
const context = ref(0);
const active = ref(0);
const account = computed(() => (context.value ? "Luca Verdi" : "Ada Rossi"));
const items = computed(() => [
  { label: tx("Elenco"), icon: "i-lucide-list" },
  { label: tx("Modulo"), icon: "i-lucide-square-pen" },
  { label: tx("Notifiche"), icon: "i-lucide-bell" },
]);
const trail = computed(() =>
  [
    {
      label: tx("Organizzazione"),
      name: context.value ? "Studio Beta" : "Studio Alfa",
    },
    { label: tx("Cliente"), name: "Officina 01" },
    { label: tx("Progetto"), name: longName },
  ].slice(
    0,
    new URLSearchParams(location.search).get("scope") === "organization"
      ? 1
      : 3,
  ),
);
function change() {
  notice.clear();
  context.value = 1 - context.value;
  open.value = false;
}
</script>
<template>
  <AppShell :trail="trail">
    <template #sidebar
      ><AppSidebar
        :items="items"
        :active="active"
        @select="active = $event"
        @back="active = 0"
      >
        <template #default="{ collapsed }">
          <UDropdownMenu
            :items="[
              {
                label: tx('Aspetto'),
                icon: 'i-lucide-palette',
                onSelect: () => (open = true),
              },
              {
                label: tx('Cambia contesto'),
                icon: 'i-lucide-repeat',
                onSelect: change,
              },
            ]"
          >
            <UButton
              :aria-label="tx('Menu account')"
              icon="i-lucide-circle-user"
              color="neutral"
              variant="ghost"
              class="w-full"
              ><span v-if="!collapsed" class="grid min-w-0 text-left"
                ><span class="truncate">{{ account }}</span
                ><span class="truncate ds-type-metadata">{{
                  trail[0]?.name
                }}</span></span
              ></UButton
            >
          </UDropdownMenu></template
        ></AppSidebar
      ></template
    >
    <template #tools
      ><div class="hidden sm:flex"><AppLanguageSelect /></div>
      <AppIconAction
        icon="i-lucide-palette"
        :label="tx('Aspetto')"
        @click="open = true"
    /></template>
    <div :key="context" class="ds-stack-section">
      <AppSamples v-if="samples" /><Inventory v-else-if="active === 0" /><Fields
        v-else-if="active === 1"
      /><Alerts v-else />
      <AppAppearance v-model:open="open" />
    </div>
  </AppShell>
</template>
