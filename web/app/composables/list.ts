import { ref, onScopeDispose } from "vue";
export const pageSizes = [10, 20, 50, 100];
function fromQuery() {
  const params = new URLSearchParams(location.search);
  const page = Number(params.get("page"));
  const size = Number(params.get("size"));
  return {
    page: Number.isSafeInteger(page) && page > 0 && page <= 100000 ? page : 1,
    size: pageSizes.includes(size) ? size : 20,
    query: (params.get("q") ?? "").slice(0, 160),
    states: params
      .getAll("state")
      .filter((v) => v === "active" || v === "pending"),
  };
}
export function useList() {
  const filters = ref(fromQuery());
  function update(changes: Partial<ReturnType<typeof fromQuery>>) {
    const next = { ...filters.value, page: 1, ...changes };
    const url = new URL(location.href);
    const p = url.searchParams;
    for (const key of ["q", "page", "size", "state"]) p.delete(key);
    if (next.query) p.set("q", next.query);
    if (next.page !== 1) p.set("page", String(next.page));
    if (next.size !== 20) p.set("size", String(next.size));
    for (const state of next.states) p.append("state", state);
    if (url.href !== location.href) history.pushState(null, "", url);
    filters.value = next;
  }
  function restore() {
    filters.value = fromQuery();
  }
  window.addEventListener("popstate", restore);
  onScopeDispose(() => window.removeEventListener("popstate", restore));
  return { filters, update };
}
