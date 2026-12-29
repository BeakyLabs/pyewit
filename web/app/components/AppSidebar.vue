<script setup lang="ts">
import { computed, ref } from "vue";
import { useAppLocale } from "~/composables/preferences";
import { useAltShortcuts } from "~/composables/useAltShortcuts";
import AppLogo from "~/components/AppLogo.vue";
import AppModal from "~/components/AppModal.vue";
import AppShortcutBadge from "~/components/AppShortcutBadge.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UTooltip from "@nuxt/ui/components/Tooltip.vue";
import { collapsed, toggle } from "~/composables/preferences";
import { version } from "../../package.json";
import { version as vueVersion } from "vue";
const { tx } = useAppLocale();
const props = defineProps<{
  items: { label: string; icon: string }[];
  active: number;
}>();
const emit = defineEmits<{ select: [index: number]; back: [] }>();
const versions = ref(false);
const { visible } = useAltShortcuts({
  onDigit: (i) => {
    if (props.items[i]) emit("select", i);
  },
  onKey: { Digit0: () => emit("back") },
});
const label = computed(() =>
  collapsed.value ? tx("Espandi sidebar") : tx("Comprimi sidebar"),
);
</script>
<template>
  <aside
    :data-collapsed="collapsed"
    class="ds-sidebar relative flex shrink-0 flex-col ds-gap-section ds-divider-bottom ds-border ds-nav-bg ds-p-compact md:fixed md:inset-y-0 md:left-0 md:ds-layer-sticky md:ds-sidebar-width md:ds-divider-end md:ds-divider-bottom-none md:ds-p-compact"
  >
    <div class="flex shrink-0 items-center justify-between ds-gap-related">
      <AppLogo :compact="collapsed" />
      <UButton
        v-if="!collapsed"
        color="neutral"
        variant="link"
        size="xs"
        class="shrink-0 ds-type-overline"
        :aria-label="tx('Informazioni sulla versione')"
        @click="versions = true"
        >v{{ version }}</UButton
      >
    </div>
    <AppModal
      v-model:open="versions"
      size="sm"
      :title="tx('Versioni')"
      :description="tx('Versioni dei componenti incluse in questa build.')"
    >
      <template #body
        ><dl class="ds-stack-field">
          <div
            v-for="(value, name) in { ForgIA: version, Vue: vueVersion }"
            :key="name"
            class="flex flex-wrap justify-between ds-gap-related"
          >
            <dt>{{ name }}</dt>
            <dd>{{ value }}</dd>
          </div>
        </dl></template
      >
    </AppModal>
    <nav
      :aria-label="tx('Navigazione principale')"
      class="flex min-h-0 min-w-0 max-w-full ds-gap-micro overflow-x-auto md:grid md:flex-1 md:content-start md:overflow-y-auto"
    >
      <UTooltip
        v-for="(item, i) in items"
        :key="item.label"
        :text="item.label"
        :disabled="!collapsed"
      >
        <UButton
          :aria-label="item.label"
          :aria-current="active === i ? 'page' : undefined"
          :aria-keyshortcuts="'Alt+' + (i + 1)"
          :icon="collapsed && visible ? undefined : item.icon"
          color="neutral"
          variant="ghost"
          :active="active === i"
          class="shrink-0 justify-start"
          @click="emit('select', i)"
          ><span v-if="!collapsed" class="min-w-0 flex-1 text-left">{{
            item.label
          }}</span
          ><AppShortcutBadge
            :label="i + 1"
            :visible="visible"
            :modifier="!collapsed"
        /></UButton>
      </UTooltip>
    </nav>
    <div
      class="mt-auto flex shrink-0 flex-col ds-gap-related ds-divider-top ds-border ds-pt-field"
    >
      <UTooltip :text="label" :disabled="!collapsed"
        ><UButton
          class="w-full justify-start"
          color="neutral"
          variant="ghost"
          :icon="
            collapsed ? 'i-lucide-panel-left-open' : 'i-lucide-panel-left-close'
          "
          :aria-label="label"
          :aria-expanded="!collapsed"
          @click="toggle"
          ><span v-if="!collapsed">{{ label }}</span></UButton
        ></UTooltip
      >
      <div class="flex ds-h-navigation-footer items-center">
        <slot :collapsed="collapsed" />
      </div>
    </div>
  </aside>
</template>
