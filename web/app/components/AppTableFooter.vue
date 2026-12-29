<script setup lang="ts">
import { useAppLocale } from "~/composables/preferences";
import AppIconAction from "~/components/AppIconAction.vue";
import AppSelectMenu from "~/components/AppSelectMenu.vue";
import UPagination from "@nuxt/ui/components/Pagination.vue";
import { pageSizes } from "~/composables/list";
defineProps<{
  total: number | null;
  hasMore?: boolean;
  page: number;
  pageSize: number;
  busy?: boolean;
}>();
const emit = defineEmits<{
  page: [value: number];
  pageSize: [value: number];
}>();
const { tx } = useAppLocale();
</script>
<template>
  <div
    class="app-table-footer flex flex-wrap items-center justify-between ds-gap-related ds-px-micro ds-py-related"
  >
    <span class="ds-type-metadata ds-text-muted" role="status">{{
      total === null
        ? tx("Pagina {value0}", { value0: page })
        : tx("Totale: {value0}", { value0: total })
    }}</span>
    <div class="flex flex-wrap items-center ds-gap-compact">
      <label class="flex items-center ds-gap-related ds-type-metadata"
        ><span>{{ tx("Righe per pagina") }}</span
        ><AppSelectMenu
          :model-value="pageSize"
          :items="pageSizes"
          :aria-label="tx('Righe per pagina')"
          class="ds-w-image"
          size="xs"
          variant="ghost"
          color="neutral"
          @update:model-value="emit('pageSize', Number($event))"
      /></label>
      <UPagination
        size="xs"
        variant="ghost"
        active-variant="soft"
        color="neutral"
        v-if="total !== null && total > pageSize"
        :page="page"
        :total="total"
        :items-per-page="pageSize"
        :sibling-count="0"
        :disabled="busy"
        @update:page="emit('page', $event)"
      />
      <div
        v-if="total === null && (page > 1 || hasMore)"
        class="flex items-center ds-gap-related"
      >
        <AppIconAction
          icon="i-lucide-chevron-left"
          :label="tx('Pagina precedente')"
          :disabled="page === 1 || busy"
          @click="emit('page', page - 1)"
        />
        <AppIconAction
          icon="i-lucide-chevron-right"
          :label="tx('Pagina successiva')"
          :disabled="!hasMore || busy"
          @click="emit('page', page + 1)"
        />
      </div>
    </div>
  </div>
</template>
