import { expect, test } from "bun:test"
import type { OIDCPublic } from "@/client"
import {
  callbackPreview,
  oidcSchema,
  toFormValues,
  toPayload,
} from "@/components/Oidc/schema"

const provider: OIDCPublic = {
  id: 1,
  slug: "authentik",
  callback_url: "http://localhost/api/v1/oidc/authentik/callback",
  discovery_url: null,
  icon_url: null,
  enabled: false,
  issuer_url: "https://identity.example",
  client_id: "app",
  scopes: "openid email profile",
  button_text: "Login with SSO",
  auto_create_users: false,
  groups_claim: "groups",
  group_role_mapping: {},
  client_secret_set: true,
  available_roles: [{ key: "reader", name: "Reader" }],
}
const paths = (values: object) => {
  const result = oidcSchema.safeParse({ ...toFormValues(provider), ...values })
  return result.success
    ? []
    : result.error.issues.map((issue) => issue.path.join("."))
}

test("keeps the stored secret unless replaced or removed", () => {
  const values = {
    ...toFormValues(provider),
    auto_create_users: true,
    groups: [{ group: "team", roles: ["reader"] }],
  }
  const body = toPayload(values)
  expect(body.group_role_mapping).toEqual({ team: ["reader"] })
  expect(body).not.toHaveProperty("client_secret")
  expect(body.clear_client_secret).toBe(false)
  expect(toPayload({ ...values, clear_client_secret: true })).toMatchObject({
    clear_client_secret: true,
  })
  expect(
    toPayload({ ...values, client_secret: "new", clear_client_secret: true }),
  ).not.toHaveProperty("client_secret")
})

test("sends null for empty optional URLs and client ID", () => {
  const body = toPayload({ ...toFormValues(provider), client_id: " " })
  expect(body.client_id).toBeNull()
  expect(body.discovery_url).toBeNull()
})

test("validation mirrors the backend", () => {
  expect(paths({})).toEqual([])
  expect(paths({ slug: "Bad Slug" })).toContain("slug")
  expect(paths({ scopes: "email profile" })).toContain("scopes")
  expect(paths({ enabled: true, client_id: "" })).toContain("client_id")
  expect(paths({ issuer_url: "ftp://x" })).toContain("issuer_url")
  expect(
    paths({
      groups: [
        { group: "team", roles: ["reader"] },
        { group: "team", roles: [] },
      ],
    }),
  ).toEqual(["groups.1.roles", "groups.1.group"])
})

test("previews the callback for a new slug", () => {
  expect(callbackPreview(provider.callback_url, "company-sso")).toBe(
    "http://localhost/api/v1/oidc/company-sso/callback",
  )
  expect(
    callbackPreview(
      "http://localhost/api/v1/oidc/{slug}/callback",
      "company-sso",
    ),
  ).toBe("http://localhost/api/v1/oidc/company-sso/callback")
})
