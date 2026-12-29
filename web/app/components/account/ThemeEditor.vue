<script setup lang="ts">
import { computed, ref, reactive, watch } from "vue";
import { useCopy } from "~/composables/clipboard";
import { useLocalizedForm, useAppLocale } from "~/composables/preferences";
import AppColorInput from "~/components/AppColorInput.vue";
import AppInput from "~/components/AppInput.vue";
import AppLanguageSelect from "~/components/AppLanguageSelect.vue";
import AppNotice from "~/components/AppNotice.vue";
import AppSection from "~/components/AppSection.vue";
import AppThemePreview from "~/components/AppThemePreview.vue";
import AppThemeSwatch from "~/components/AppThemeSwatch.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UForm from "@nuxt/ui/components/Form.vue";
import UFormField from "@nuxt/ui/components/FormField.vue";
import URadioGroup from "@nuxt/ui/components/RadioGroup.vue";
import UTabs from "@nuxt/ui/components/Tabs.vue";
import { appearance } from "~/composables/preferences";
import {
  defaultThemes,
  customThemeSchema,
  themePresets,
  randomTheme,
  encodeTheme,
  decodeTheme,
  type CustomTheme,
} from "#shared/appearance/themes";
import type { InterfaceDensity } from "#shared/appearance/density";
const props = defineProps<{
  initial: CustomTheme | null;
  initialDensity: InterfaceDensity;
}>();
import { designUi } from "~/design-system/patterns";
const density = ref<InterfaceDensity>(props.initialDensity);
const tab = ref("colors");
const tabs = computed(() => [
  {
    label: tx("Colori"),
    value: "colors",
    slot: "colors",
    icon: "i-lucide-palette",
  },
  {
    label: tx("Dimensioni"),
    value: "size",
    slot: "size",
    icon: "i-lucide-panels-top-left",
  },
  {
    label: tx("Lingua"),
    value: "language",
    slot: "language",
    icon: "i-lucide-globe",
  },
]);
const emit = defineEmits<{
  save: [
    theme: CustomTheme | null,
    mode: "light" | "dark",
    density: InterfaceDensity,
  ];
}>();
useLocalizedForm();
const { tx, localizedSchema } = useAppLocale();

