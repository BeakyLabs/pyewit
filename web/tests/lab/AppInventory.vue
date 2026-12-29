<script setup lang="ts">
import { computed, ref, onScopeDispose, watch } from "vue";
import { useAppLocale } from "~/composables/preferences";
import { useAppNotification } from "~/composables/useAppNotification";
import AppConfirmModal from "~/components/AppConfirmModal.vue";
import AppDataTable from "~/components/AppDataTable.vue";
import AppInlineLink from "~/components/AppInlineLink.vue";
import AppPageHeading from "~/components/AppPageHeading.vue";
import AppSection from "~/components/AppSection.vue";
import AppSelectMenu from "~/components/AppSelectMenu.vue";
import AppSplitButton from "~/components/AppSplitButton.vue";
import AppStatusBadge from "~/components/AppStatusBadge.vue";
import AppTableFooter from "~/components/AppTableFooter.vue";
import AppIconAction from "~/components/AppIconAction.vue";
import UDropdownMenu from "@nuxt/ui/components/DropdownMenu.vue";
import { useList } from "~/composables/list";
const { tx } = useAppLocale();
const { filters, update } = useList();
const notice = useAppNotification();
const state = ref("ready");
const rows = Array.from({ length: 45 }, (_, index) => ({
  id: index,
  name: "Studio " + String(index + 1).padStart(2, "0"),
  status: index % 3 === 0 ? ("pending" as const) : ("active" as const),
}));
const filtered = computed(() =>
  rows.filter(
    (item) =>
      (!filters.value.states.length ||
        filters.value.states.includes(item.status)) &&
      item.name.toLowerCase().includes(filters.value.query.toLowerCase()),
  ),
);
const page = computed(() =>
  Math.min(
    filters.value.page,
    Math.max(1, Math.ceil(filtered.value.length / filters.value.size)),
  ),
);
const data = computed(() =>
  state.value === "ready"
    ? filtered.value.slice(
        (page.value - 1) * filters.value.size,
        page.value * filters.value.size,
      )
    : [],
);
const columns = computed(() => [
  { accessorKey: "name", header: tx("Nome") },
  { accessorKey: "status", header: tx("Stato") },
  { id: "actions", header: tx("Azioni") },
]);
const labels = computed(() => [
  { value: "active", label: tx("Attivo") },
  { value: "pending", label: tx("In attesa") },
]);
const selected = ref("");
const busy = ref(false);
const open = ref(false);
watch(
  filters,
  () => {
    if (!busy.value) {
      open.value = false;
      selected.value = "";
    }
  },
  { flush: "sync" },
);
function confirm(text: string) {
  selected.value = text;
  open.value = true;
}
let timer: ReturnType<typeof setTimeout>;
onScopeDispose(() => clearTimeout(timer));
function simulate() {
  busy.value = true;
  timer = setTimeout(() => {
    busy.value = false;
    open.value = false;
    notice.show({ color: "success", title: tx("Operazione completata") });
  }, 1000);
}
function retry() {
  state.value = "loading";
  timer = setTimeout(() => {
    state.value = "ready";
  }, 650);
}
const unknown = ref(false);
const actions = computed(() => [
  {
    label: tx("Totale sconosciuto"),
    onSelect: () => (unknown.value = !unknown.value),
  },
  {
    label: tx("Simula errore"),
    onSelect: () => {
      state.value = "error";
      notice.show({ color: "error", title: tx("Caricamento non riuscito.") });
    },
  },
  {
    label: tx("Conferma multipla"),
    onSelect: () => confirm(tx("ELIMINA {count}", { count: 25 })),
  },
]);
</script>
<template>
  <AppPageHeading :title="tx('Elenco')"
    ><AppSplitButton
      :label="tx('Aggiorna')"
      icon="i-lucide-refresh-cw"
      :items="actions"
      :menu-label="tx('Altre azioni')"
      :disabled="state === 'loading'"
      @click="retry"
  /></AppPageHeading>
  <AppSection>
    <AppDataTable
      :data="data"
      :columns="columns"
      :caption="tx('Elenco')"
      :loading="state === 'loading'"
      :failed="state === 'error'"
      :query="filters.query"
      @search="update({ query: $event })"
      @retry="retry"
    >
      <template #filters
        ><AppSelectMenu
          :model-value="filters.states"
          :items="labels"
          multiple
          :filter-label="tx('Stato')"
          :aria-label="tx('Stato')"
          :placeholder="tx('Tutti')"
          class="ds-w-filter"
          @update:model-value="update({ states: $event })"
      /></template>
      <template #name="{ item }"
        ><AppInlineLink tone="link" @click="confirm(item.name)">{{
          item.name
        }}</AppInlineLink></template
      >
      <template #status="{ item }"
        ><AppStatusBadge
          :status="item.status === 'active' ? 'success' : 'warning'"
          :icon="
            item.status === 'active'
              ? 'i-lucide-circle-check'
              : 'i-lucide-clock'
          "
          >{{
            item.status === "active" ? tx("Attivo") : tx("In attesa")
          }}</AppStatusBadge
        ></template
      >
      <template #actions="{ item }"
        ><UDropdownMenu
          :items="[
            { label: tx('Rimuovi'), onSelect: () => confirm(item.name) },
          ]"
          ><AppIconAction
            icon="i-lucide-ellipsis"
            :label="
              tx('Azioni per {name}', { name: item.name })
            " /></UDropdownMenu
      ></template>
      <template #footer
        ><AppTableFooter
          :page="page"
          :page-size="filters.size"
          :has-more="page * filters.size < filtered.length"
          :total="!unknown && state === 'ready' ? filtered.length : null"
          :busy="state !== 'ready'"
          @page="update({ page: $event })"
          @page-size="update({ size: $event })"
      /></template>
    </AppDataTable>
  </AppSection>
  <AppConfirmModal
    v-model:open="open"
    :title="tx('Conferma')"
    :confirmation-text="selected"
    :confirm-label="tx('Conferma')"
    :busy="busy"
    @confirm="simulate"
  />
</template>
