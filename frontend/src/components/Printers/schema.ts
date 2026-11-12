import { z } from "zod"
import type { PrinterCreate, PrinterPublic, PrinterUpdate } from "@/client"
import { parseJson } from "@/components/Common/JsonEditor"

/** Frontend view of provider_settings; the API schema only declares it as JSON. */
export type ProviderSettings = {
  url?: string
  websocket?: {
    enabled?: boolean
    url?: string | null
    capture_events?: string[]
    objects?: Record<string, string[] | null> | null
    logging?: {
      send?: boolean
      receive?: boolean
      payload?: boolean
      events?: string[]
      level?: string
    }
  }
}

/** Providers with a built-in agent driver and simple URL/API-key settings. */
export const DRIVER_PROVIDERS = ["moonraker", "octoprint", "prusalink"]

export const MOONRAKER_VARIANTS = {
  default: "Default",
  creality: "Creality",
  creality_nexusp: "Creality NexusP",
} as const

const DEFAULT_CAPTURE =
  "notify_status_update, notify_klippy_ready, notify_klippy_shutdown, notify_klippy_disconnected"

export type PrinterFormValues = {
  name: string
  model: string
  group: string
  notes: string
  /** Number of tools (extruders), e.g. "8" for a Prusa INDX. */
  toolCount: number
  provider: string
  provider_variant: string
  /** Send connection settings at all (always on for new printers). */
  replaceConnection: boolean
  /** Raw JSON instead of the guided Moonraker form. */
  advanced: boolean
  parameters: string
  url: string
  apiKey: string
  clearApiKey: boolean
  wsEnabled: boolean
  wsUrl: string
  captureEvents: string
  logSend: boolean
  logReceive: boolean
  logPayload: boolean
  logEvents: string
  objects: string
}

export function toFormValues(printer?: PrinterPublic): PrinterFormValues {
  const settings = printer?.provider_settings as ProviderSettings | undefined
  const ws = settings?.websocket
  return {
    name: printer?.name ?? "",
    model: printer?.model ?? "",
    group: printer?.group ?? "",
    notes: printer?.notes ?? "",
    toolCount: printer?.tool_count ?? 1,
    provider: printer?.provider ?? "moonraker",
    provider_variant: printer ? (printer.provider_variant ?? "") : "default",
    replaceConnection: !printer || !!settings?.url,
    advanced: !!printer && !DRIVER_PROVIDERS.includes(printer.provider),
    parameters: settings ? JSON.stringify(settings, null, 2) : "",
    url: settings?.url ?? "",
    apiKey: "",
    clearApiKey: false,
    wsEnabled: ws?.enabled ?? true,
    wsUrl: ws?.url ?? "",
    captureEvents: ws?.capture_events?.join(", ") ?? DEFAULT_CAPTURE,
    logSend: ws?.logging?.send ?? false,
    logReceive: ws?.logging?.receive ?? false,
    logPayload: ws?.logging?.payload ?? false,
    logEvents: ws?.logging?.events?.join(", ") ?? "*",
    objects: ws?.objects ? JSON.stringify(ws.objects) : "",
  }
}

/** Comma/space separated names, de-duplicated. */
export const eventNames = (value: string) => [
  ...new Set(value.split(/[\s,]+/).filter(Boolean)),
]
const validNames = (names: string[]) =>
  names.length <= 100 &&
  names.every((name) => name === "*" || /^[a-z][a-z0-9_.-]{0,127}$/.test(name))

/** A base URL with one of `protocols`, no credentials, query or fragment. */
const baseUrl = (value: string, protocols: string[]) => {
  try {
    const url = new URL(value)
    return (
      protocols.includes(url.protocol) &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash
    )
  } catch {
    return false
  }
}

const jsonObject = (value: string): Record<string, unknown> | null => {
  try {
    const parsed = parseJson(value)
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? parsed
      : null
  } catch {
    return null
  }
}

const validSubscriptions = (value: Record<string, unknown>) =>
  Object.keys(value).length <= 100 &&
  Object.entries(value).every(
    ([key, fields]) =>
      key.trim() &&
      key.length <= 128 &&
      (fields === null ||
        (Array.isArray(fields) &&
          fields.length <= 100 &&
          fields.every(
            (field) =>
              typeof field === "string" && field.trim() && field.length <= 128,
          ))),
  )

const changesProvider = (values: PrinterFormValues, printer?: PrinterPublic) =>
  !!printer &&
  (values.provider !== printer.provider ||
    (values.provider_variant || null) !== (printer.provider_variant ?? null))

