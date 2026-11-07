import { z } from "zod"
import type { OIDCPublic, OIDCUpdateWritable } from "@/client"

const httpUrl = (value: string) => {
  if (!value) return true
  try {
    return ["http:", "https:"].includes(new URL(value).protocol)
  } catch {
    return false
  }
}
const optionalUrl = z
  .string()
  .trim()
  .max(500)
  .refine(httpUrl, "Enter an http:// or https:// URL.")

/** Mirrors OIDCConfiguration/OIDCUpdate in app/modules/auth/oidc_schemas.py. */
export const oidcSchema = z
  .object({
    enabled: z.boolean(),
    slug: z
      .string()
      .trim()
      .min(1, "Enter a slug.")
      .max(100)
      .regex(
        /^[a-z0-9]+(?:-[a-z0-9]+)*$/,
        "Use lowercase letters, digits and single hyphens.",
      ),
    icon_url: optionalUrl,
    issuer_url: optionalUrl,
    discovery_url: optionalUrl,
    client_id: z.string().trim().max(255),
    client_secret: z.string(),
    clear_client_secret: z.boolean(),
    scopes: z
      .string()
      .trim()
      .min(1, "Enter scopes.")
      .max(500)
      .refine(
        (value) => value.split(/\s+/).includes("openid"),
        "Scopes must include openid.",
      ),
    button_text: z.string().trim().min(1, "Enter the button text.").max(100),
    auto_create_users: z.boolean(),
    groups_claim: z.string().trim().min(1, "Enter the claim name.").max(255),
    groups: z.array(
      z.object({
        group: z.string().trim().min(1, "Enter the group name."),
        roles: z.array(z.string()).min(1, "Select at least one role."),
      }),
    ),
  })
  .superRefine((values, context) => {
    if (values.enabled && !values.issuer_url)
      context.addIssue({
        code: "custom",
        path: ["issuer_url"],
        message: "Enabled OIDC needs an issuer URL.",
      })
    if (values.enabled && !values.client_id)
      context.addIssue({
        code: "custom",
        path: ["client_id"],
        message: "Enabled OIDC needs a client ID.",
      })
    const seen = new Set<string>()
    values.groups.forEach((row, index) => {
      const name = row.group.trim()
      if (name && seen.has(name))
        context.addIssue({
          code: "custom",
          path: ["groups", index, "group"],
          message: "Each external group can only appear once.",
        })
      seen.add(name)
    })
  })

export type OidcFormValues = z.input<typeof oidcSchema>

export function toFormValues(provider: OIDCPublic): OidcFormValues {
  return {
    enabled: provider.enabled,
    slug: provider.slug,
    icon_url: provider.icon_url ?? "",
    issuer_url: provider.issuer_url ?? "",
    discovery_url: provider.discovery_url ?? "",
    client_id: provider.client_id ?? "",
    client_secret: "",
    clear_client_secret: false,
    scopes: provider.scopes,
    button_text: provider.button_text,
    auto_create_users: provider.auto_create_users,
    groups_claim: provider.groups_claim,
    groups: Object.entries(provider.group_role_mapping).map(
      ([group, roles]) => ({ group, roles }),
    ),
  }
}

/** Settings for a provider that does not exist yet. */
export const newProvider = (
  base: Pick<OIDCPublic, "callback_url" | "available_roles">,
): OIDCPublic => ({
  id: 0,
  slug: "",
  enabled: false,
  issuer_url: null,
  discovery_url: null,
  client_id: null,
  scopes: "openid email profile",
  icon_url: null,
  button_text: "Login with SSO",
  auto_create_users: false,
  groups_claim: "groups",
  group_role_mapping: {},
  client_secret_set: false,
  ...base,
})

/** Request body; the stored secret is only sent when replaced or removed. */
export function toPayload(values: OidcFormValues): OIDCUpdateWritable {
  const nullable = (value: string) => value.trim() || null
  const mapping: Record<string, string[]> = Object.create(null)
  for (const row of values.groups) mapping[row.group.trim()] = row.roles
  return {
    enabled: values.enabled,
    slug: values.slug.trim(),
    icon_url: nullable(values.icon_url),
    issuer_url: nullable(values.issuer_url),
    discovery_url: nullable(values.discovery_url),
    client_id: nullable(values.client_id),
    scopes: values.scopes.trim(),
    button_text: values.button_text.trim(),
    auto_create_users: values.auto_create_users,
    groups_claim: values.groups_claim.trim(),
    group_role_mapping: mapping,
    ...(values.client_secret && !values.clear_client_secret
      ? { client_secret: values.client_secret }
      : {}),
    clear_client_secret: values.clear_client_secret,
  }
}

/** Callback URL for `slug`, derived from the provider's current callback. */
export const callbackPreview = (callbackUrl: string, slug: string) =>
  slug
    ? callbackUrl.replace(/\/[^/]+\/callback$/, `/${slug}/callback`)
    : "Enter a slug to preview the callback URL"
