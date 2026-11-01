import { useQuery } from "@tanstack/react-query"
import { client } from "@/client/client.gen"

export type AppSettings = {
  app_name: string
  public_url: string | null
  default_language: string
  default_timezone: string
  registration_enabled: boolean
  auth_mode: "required" | "optional" | "disabled"
  password_login_enabled: boolean
}

export async function readPublicAppSettings(signal?: AbortSignal) {
  return (
    await client.request<{ 200: AppSettings }, unknown, true>({
      url: "/api/v1/app-settings/public-info",
      method: "GET",
      signal,
      timeout: 10000,
      throwOnError: true,
    })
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
    queryKey: ["app-settings-public"],
    retry: false,
    queryFn: ({ signal }) => readPublicAppSettings(signal),
  })
}
