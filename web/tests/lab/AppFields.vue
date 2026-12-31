<script setup lang="ts">
import { ref, reactive, onScopeDispose, useTemplateRef } from "vue";
import { useLocalizedForm, useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import AppFormActions from "~/components/AppFormActions.vue";
import AppInput from "~/components/AppInput.vue";
import AppPageHeading from "~/components/AppPageHeading.vue";
import AppSection from "~/components/AppSection.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UForm from "@nuxt/ui/components/Form.vue";
import UFormField from "@nuxt/ui/components/FormField.vue";
import { z } from "zod";
import AppImageUpload from "~/components/AppImageUpload.vue";
useLocalizedForm();
const { tx, localizedSchema } = useAppLocale();
const state = reactive({ name: "", password: "" });
const schema = localizedSchema(
  z.object({
    name: z.string().trim().min(1),
    password: z.string().max(120, "Controlla questo campo."),
  }),
);
const upload = useTemplateRef("editor");
const logo = ref<File>();
const revision = ref(0);
const notice = useAppNotification();
const busy = ref(false);
let disposed = false;
onScopeDispose(() => {
  disposed = true;
  window.recordImageStep?.("disposed");
});
function invalid() {
  window.recordImageStep?.("invalid");
}
async function submit() {
  window.recordImageStep?.("validated");
  busy.value = true;
  try {
    const pending = upload.value!.prepare();
    window.recordImageStep?.("prepare");
    const result = await pending;
    if (disposed) return;
    if (result !== undefined) logo.value = result ?? undefined;
    revision.value++;
    window.recordImageStep?.("committed");
    notice.show({ description: tx("Operazione completata"), color: "success" });
  } catch {
    if (!disposed)
      notice.show({ color: "error", title: tx("Immagine non disponibile.") });
  } finally {
    busy.value = false;
    window.recordImageStep?.("settled");
  }
}
</script>
<template>
  <AppPageHeading :description="tx('Nome')" :title="tx('Modulo')" />
  <AppSection class="ds-width-form">
    <UForm
      ref="form"
      :schema="schema"
      :state="state"
      class="ds-stack-field"
      @submit="submit"
      @error="invalid"
    >
      <UFormField :label="tx('Nome')" name="name" required
        ><AppInput :aria-label="tx('Nome')" v-model="state.name" class="w-full"
      /></UFormField>
      <UFormField :label="tx('Password')" name="password"
        ><AppInput
          v-model="state.password"
          class="w-full"
          type="password"
          autocomplete="off"
      /></UFormField>
      <AppImageUpload
        :key="revision"
        ref="editor"
        :name="state.name"
        :original="logo"
        :disabled="busy"
      />
      <AppFormActions
        ><UButton type="submit" :loading="busy">{{
          tx("Salva")
        }}</UButton></AppFormActions
      >
    </UForm>
  </AppSection>
</template>
