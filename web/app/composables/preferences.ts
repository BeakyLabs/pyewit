import { computed, ref, watchEffect, watch, useTemplateRef } from "vue";
import {
  customThemeSchema,
  themeVariables,
  themePresets,
  encodeTheme,
  type CustomTheme,
} from "#shared/appearance/themes";
import {
  interfaceDensity,
  type InterfaceDensity,
} from "#shared/appearance/density";
import { z, type ZodType } from "zod";
import english from "#shared/en.json";

export const localeOptions = [
  { label: "Italiano", value: "it" },
  { label: "English", value: "en" },
];
const cookiePrefix = import.meta.env.MODE === "lab" ? "forgia-lab-" : "forgia-";
function read(name: string) {
  const key = cookiePrefix + name + "=";
  const part = document.cookie.split("; ").find((item) => item.startsWith(key));
  return part?.slice(key.length);
}
function decode(key: string) {
  try {
    return decodeURIComponent(read(key) ?? "");
  } catch {
    return "";
  }
}
function write(name: string, value: string) {
  const encoded = encodeURIComponent(value);
  try {
    document.cookie =
      cookiePrefix +
      name +
      "=" +
      encoded +
      "; Path=/; SameSite=Lax; Max-Age=31536000";
    return read(name) === encoded;
  } catch {
    return false;
  }
}
function theme(key: string) {
  try {
    return customThemeSchema.parse(JSON.parse(decode(key)));
  } catch {
    return null;
  }
}
function normalize(value: unknown) {
  return value === "en" ? "en" : "it";
}
const language = ref(normalize(decode("language")));
const locale = computed({
  get: () => language.value,
  set: (value: string) => {
    language.value = normalize(value);
    write("language", language.value);
  },
});
export const collapsed = ref(decode("sidebar") === "closed");
export function toggle() {
  collapsed.value = !collapsed.value;
  write("sidebar", collapsed.value ? "closed" : "open");
}
function personalized(colors: CustomTheme | null) {
  return colors &&
    !themePresets.some((p) => encodeTheme(p.colors) === encodeTheme(colors))
    ? colors
    : null;
}
function restore() {
  const settings = decode("appearance");
  if (settings) {
    try {
      return z
        .object({
          dark: z.boolean(),
          density: z.enum(["compact", "standard", "large"]),
          colors: customThemeSchema.nullable(),
          saved: customThemeSchema.nullable(),
        })
        .strict()
        .parse(JSON.parse(settings));
    } catch {
      // Ignore malformed snapshots and restore validated individual preferences.
    }
  }
  const mode = decode("color-mode");
  return {
    density: interfaceDensity(decode("density")),
    dark:
      mode === "dark" ||
      (mode !== "light" && matchMedia("(prefers-color-scheme: dark)").matches),
    colors: decode("palette") === "custom" ? theme("custom-theme") : null,
    saved:
      personalized(theme("saved-theme")) ?? personalized(theme("custom-theme")),
  };
}
export const appearance = ref(restore());
export function applyPreferences() {
  let variables: string[] = [];
  watchEffect(() => {
    const root = document.documentElement;
    const { density, dark, colors } = appearance.value;
    root.lang = locale.value;
    root.dataset.density = density;
    root.classList.toggle("dark", dark);
    root.dataset.palette = colors ? "custom" : "mint";
    for (const name of variables) root.style.removeProperty(name);
    variables = [];
    if (colors)
      for (const [key, value] of Object.entries(themeVariables(colors))) {
        root.style.setProperty(key, value);
        variables.push(key);
      }
  });
}
export function saveAppearance(
  colors: CustomTheme | null,
  dark: boolean,
  density: InterfaceDensity,
) {
  const next = colors && customThemeSchema.parse(colors);
  const saved = personalized(next) ?? appearance.value.saved;
  const snapshot = {
    colors: next,
    dark,
    density: interfaceDensity(density),
    saved,
  };
  if (!write("appearance", JSON.stringify(snapshot))) return false;
  appearance.value = snapshot;
  return true;
}
const catalog: Record<string, string> = english;
function tx(source: string, params: Record<string, string | number> = {}) {
  const message =
    locale.value === "en" && Object.hasOwn(catalog, source)
      ? catalog[source]!
      : source;
  return message.replace(/\{(\w+)\}/g, (token, key) =>
    Object.hasOwn(params, key) ? String(params[key]) : token,
  );
}
function localizedSchema(schema: ZodType) {
  return {
    "~standard": {
      version: 1 as const,
      vendor: "forgia",
      validate(value: unknown) {
        const result = schema.safeParse(value);
        return result.success
          ? { value: result.data }
          : {
              issues: result.error.issues.map((issue) => ({
                path: issue.path,
                message: Object.hasOwn(catalog, issue.message)
                  ? tx(issue.message)
                  : tx("Controlla questo campo."),
              })),
            };
      },
    },
  };
}
export function useAppLocale() {
  return { locale, tx, localizedSchema };
}
export function useLocalizedForm() {
  const form = useTemplateRef<{
    getErrors(): unknown[];
    validate(options: { silent: true }): Promise<unknown>;
  }>("form");
  watch(locale, () => {
    if (form.value?.getErrors().length)
      void form.value.validate({ silent: true });
  });
  return form;
}