const sizes = computed(() => [
  { label: tx("Compatta"), value: "compact" },
  { label: tx("Standard"), value: "standard" },
  { label: tx("Confortevole"), value: "large" },
]);
const mode = ref<"light" | "dark">(appearance.value.dark ? "dark" : "light");
const draft = reactive<CustomTheme>({
  ...(props.initial ?? defaultThemes[mode.value]),
});
const mint = ref(props.initial === null);
const fields = computed(() => [
  {
    key: "sidebar" as const,
    label: tx("Sidebar"),
    description: tx("La navigazione a sinistra"),
  },
  {
    key: "selected" as const,
    label: tx("Selezione"),
    description: tx("La pagina attiva nella sidebar"),
  },
  {
    key: "accent" as const,
    label: tx("Accento"),
    description: tx("Pulsanti e indicatori"),
  },
  {
    key: "background" as const,
    label: tx("Sfondo"),
    description: tx("Pagine e pannelli"),
  },
]);
const valid = computed(() => customThemeSchema.safeParse(draft));
const preview = computed(() =>
  valid.value.success ? valid.value.data : defaultThemes[mode.value],
);
const selectedCode = computed(() =>
  valid.value.success ? encodeTheme(valid.value.data) : "",
);
const code = ref(selectedCode.value);
const codeError = ref(false);
const { copied, error, copy } = useCopy();
function syncCode() {
  code.value = encodeTheme(draft);
  codeError.value = false;
}
watch(
  draft,
  () => {
    mint.value = false;
    if (valid.value.success) syncCode();
  },
  { flush: "sync" },
);
function applyTheme(colors: CustomTheme | null, nextMode = mode.value) {
  mode.value = nextMode;
  Object.assign(draft, colors ?? defaultThemes[nextMode]);
  // Explicit choices also apply when none of the four fields changed.
  mint.value = colors === null;
  syncCode();
}
function generateTheme() {
  const nextMode = Math.random() < 0.5 ? "light" : "dark";
  applyTheme(randomTheme(nextMode), nextMode);
}
function importCode() {
  const parsed = decodeTheme(code.value);
  if (!parsed.success) {
    codeError.value = true;
    return;
  }
  const canonical = encodeTheme(parsed.data);
  const preset = themePresets.find(
    (item) => encodeTheme(item.colors) === canonical,
  );
  applyTheme(parsed.data, preset?.mode);
}
function save() {
  emit(
    "save",
    mint.value ? null : customThemeSchema.parse(draft),
    mode.value,
    density.value,
  );
}
</script>
<template>
  <UForm
    ref="form"
    id="appearance-form"
    :state="draft"
    :schema="localizedSchema(customThemeSchema)"
    class="ds-settings-form"
    @submit="save"
  >
    <UTabs
      v-model="tab"
      :items="tabs"
      orientation="vertical"
      :ui="designUi.settingsTabs"
      :unmount-on-hide="false"
      :aria-label="tx('Sezioni Aspetto')"
    >
      <template #language>
        <AppSection variant="framed" :title="tx('Lingua')">
          <UFormField
            :description="
              tx(
                'Seleziona la lingua dell’interfaccia. I contenuti inseriti dalle persone non vengono tradotti.',
              )
            "
          >
            <AppLanguageSelect class="w-full sm:ds-w-picker" />
          </UFormField>
          <p class="ds-mt-field ds-type-metadata ds-text-muted">
            {{
              tx(
                "La scelta si applica subito e viene conservata in questo browser.",
              )
            }}
          </p>
        </AppSection>
      </template>
      <template #size>
        <AppSection
          variant="framed"
          :title="tx('Dimensione dell’interfaccia')"
          :description="
            tx('Scegli la densità di testi e controlli nell’interfaccia.')
          "
        >
          <URadioGroup
            v-model="density"
            :items="sizes"
            :aria-label="tx('Dimensione dell’interfaccia')"
            variant="card"
            orientation="horizontal"
          />
          <section class="ds-mt-section ds-stack-field">
            <h3 class="ds-type-body ds-font-semibold">
              {{ tx("Anteprima delle dimensioni") }}
            </h3>
            <AppThemePreview
              :theme="preview"
              :density="density"
              :aria-label="tx('Anteprima delle dimensioni')"
            />
          </section>
        </AppSection>
      </template>
      <template #colors
        ><div class="flex min-w-0 flex-col ds-gap-section">
          <AppSection
            variant="framed"
            :title="tx('Colori dell’interfaccia')"
            :description="
              tx('Scegli un preset o personalizza i colori del tema.')
            "
          />
          <AppSection variant="framed" class="ds-stack-field">
            <div
              class="flex flex-wrap items-center justify-between ds-gap-related"
            >
              <h3 class="ds-type-body ds-font-semibold">{{ tx("Preset") }}</h3>
            </div>
            <div
              class="grid grid-cols-2 ds-gap-related sm:grid-cols-4 lg:grid-cols-6"
              :aria-label="tx('Preset dei temi')"
            >
              <button
                v-for="presetValue in themePresets"
                :key="presetValue.id"
                type="button"
                class="flex ds-min-h-control-large min-w-0 cursor-pointer items-center ds-gap-compact ds-radius-container ds-outline ds-px-compact ds-py-related text-left ds-focus-offset focus-visible:ds-focus-width focus-visible:ds-focus-color"
                :class="
                  selectedCode === encodeTheme(presetValue.colors)
                    ? 'ds-border-active ds-bg-accent-subtle'
                    : 'ds-border'
                "
                :aria-label="presetValue.name"
                :aria-pressed="selectedCode === encodeTheme(presetValue.colors)"
                @click="applyTheme(presetValue.colors, presetValue.mode)"
              >
                <span class="flex shrink-0 -space-x-1" aria-hidden="true">
                  <AppThemeSwatch
                    v-for="(color, index) in [
                      presetValue.colors.sidebar,
                      presetValue.colors.accent,
                      presetValue.colors.background,
                    ]"
                    :key="index"
                    :color="color"
                  />
                </span>
                <span class="truncate ds-type-body">{{
                  presetValue.name
                }}</span>
              </button>
            </div>
          </AppSection>
          <div class="flex flex-wrap ds-gap-related">
            <UButton
              type="button"
              color="neutral"
              variant="outline"
              icon="i-lucide-shuffle"
              size="sm"
              @click="generateTheme"
              >{{ tx("Genera palette casuale") }}</UButton
            >
            <UButton
              color="neutral"
              variant="outline"
              @click="applyTheme(null)"
              >{{ tx("Ripristina menta") }}</UButton
            >
            <UButton
              v-if="appearance.saved"
              color="neutral"
              variant="outline"
              @click="applyTheme(appearance.saved)"
              >{{ tx("Palette personalizzata") }}</UButton
            >
          </div>
          <div class="grid items-stretch ds-gap-section md:grid-cols-2">
            <div>
              <AppSection variant="framed" class="h-full">
                <fieldset
                  class="grid min-w-0 grid-cols-1 ds-gap-field sm:grid-cols-2"
                >
                  <legend class="ds-mb-field ds-type-body ds-font-semibold">
                    {{ tx("Colori del tema") }}
                  </legend>
                  <UFormField
                    v-for="field in fields"
                    :key="field.key"
                    :name="field.key"
                    class="ds-radius-container ds-outline ds-border ds-bg-subtle ds-p-compact"
                  >
                    <div class="flex flex-wrap items-center ds-gap-related">
                      <AppColorInput
                        v-model="draft[field.key]"
                        :aria-label="
                          tx('Colore {value0}', { value0: field.label })
                        "
                        class="ds-size-control shrink-0 cursor-pointer ds-radius-control ds-outline ds-border ds-bg-transparent ds-p-micro"
                      />
                      <div class="min-w-0 flex-1">
                        <p class="ds-type-body ds-font-medium">
                          {{ field.label }}
                        </p>
                        <p class="ds-type-metadata ds-text-muted">
                          {{ field.description }}
                        </p>
                      </div>
                      <AppInput
                        v-model="draft[field.key]"
                        :aria-label="
                          tx('Codice colore {value0}', { value0: field.label })
                        "
                        class="w-full"
                        :maxlength="7"
                        spellcheck="false"
                      />
                    </div>
                  </UFormField>
                </fieldset>
              </AppSection>
            </div>
            <div class="flex min-w-0 flex-col ds-gap-section">
              <AppSection
                variant="framed"
                class="flex h-full flex-col ds-gap-field"
              >
                <h3 class="ds-type-body ds-font-semibold">
                  {{ tx("Anteprima del tema") }}
                </h3>
                <AppThemePreview
                  class="flex-1"
                  :theme="preview"
                  :density="density"
                  :aria-label="tx('Anteprima del tema')"
                />
              </AppSection>
            </div>
          </div>
          <AppSection
            variant="framed"
            class="ds-stack-field ds-divider-top ds-border ds-pt-group"
          >
            <h3 class="ds-type-body ds-font-semibold">
              {{ tx("Codice del tema") }}
            </h3>
            <UFormField
              :error="
                codeError
                  ? tx(
                      'Inserisci quattro colori esadecimali separati da virgole.',
                    )
                  : undefined
              "
            >
              <div class="flex items-center ds-gap-related">
                <AppInput
                  v-model="code"
                  :placeholder="encodeTheme(preview)"
                  :aria-label="tx('Codice del tema')"
                  class="min-w-0 flex-1"
                  :maxlength="128"
                /><UButton
                  type="button"
                  color="neutral"
                  variant="outline"
                  icon="i-lucide-copy"
                  :aria-label="tx('Copia codice del tema')"
                  :disabled="!valid.success"
                  @click="copy(encodeTheme(preview))"
                />
              </div>
              <UButton
                class="ds-mt-related"
                type="button"
                color="neutral"
                variant="link"
                :disabled="!code.trim()"
                @click="importCode"
                >{{ tx("Applica codice") }}</UButton
              >
              <AppNotice v-if="copied" color="success" :title="tx('Copiato')" />
              <AppNotice
                color="error"
                :description="error"
                class="ds-mt-related"
              />
            </UFormField>
          </AppSection></div
      ></template>
    </UTabs>
  </UForm>
</template>
