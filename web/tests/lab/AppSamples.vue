<script setup lang="ts">
import { ref, useTemplateRef } from "vue";
import { useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import { sortSelectItems } from "~/utils/select-items";
import { useAltShortcuts } from "~/composables/useAltShortcuts";
import AppConfirmModal from "~/components/AppConfirmModal.vue";
const approving = ref(false);
import AppSelectMenu from "~/components/AppSelectMenu.vue";
import AppSelectValue from "~/components/AppSelectValue.vue";
import AppInlineLink from "~/components/AppInlineLink.vue";
import AppFormActions from "~/components/AppFormActions.vue";
import AppInput from "~/components/AppInput.vue";
import AppModal from "~/components/AppModal.vue";
import AppSection from "~/components/AppSection.vue";
import AppSplitButton from "~/components/AppSplitButton.vue";
import AppSearch from "~/components/AppSearch.vue";
import AppThemeSwatch from "~/components/AppThemeSwatch.vue";
import AppConfirmationInput from "~/components/AppConfirmationInput.vue";
import UButton from "@nuxt/ui/components/Button.vue";
const { tx } = useAppLocale();
const notice = useAppNotification();
const open = ref(false);
const busy = ref(true);
const masked = ref(true);
const plain = useTemplateRef("plain");
const split = useTemplateRef("split");
const choice = ref("Alpha");
const digit = ref(0);
useAltShortcuts((i) => {
  digit.value = i + 1;
});
const group = sortSelectItems(
  [null, {}, 9, 1, { type: "separator" }, ["a10", "a2"]],
  "it",
);
function alert() {
  notice.show({
    color: "warning",
    description: tx("Attenzione"),
    actions: [{ label: tx("Riprova"), onClick: () => (open.value = true) }],
  });
}
</script>
<template>
  <AppSection :title="tx('Elenco')" :description="tx('Anteprima del tema')">
    <AppSection :description="tx('Attenzione')" /><AppSection
      :title="tx('Azioni')"
    />
    <output
      >{{ JSON.stringify(group) }} · {{ digit }} ·
      {{ tx("{count} errori") }}</output
    >
    <AppInlineLink href="#main-content">A</AppInlineLink>
    <AppInlineLink href="#main-content" tone="link">B</AppInlineLink>
    <AppInlineLink @click="masked = !masked">C</AppInlineLink>
    <AppInput :type="masked ? 'password' : 'text'" :aria-label="tx('Password')"
      ><template #leading>€</template></AppInput
    >
    <AppSelectMenu
      quiet
      :aria-label="tx('Stato')"
      :filter-label="tx('Stato')"
    />
    <AppSelectMenu :items="['A', 'B']" :aria-label="tx('Nome')"
      ><template #default>A</template></AppSelectMenu
    >
    <AppSelectValue :model-value="'A'" /><AppSelectValue :item="{}" />
    <AppThemeSwatch color="invalid" />
    <AppSearch align="start" /><AppSearch align="none" />
    <AppConfirmationInput :expected="choice" />
    <UButton @click="choice = 'Beta'">{{ tx("Aggiorna") }}</UButton>
    <UButton @click="approving = true">{{ tx("Conferma") }}</UButton>
    <AppConfirmModal
      v-model:open="approving"
      confirmation-tone="positive"
      :title="tx('Conferma')"
      :confirm-label="tx('Salva')"
      confirmation-text="Beta"
      @confirm="approving = false"
    />
    <AppFormActions align="start">
      <AppSplitButton
        ref="plain"
        :items="[]"
        :label="tx('Salva')"
        :menu-label="tx('Azioni')"
        @click="alert"
      />
      <AppSplitButton
        ref="split"
        :items="[{ label: 'A' }]"
        :label="tx('Annulla')"
        :menu-label="tx('Altre azioni')"
        @click="notice.show({ description: tx('Informazione') })"
      />
      <UButton @click="plain?.focus()">D</UButton>
      <UButton @click="plain?.focusMenu()">E</UButton>
      <UButton @click="split?.focusMenu()">F</UButton>
    </AppFormActions>
    <AppModal
      v-model:open="open"
      :busy="busy"
      fullscreen
      :title="tx('Attenzione')"
      :description="tx('Riprova')"
      ><template #body="{ close }"
        >Alpha<UButton @click="close">X</UButton
        ><UButton @click="busy = false">Y</UButton></template
      ></AppModal
    >
  </AppSection>
</template>
