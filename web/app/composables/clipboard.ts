import { ref, onScopeDispose } from "vue";
import { useAppLocale } from "./preferences";
export function useCopy() {
  const busy = ref(false),
    error = ref(""),
    copied = ref(false);
  const { tx } = useAppLocale();
  let disposed = false;
  onScopeDispose(() => {
    disposed = true;
  });
  async function copy(value: string) {
    if (busy.value) return;
    busy.value = true;
    copied.value = false;
    error.value = "";
    try {
      await navigator.clipboard.writeText(value);
      copied.value = !disposed;
    } catch {
      error.value = tx("Copia non disponibile.");
    } finally {
      busy.value = false;
    }
  }
  return { busy, error, copied, copy };
}
