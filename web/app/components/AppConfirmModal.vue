<script setup lang="ts">
import { ref, watch } from "vue";
import { useAppLocale } from "~/composables/preferences";
import AppConfirmationInput from "~/components/AppConfirmationInput.vue";
import AppModal from "~/components/AppModal.vue";
import UBadge from "@nuxt/ui/components/Badge.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UIcon from "@nuxt/ui/runtime/vue/components/Icon.vue";
const open = defineModel<boolean>("open", { required: true });
const props = defineProps<{
  title: string;
  confirmationText: string;
  confirmLabel: string;
  busy?: boolean;
}>();
const emit = defineEmits<{ confirm: [] }>();
const { tx } = useAppLocale();
const confirmation = ref("");
watch([open, () => props.confirmationText], () => {
  confirmation.value = "";
});
</script>
<template>
  <AppModal
    v-model:open="open"
    variant="confirm"
    :title="title"
    :description="tx('Testo richiesto')"
    :busy="busy"
  >
    <template #title
      ><span class="flex min-w-0 items-center ds-gap-compact"
        ><UBadge
          color="error"
          variant="subtle"
          class="shrink-0 ds-p-related"
          aria-hidden="true"
          ><UIcon name="i-lucide-shield-alert" class="ds-size-icon" /></UBadge
        >{{ title }}</span
      ></template
    >
    <template #description
      ><span class="sr-only">{{ tx("Testo richiesto") }}</span></template
    >
    <template #body
      ><AppConfirmationInput
        v-model="confirmation"
        :expected="confirmationText"
    /></template>
    <template #footer
      ><UButton
        color="neutral"
        variant="outline"
        :disabled="busy"
        @click="open = false"
        >{{ tx("Annulla") }}</UButton
      >
      <UButton
        color="error"
        :loading="busy"
        :disabled="
          !confirmationText || busy || confirmation !== confirmationText
        "
        @click="emit('confirm')"
        >{{ confirmLabel }}</UButton
      ></template
    >
  </AppModal>
</template>
