import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react"

import {
  type Appearance,
  applyAppearance,
  loadAppearance,
  normalizeAppearance,
  storeAppearance,
  type Theme,
} from "@/lib/appearance"

export type { Theme }

type ThemeProviderProps = {
  children: React.ReactNode
  defaultTheme?: Theme
}

type ThemeProviderState = {
  /** Selected colour mode (may be "system"). */
  theme: Theme
  /** Mode actually shown. */
  resolvedTheme: "dark" | "light"
  setTheme: (theme: Theme) => void
  appearance: Appearance
  /** Apply and remember locally; returns the full new appearance. */
  setAppearance: (change: Partial<Appearance>) => Appearance
}

const ThemeProviderContext = createContext<ThemeProviderState | undefined>(
  undefined,
)

/**
 * Colour mode, accent, base tint and corner radius of the UI. The choice is
 * kept in the browser; `useAppearance` also saves it to the user profile and
 * `AppearanceSync` loads it from there after login.
 */
export function ThemeProvider({
  children,
  defaultTheme = "system",
}: ThemeProviderProps) {
  const [appearance, setState] = useState<Appearance>(() =>
    loadAppearance(defaultTheme),
  )
  const current = useRef(appearance)
  current.current = appearance
  const [resolvedTheme, setResolvedTheme] = useState<"dark" | "light">(() =>
    applyAppearance(appearance),
  )

  useEffect(() => {
    setResolvedTheme(applyAppearance(appearance))
    if (appearance.mode !== "system") return
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)")
    const handleChange = () => setResolvedTheme(applyAppearance(appearance))
    mediaQuery.addEventListener("change", handleChange)
    return () => mediaQuery.removeEventListener("change", handleChange)
  }, [appearance])

  const setAppearance = useCallback((change: Partial<Appearance>) => {
    const next = normalizeAppearance({ ...current.current, ...change })
    current.current = next
    storeAppearance(next)
    setState(next)
    return next
  }, [])

  const value: ThemeProviderState = {
    theme: appearance.mode,
    resolvedTheme,
    setTheme: (mode) => setAppearance({ mode }),
    appearance,
    setAppearance,
  }

  return (
    <ThemeProviderContext.Provider value={value}>
      {children}
    </ThemeProviderContext.Provider>
  )
}

export const useTheme = () => {
  const context = useContext(ThemeProviderContext)
  if (context === undefined)
    throw new Error("useTheme must be used within a ThemeProvider")
  return context
}
