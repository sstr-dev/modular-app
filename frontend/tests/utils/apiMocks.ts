import type { Route } from "@playwright/test"
import type {
  ApplicationMenu,
  AppSettingsValues_Output,
  DispatchesPublic,
  FilamentLibrary,
  InventoryStatus,
  NfcReader,
  PluginMenu,
  PrinterEnergy,
  PrinterOverview,
  PrintMediaPublic,
  ScanStation,
  Token,
  UserMePublic,
  UserWithRolesPublic,
} from "../../src/client"

export function mockUser(
  overrides: Partial<UserMePublic & UserWithRolesPublic> = {},
): UserMePublic & UserWithRolesPublic {
  return {
    id: "user",
    email: "test@example.com",
    full_name: "Test User",
    is_active: true,
    is_superuser: false,
    is_service_account: false,
    permissions: [],
    roles: [],
    oidc_roles: [],
    password_login_enabled: true,
    created_at: null,
    last_login_at: null,
    appearance: null,
    ...overrides,
  }
}

export function mockPrinter(
  overrides: Partial<PrinterOverview> = {},
): PrinterOverview {
  return {
    id: "printer",
    name: "Workshop",
    provider: "moonraker",
    group: null,
    model: null,
    detected_model: null,
    detected_name: null,
    detected_version: null,
    is_active: true,
    is_held: false,
    loaded_material: null,
    loaded_color: null,
    spool_provider: null,
    spool_id: null,
    tool_count: 1,
    tools: [],
    connection: "unknown",
    state: "unknown",
    message: null,
    observed_at: null,
    filename: null,
    progress: null,
    print_duration: null,
    estimated_duration: null,
    current_layer: null,
    total_layers: null,
    current_object: null,
    active_tool: null,
    filament_used_mm: null,
    active_material_slot: null,
    last_material_slot: null,
    material_slots: [],
    material_units: [],
    temperatures: [],
    cameras: [],
    ...overrides,
  }
}

/** Shared layout responses, used only after a spec's own endpoint handlers. */
export async function mockApiFallback(route: Route): Promise<void> {
  const request = route.request()
  const path = new URL(request.url()).pathname.replace(/^\/api\/v1/, "")
  if (path === "/login/refresh" && request.method() === "POST") {
    const token = request.headers().authorization?.replace(/^Bearer /i, "")
    if (!token) throw new Error("Session refresh requires a bearer token")
    return route.fulfill({
      json: { access_token: token, token_type: "bearer" } satisfies Token,
    })
  }
  if (request.method() === "GET") {
    switch (path) {
      case "/app-settings/public-info":
        return route.fulfill({
          json: {
            app_name: "Workshop",
            public_url: null,
            default_language: "en",
            default_timezone: "UTC",
            registration_enabled: true,
            auth_mode: "required",
            password_login_enabled: true,
          } satisfies AppSettingsValues_Output,
        })
      case "/oidc/public-info":
        return route.fulfill({ json: { enabled: false, providers: [] } })
      case "/spool-inventory/status":
        return route.fulfill({
          json: {
            provider: null,
            label: null,
            enabled: false,
            reachable: false,
            version: null,
            error: null,
            last_sync_at: null,
            pending_usage: 0,
            foreign_references: 0,
          } satisfies InventoryStatus,
        })
      case "/production/dispatches":
        return route.fulfill({
          json: { data: [], count: 0 } satisfies DispatchesPublic,
        })
      case "/filaments/":
        return route.fulfill({
          json: { types: [], colors: [] } satisfies FilamentLibrary,
        })
      case "/print-media":
        return route.fulfill({ json: [] satisfies PrintMediaPublic[] })
      case "/nfc/readers":
        return route.fulfill({ json: [] satisfies NfcReader[] })
      case "/nfc/stations":
        return route.fulfill({ json: [] satisfies ScanStation[] })
      case "/printer-dashboard/energy":
        return route.fulfill({ json: [] satisfies PrinterEnergy[] })
      case "/apps/menu":
        return route.fulfill({
          json: { data: [], count: 0 } satisfies ApplicationMenu,
        })
      case "/plugin-menu/":
        return route.fulfill({ json: { data: [] } satisfies PluginMenu })
    }
  }
  throw new Error(`Unmocked API request: ${request.method()} ${path}`)
}
