<script setup lang="ts">
import { watch } from "vue";
import { useCopy } from "~/composables/clipboard";
import { useAppLocale } from "~/composables/preferences";
import AppInput from "~/components/AppInput.vue";
import AppNotice from "~/components/AppNotice.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UFormField from "@nuxt/ui/components/FormField.vue";
const props = defineProps<{ expected: string }>();
const model = defineModel<string>({ default: "" });
const { tx } = useAppLocale();
const { copy, busy, copied, error } = useCopy();
watch(
  () => props.expected,
  () => {
    model.value = "";
    copied.value = false;
  },
);
</script>
<template>
  <div class="ds-stack-field">
    <UFormField :label="tx('Testo richiesto')">
      <AppInput
        :model-value="expected"
        readonly
        class="w-full"
        :aria-label="tx('Testo richiesto')"
      >
        <template #trailing>
          <UButton
            type="button"
            color="neutral"
            variant="ghost"
            size="sm"
            :icon="copied ? 'i-lucide-check' : 'i-lucide-copy'"
            :aria-label="copied ? tx('Copiato') : tx('Copia')"
            :loading="busy"
            @click="copy(expected)"
          />
        </template>
      </AppInput>
      <p v-if="copied" role="status" class="sr-only">
        {{ tx("Copiato") }}
      </p>
      <AppNotice color="error" :description="error" />
    </UFormField>
    <UFormField :label="tx('Per confermare, inserisci:')">
      <AppInput
        v-model="model"
        class="w-full"
        autocomplete="off"
        :placeholder="tx('Digita {value0}', { value0: expected })"
      />
    </UFormField>
  </div>
</template>
