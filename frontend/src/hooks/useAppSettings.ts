import { useQuery } from "@tanstack/react-query"
import { type AppSettingsValues_Output, SettingsService } from "@/client"
import { settingsPublicInfoOptions } from "@/client/@tanstack/react-query.gen"

export type AppSettings = AppSettingsValues_Output

/** Uncached read for route guards (`beforeLoad`). */
export async function readPublicAppSettings(signal?: AbortSignal) {
  return (await SettingsService.publicInfo({ signal, timeout: 10000 })).data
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
    ...settingsPublicInfoOptions({ timeout: 10000 }),
    retry: false,
  })
}