/** Validation; `printer` is the saved version when editing. */
export function printerSchema(printer?: PrinterPublic) {
  return z
    .object({
      name: z.string().trim().min(1, "Enter a name.").max(128),
      model: z.string().max(256),
      group: z.string().max(128),
      notes: z.string().max(10000),
      // TextField type="number" registers with valueAsNumber (NaN when empty).
      toolCount: z
        .number({ error: "Enter the number of tools." })
        .int("Enter a whole number.")
        .min(1, "Use 1 to 16 tools.")
        .max(16, "Use 1 to 16 tools."),
      provider: z.string().min(1),
      provider_variant: z.string().max(128),
      replaceConnection: z.boolean(),
      advanced: z.boolean(),
      parameters: z.string(),
      url: z.string(),
      apiKey: z.string(),
      clearApiKey: z.boolean(),
      wsEnabled: z.boolean(),
      wsUrl: z.string(),
      captureEvents: z.string(),
      logSend: z.boolean(),
      logReceive: z.boolean(),
      logPayload: z.boolean(),
      logEvents: z.string(),
      objects: z.string(),
    })
    .superRefine((values, context) => {
      const issue = (path: keyof PrinterFormValues, message: string) =>
        context.addIssue({ code: "custom", path: [path], message })
      if (!values.replaceConnection) {
        if (changesProvider(values, printer))
          issue(
            "replaceConnection",
            "Provide new connection parameters when changing the provider or variant.",
          )
        return
      }
      if (values.advanced) {
        if (!values.parameters.trim())
          issue("parameters", "Enter a complete connection parameters object.")
        else if (!jsonObject(values.parameters))
          issue("parameters", "Connection parameters must be a JSON object.")
        return
      }
      if (!baseUrl(values.url.trim(), ["http:", "https:"]))
        issue(
          "url",
          "Enter an HTTP or HTTPS base URL without credentials, query or fragment.",
        )
      if (values.provider !== "moonraker") return
      if (values.wsUrl.trim() && !baseUrl(values.wsUrl.trim(), ["ws:", "wss:"]))
        issue(
          "wsUrl",
          "Use a ws:// or wss:// URL without credentials, query or fragment.",
        )
      for (const key of ["captureEvents", "logEvents"] as const)
        if (!validNames(eventNames(values[key])))
          issue(
            key,
            "Use exact event or method names, separated by commas, or *.",
          )
      if (values.objects.trim()) {
        const objects = jsonObject(values.objects)
        if (!objects || !validSubscriptions(objects))
          issue(
            "objects",
            "Map object names to null or to lists of field names.",
          )
      }
    })
}

/** The provider_parms to send, or undefined to keep the saved connection. */
export function connectionParameters(
  values: PrinterFormValues,
): Record<string, unknown> | undefined {
  if (!values.replaceConnection) return undefined
  if (values.advanced) return jsonObject(values.parameters) ?? undefined
  const parameters: Record<string, unknown> = {
    url: values.url.trim(),
    ...(values.clearApiKey
      ? { api_key: null }
      : values.apiKey
        ? { api_key: values.apiKey }
        : {}),
  }
  if (values.provider === "moonraker")
    parameters.websocket = {
      enabled: values.wsEnabled,
      url: values.wsUrl.trim() || null,
      capture_events: eventNames(values.captureEvents),
      objects: values.objects.trim() ? jsonObject(values.objects) : null,
      logging: {
        send: values.logSend,
        receive: values.logReceive,
        events: eventNames(values.logEvents),
        payload: values.logPayload,
      },
    }
  return parameters
}

/** Request body for a new printer. */
export function toCreatePayload(values: PrinterFormValues): PrinterCreate {
  const parameters = connectionParameters(values)
  return {
    name: values.name.trim(),
    provider: values.provider,
    provider_variant: values.provider_variant || null,
    model: values.model || null,
    group: values.group || null,
    notes: values.notes,
    tool_count: values.toolCount,
    ...(parameters !== undefined ? { provider_parms: parameters } : {}),
  }
}

/** Versioned update; connection settings are merged into the saved ones. */
export function toUpdatePayload(
  values: PrinterFormValues,
  printer: PrinterPublic,
): PrinterUpdate {
  const body = toCreatePayload(values)
  return {
    ...body,
    version: printer.version,
    ...(body.provider_parms !== undefined
      ? { merge_provider_parms: true }
      : {}),
  }
}
