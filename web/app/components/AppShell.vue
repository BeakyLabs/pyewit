<script setup lang="ts">
import { useAppLocale } from "~/composables/preferences";
import AppLanguageSelect from "~/components/AppLanguageSelect.vue";
import AppLogo from "~/components/AppLogo.vue";
import { collapsed, appearance } from "~/composables/preferences";
defineProps<{ trail?: { label: string; name: string }[] }>();
const { tx } = useAppLocale();
</script>
<template>
  <div
    class="ds-shell relative isolate flex min-h-svh flex-col ds-bg-canvas"
    :class="{ dark: !trail && !appearance.colors }"
    :data-ds-mode="!trail && !appearance.colors ? 'dark' : undefined"
    :data-collapsed="collapsed"
  >
    <div v-if="!trail" class="ds-auth-background" aria-hidden="true" />
    <a
      href="#main-content"
      class="sr-only focus:not-sr-only focus:absolute focus:ds-layer-overlay focus:ds-bg-canvas focus:ds-p-field"
      >{{ tx("Vai al contenuto") }}</a
    >
    <slot name="sidebar" />
    <div
      class="flex min-w-0 flex-1 flex-col"
      :class="{ 'ds-shell-content': trail }"
    >
      <header
        class="ds-header flex flex-wrap items-center justify-between ds-gap-related sm:ds-gap-field"
        :class="
          trail
            ? 'sticky top-0 ds-layer-header ds-divider-bottom ds-border ds-bg-canvas ds-px-compact ds-py-compact'
            : 'ds-px-group ds-py-group sm:ds-px-wide lg:ds-px-spacious'
        "
      >
        <nav
          v-if="trail"
          :aria-label="tx('Percorso corrente')"
          class="flex min-w-0 flex-1 items-center ds-gap-compact"
        >
          <ol
            class="flex min-w-0 flex-1 flex-wrap items-start ds-gap-x-related ds-gap-y-compact"
          >
            <li
              v-for="(level, i) in trail"
              :key="level.label"
              class="flex items-end min-w-0 max-w-full ds-gap-related"
            >
              <span
                v-if="i"
                aria-hidden="true"
                class="ds-pb-compact ds-text-muted"
                >/</span
              >
              <div class="min-w-0">
                <span
                  class="block ds-type-metadata leading-tight ds-font-normal ds-text-muted"
                  >{{ level.label }}</span
                >
                <div class="flex ds-min-h-control items-center">
                  <span
                    class="ds-max-w-label truncate ds-type-body ds-font-medium xl:ds-max-w-picker"
                    :title="level.name"
                    >{{ level.name }}</span
                  >
                </div>
              </div>
            </li>
          </ol>
        </nav>
        <AppLogo v-else />
        <slot name="tools"><AppLanguageSelect /></slot>
      </header>
      <main
        id="main-content"
        tabindex="-1"
        class="ds-page min-w-0 flex-1"
        :class="trail ? '' : 'grid place-items-center'"
      >
        <div class="w-full" :class="trail ? '' : 'mx-auto ds-width-content'">
          <slot />
        </div>
      </main>
    </div>
  </div>
</template>
