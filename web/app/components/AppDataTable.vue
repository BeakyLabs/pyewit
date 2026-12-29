<script setup lang="ts" generic="T extends object">
import { useAppLocale } from "~/composables/preferences";
import AppSearch from "~/components/AppSearch.vue";
import AppToolbar from "~/components/AppToolbar.vue";
import UButton from "@nuxt/ui/components/Button.vue";
import UTable from "@nuxt/ui/components/Table.vue";
import type { TableColumn } from "@nuxt/ui";
import { designUi } from "~/design-system/patterns";
const props = defineProps<{
  data: T[];
  columns: TableColumn<T>[];
  caption: string;
  loading: boolean;
  failed: boolean;
  searchAlign?: "start" | "end";
  query: string;
}>();
const emit = defineEmits<{ search: [query: string]; retry: [] }>();
import { ref, watch } from "vue";
const search = ref(props.query);
watch(
  () => props.query,
  (q) => {
    search.value = q;
  },
);
const { tx } = useAppLocale();
</script>
<template>
  <div class="min-w-0 max-w-full ds-stack-section">
    <AppToolbar
      ><slot name="filters" /><AppSearch
        v-model="search"
        :align="searchAlign"
        @search="$event !== query && emit('search', $event)"
    /></AppToolbar>
    <span v-if="loading" role="status" class="sr-only">{{
      tx("Caricamento…")
    }}</span>
    <UTable
      :data="data"
      :columns="columns"
      :loading="loading"
      :caption="caption"
      class="ds-table w-full"
      :ui="designUi.table"
    >
      <template #empty
        ><span role="status">{{
          failed ? tx("Caricamento non riuscito.") : tx("Nessun risultato")
        }}</span
        ><UButton
          v-if="failed"
          color="neutral"
          variant="outline"
          class="ds-mt-field"
          @click="emit('retry')"
          >{{ tx("Riprova") }}</UButton
        ></template
      >
      <template #name-cell="{ row }"
        ><slot name="name" :item="row.original"
      /></template>
      <template #status-cell="{ row }"
        ><slot name="status" :item="row.original"
      /></template>
      <template #actions-cell="{ row }"
        ><slot name="actions" :item="row.original"
      /></template>
    </UTable>
    <slot name="footer" />
  </div>
</template>
