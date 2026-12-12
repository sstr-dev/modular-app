import type { Appearance_Output } from "@/client"

/** UI appearance as the backend stores it (`users.schemas.Appearance`). */
export type Appearance = Appearance_Output
export type Theme = Appearance["mode"]

type Option<T extends string> = { value: T; label: string }

export const ACCENTS = [
  { value: "teal", label: "Teal" },
  { value: "blue", label: "Blue" },
  { value: "violet", label: "Violet" },
  { value: "rose", label: "Rose" },
  { value: "orange", label: "Orange" },
  { value: "green", label: "Green" },
] as const satisfies readonly Option<Appearance["accent"]>[]

export const BASES = [
  { value: "neutral", label: "Neutral" },
  { value: "slate", label: "Slate" },
  { value: "stone", label: "Stone" },
  { value: "zinc", label: "Zinc" },
] as const satisfies readonly Option<Appearance["base"]>[]

export const RADII = [
  { value: "none", label: "None" },
  { value: "small", label: "Small" },
  { value: "default", label: "Default" },
  { value: "large", label: "Large" },
] as const satisfies readonly Option<Appearance["radius"]>[]

export const MODES = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "System" },
] as const satisfies readonly Option<Theme>[]

// index.html reads the same keys before first paint; keep them in sync.
export const STORAGE_KEY = "app-appearance"
const LEGACY_MODE_KEYS = ["app-theme", "vite-ui-theme"]

const pick = <T extends string>(
  options: readonly Option<T>[],
  value: unknown,
  fallback: T,
): T => options.find((option) => option.value === value)?.value ?? fallback

/** Fill missing or unknown fields with defaults. */
export const normalizeAppearance = (
  value: Partial<Record<keyof Appearance, unknown>> | null | undefined,
  defaultMode: Theme = "system",
): Appearance => ({
  mode: pick(MODES, value?.mode, defaultMode),
  accent: pick(ACCENTS, value?.accent, "teal"),
  base: pick(BASES, value?.base, "neutral"),
  radius: pick(RADII, value?.radius, "default"),
})

export const sameAppearance = (a: Appearance, b: Appearance) =>
  a.mode === b.mode &&
  a.accent === b.accent &&
  a.base === b.base &&
  a.radius === b.radius

export const loadAppearance = (defaultMode: Theme): Appearance => {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored) return normalizeAppearance(JSON.parse(stored), defaultMode)
    const legacy = LEGACY_MODE_KEYS.map((key) => localStorage.getItem(key))
    return normalizeAppearance({ mode: legacy.find(Boolean) }, defaultMode)
  } catch {
    // Storage unavailable or corrupt: start from the defaults.
    return normalizeAppearance(null, defaultMode)
  }
}

export const storeAppearance = (appearance: Appearance) => {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(appearance))
    for (const key of LEGACY_MODE_KEYS) localStorage.removeItem(key)
  } catch {
    // Private mode: the choice lasts for this page only.
  }
}

export const systemMode = (): "light" | "dark" =>
  window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"

/** Set mode class and variant attributes on <html> (styles in index.css). */
export const applyAppearance = (appearance: Appearance) => {
  const root = document.documentElement
  const mode = appearance.mode === "system" ? systemMode() : appearance.mode
  root.classList.remove("light", "dark")
  root.classList.add(mode)
  root.dataset.accent = appearance.accent
  root.dataset.base = appearance.base
  root.dataset.radius = appearance.radius
  return mode
}
