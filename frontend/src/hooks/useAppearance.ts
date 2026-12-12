import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useEffect } from "react"

import type { UserMePublic } from "@/client"
import {
  usersReadUserMeQueryKey,
  usersUpdateAppearanceMeMutation,
} from "@/client/@tanstack/react-query.gen"
import { useTheme } from "@/components/theme-provider"
import useAuth, { isLoggedIn } from "@/hooks/useAuth"
import {
  type Appearance,
  normalizeAppearance,
  sameAppearance,
} from "@/lib/appearance"
import { handleError } from "@/utils"
import useCustomToast from "./useCustomToast"

/**
 * Current appearance plus `change`, which applies a change at once and, when
 * logged in, saves it to the user profile so other devices pick it up.
 */
export function useAppearance() {
  const { appearance, setAppearance, resolvedTheme } = useTheme()
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const save = useMutation({
    ...usersUpdateAppearanceMeMutation(),
    onError: handleError.bind(showErrorToast),
  })

  const change = (patch: Partial<Appearance>) => {
    const next = setAppearance(patch)
    if (!isLoggedIn()) return
    // Update the cached user first, so `useAppearanceSync` does not put the
    // old server value back while the request is running.
    queryClient.setQueryData<UserMePublic>(usersReadUserMeQueryKey(), (user) =>
      user ? { ...user, appearance: next } : user,
    )
    save.mutate({ body: next })
  }

  return { appearance, resolvedTheme, change }
}

/** Apply the appearance saved in the profile once the user is loaded. */
export function useAppearanceSync() {
  const { user } = useAuth()
  const { appearance, setAppearance } = useTheme()
  const saved = user?.appearance
  const mode = saved?.mode
  const accent = saved?.accent
  const base = saved?.base
  const radius = saved?.radius

  // Runs only when the saved value changes; a local change that differs from
  // it (made before login, or while logged out) yields to the profile.
  // biome-ignore lint/correctness/useExhaustiveDependencies: appearance is read, not tracked
  useEffect(() => {
    if (!mode) return
    const next = normalizeAppearance({ mode, accent, base, radius })
    if (!sameAppearance(next, appearance)) setAppearance(next)
  }, [mode, accent, base, radius, setAppearance])
}
