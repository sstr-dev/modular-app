import { useQuery } from "@tanstack/react-query"
import { AppSettingsService, type AppSettingsValues_Output } from "@/client"
import { appSettingsPublicInfoOptions } from "@/client/@tanstack/react-query.gen"

export type AppSettings = AppSettingsValues_Output

/** Uncached read for route guards (`beforeLoad`). */
export async function readPublicAppSettings(signal?: AbortSignal) {
  return (
    await AppSettingsService.settingsPublicInfo({ signal, timeout: 10000 })
  ).data
}

export function registrationAllowed(settings: AppSettings) {
  return (
    settings.registration_enabled &&
    settings.password_login_enabled &&
    settings.auth_mode !== "disabled"
  )
}

export default function useAppSettings() {
  return useQuery({
    ...appSettingsPublicInfoOptions({ timeout: 10000 }),
    retry: false,
  })
}
