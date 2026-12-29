import { useAppLocale } from "~/composables/preferences";
import { useToast } from "@nuxt/ui/composables/useToast";
import type { ToastProps } from "@nuxt/ui";

export function useAppNotification() {
  const toast = useToast();
  const { tx } = useAppLocale();
  function show(options: {
    title?: string;
    description?: string;
    color?: string;
    icon?: string;
    actions?: ToastProps["actions"];
  }) {
    const rawTitle = options.title?.trim();
    const description = options.description
      ? tx(options.description)
      : undefined;
    if (!rawTitle && !description) return;
    const variants = {
      error: [tx("Errore"), "i-lucide-circle-alert"],
      success: [tx("Operazione completata"), "i-lucide-circle-check"],
      warning: [tx("Attenzione"), "i-lucide-info"],
      info: [tx("Informazione"), "i-lucide-info"],
    } as const;
    const color =
      options.color === "error" ||
      options.color === "success" ||
      options.color === "warning"
        ? options.color
        : "info";
    const [fallback, icon] = variants[color];
    const title = rawTitle || fallback;
    return toast.add({
      id: JSON.stringify([color, title, description]),
      title,
      description,
      color,
      icon: options.icon || icon,
      duration: options.color === "error" ? 15000 : 6000,
      type: options.color === "error" ? "foreground" : "background",
      orientation: "vertical",
      actions: [
        ...(options.actions || []).map((action) => ({
          ...action,
          color: "neutral" as const,
          variant: "soft" as const,
          closeOnClick: true,
        })),
        ...(options.color === "error"
          ? [
              {
                label: tx("Copia"),
                icon: "i-lucide-copy",
                color: "neutral" as const,
                variant: "ghost" as const,
                closeOnClick: false,
                onClick: async () => {
                  try {
                    await navigator.clipboard.writeText(
                      [title, description].filter(Boolean).join("\n"),
                    );
                  } catch {
                    show({
                      color: "warning",
                      title: tx("Copia non disponibile."),
                    });
                  }
                },
              },
            ]
          : []),
      ],
      close: { color: "neutral", variant: "ghost" },
      class:
        options.color === "error"
          ? "forgia-notification forgia-notification-error"
          : "forgia-notification",
    });
  }
  return { show, clear: toast.clear };
}
