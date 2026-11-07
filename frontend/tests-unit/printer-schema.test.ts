import { describe, expect, test } from "bun:test"
import type { PrinterPublic } from "@/client"
import {
  type PrinterFormValues,
  printerSchema,
  toCreatePayload,
  toFormValues,
  toUpdatePayload,
} from "@/components/Printers/schema"

const saved: PrinterPublic = {
  id: "p1",
  version: 1,
  name: "Workshop",
  provider: "moonraker",
  provider_variant: "default",
  model: null,
  group: "Lab",
  notes: "",
  provider_settings: {
    url: "http://existing:7125",
    websocket: {
      enabled: true,
      logging: { receive: true, events: ["notify_klippy_ready"] },
    },
  },
  detected_model: null,
  detected_name: null,
  detected_version: "v1.0",
  detected_at: null,
  created_at: "2026-01-01T00:00:00",
  updated_at: "2026-01-01T00:00:00",
}
const fresh = (values: Partial<PrinterFormValues> = {}) => ({
  ...toFormValues(),
  name: "New machine",
  url: "http://printer:7125",
  ...values,
})
const issues = (values: PrinterFormValues, printer?: PrinterPublic) => {
  const result = printerSchema(printer).safeParse(values)
  return result.success
    ? {}
    : Object.fromEntries(
        result.error.issues.map((issue) => [
          issue.path.join("."),
          issue.message,
        ]),
      )
}

describe("printer form", () => {
  test("new Moonraker printer sends URL, key and WebSocket settings", () => {
    const values = fresh({ apiKey: "secret-key", provider_variant: "creality" })
    expect(issues(values)).toEqual({})
    expect(toCreatePayload(values)).toMatchObject({
      name: "New machine",
      provider_variant: "creality",
      provider_parms: {
        url: "http://printer:7125",
        api_key: "secret-key",
        websocket: { enabled: true, url: null, objects: null },
      },
    })
  })

  test("advanced JSON must be an object", () => {
    const values = fresh({ advanced: true, parameters: "[]" })
    expect(issues(values).parameters).toContain("JSON object")
    const ok = { ...values, parameters: '{"api_key":"secret"}' }
    expect(issues(ok)).toEqual({})
    expect(toCreatePayload(ok).provider_parms).toEqual({ api_key: "secret" })
  })

  test("rejects URLs with credentials, queries or the wrong scheme", () => {
    expect(issues(fresh({ url: "http://user:pw@printer" }))).toHaveProperty(
      "url",
    )
    expect(issues(fresh({ url: "http://printer/?x=1" }))).toHaveProperty("url")
    expect(issues(fresh({ wsUrl: "http://printer" }))).toHaveProperty("wsUrl")
    expect(issues(fresh({ wsUrl: "wss://printer/websocket" }))).toEqual({})
  })

  test("checks event names and object subscriptions", () => {
    expect(issues(fresh({ captureEvents: "Bad Name" }))).toHaveProperty(
      "captureEvents",
    )
    expect(issues(fresh({ logEvents: "*" }))).toEqual({})
    expect(
      issues(fresh({ objects: '{"extruder":["temperature"],"box":null}' })),
    ).toEqual({})
    expect(issues(fresh({ objects: '{"extruder":"all"}' }))).toHaveProperty(
      "objects",
    )
  })

  test("editing without connection changes sends no provider_parms", () => {
    const values = {
      ...toFormValues({ ...saved, provider_settings: {} }),
      name: "Renamed",
    }
    expect(values.replaceConnection).toBe(false)
    const body = toUpdatePayload(values, saved)
    expect(body).toMatchObject({ version: 1, name: "Renamed" })
    expect(body).not.toHaveProperty("provider_parms")
    expect(body).not.toHaveProperty("detected_version")
  })

  test("prefilled connection merges and keeps the saved key", () => {
    const values = { ...toFormValues(saved), logReceive: false }
    expect(values.url).toBe("http://existing:7125")
    expect(values.apiKey).toBe("")
    expect(issues(values, saved)).toEqual({})
    const body = toUpdatePayload(values, saved)
    expect(body.merge_provider_parms).toBe(true)
    expect(body.provider_parms).not.toHaveProperty("api_key")
  })

  test("Remove API key sends null", () => {
    const values = { ...toFormValues(saved), clearApiKey: true, apiKey: "x" }
    expect(toUpdatePayload(values, saved).provider_parms).toMatchObject({
      api_key: null,
    })
  })

  test("changing the provider requires new connection settings", () => {
    const values = {
      ...toFormValues({ ...saved, provider_settings: {} }),
      provider_variant: "creality",
    }
    expect(issues(values, saved)).toHaveProperty("replaceConnection")
  })
})
