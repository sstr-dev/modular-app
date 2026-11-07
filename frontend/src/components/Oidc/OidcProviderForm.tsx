import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Save } from "lucide-react"
import { useId, useState } from "react"
import { useForm, useWatch } from "react-hook-form"
import { type OIDCPublic, OidcService } from "@/client"
import {
  oidcListProvidersQueryKey,
  oidcReadPublicInfoQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { ErrorNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { GroupMappings } from "./GroupMappings"
import {
  callbackPreview,
  type OidcFormValues,
  oidcSchema,
  toFormValues,
  toPayload,
} from "./schema"

/**
 * Edit one identity provider (`provider.id` 0 creates a new one). The parent
 * keys this by the saved provider, so a successful save starts a fresh form.
 */
export function OidcProviderForm({
  provider,
  writable,
  onClose,
  onSaved,
}: {
  provider: OIDCPublic
  writable: boolean
  onClose: () => void
  onSaved: (provider: OIDCPublic) => void
}) {
  const callbackId = useId()
  const queryClient = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [error, setError] = useState("")
  const form = useForm<OidcFormValues>({
    resolver: zodResolver(oidcSchema),
    defaultValues: toFormValues(provider),
    mode: "onTouched",
  })
  const [slug, issuer, clearSecret] = useWatch({
    control: form.control,
    name: ["slug", "issuer_url", "clear_client_secret"],
  })
  const save = useMutation({
    mutationFn: async (values: OidcFormValues) => {
      const body = toPayload(values)
      const { data } = provider.id
        ? await OidcService.replaceProvider({
            path: { provider_id: provider.id },
            body,
          })
        : await OidcService.createProvider({ body })
      return data
    },
    onSuccess: (saved) => {
      void invalidate(queryClient, [
        oidcListProvidersQueryKey(),
        allOf(oidcReadPublicInfoQueryKey),
      ])
      showSuccessToast("OIDC settings saved")
      onSaved(saved)
    },
    onError: handleError.bind(setError),
  })
  const { isDirty } = form.formState
  const { confirmDiscard } = useUnsavedChanges(
    isDirty && !save.isSuccess,
    "OIDC settings",
  )
  return (
    <form
      noValidate
      className="max-w-3xl space-y-6"
      onSubmit={form.handleSubmit((values) => {
        setError("")
        save.mutate(values)
      })}
    >
      {!writable && (
        <p className="text-sm text-muted-foreground">
          Read-only access. Editing requires OIDC write permission.
        </p>
      )}
      <Button
        type="button"
        variant="outline"
        disabled={save.isPending}
        onClick={async () => {
          if (await confirmDiscard()) onClose()
        }}
      >
        Back to providers
      </Button>
      <fieldset
        disabled={!writable || save.isPending}
        className="space-y-6 disabled:opacity-70"
      >
        <section className={cardVariants({ className: "space-y-4 p-5" })}>
          <h2 className="font-semibold">
            {provider.id ? "Identity provider" : "New provider"}
          </h2>
          <CheckboxField form={form} name="enabled" label="Enable OIDC" />
          <TextField
            form={form}
            name="slug"
            label="Slug"
            maxLength={100}
            placeholder="authentik"
            description="Unique lowercase letters, numbers and hyphens. Changing the slug changes the callback URL."
          />
          <TextField
            form={form}
            name="icon_url"
            label="Button icon URL (optional)"
            type="url"
            maxLength={500}
          />
          <TextField
            form={form}
            name="issuer_url"
            label="Issuer URL"
            type="url"
            maxLength={500}
            placeholder="https://identity.example.com/realms/company"
          />
          <TextField
            form={form}
            name="discovery_url"
            label="Discovery URL (optional)"
            type="url"
            maxLength={500}
            placeholder={`${issuer.replace(/\/$/, "")}/.well-known/openid-configuration`}
            description="Leave empty to use the issuer's standard discovery URL."
          />
          <Field>
            <FieldLabel htmlFor={callbackId}>Callback URL</FieldLabel>
            <Input
              id={callbackId}
              readOnly
              value={callbackPreview(provider.callback_url, slug.trim())}
              aria-describedby={`${callbackId}-description`}
            />
            <FieldDescription id={`${callbackId}-description`}>
              Register this redirect URI in your identity provider.
            </FieldDescription>
          </Field>
          <TextField
            form={form}
            name="client_id"
            label="Client ID"
            maxLength={255}
          />
          <TextField
            form={form}
            name="client_secret"
            label="Client secret"
            type="password"
            autoComplete="new-password"
            // readOnly, not disabled: disabled inputs submit undefined.
            readOnly={clearSecret}
            description={
              provider.client_secret_set
                ? "A secret is stored. Leave blank to keep it."
                : "No client secret stored."
            }
          />
          {provider.client_secret_set && (
            <CheckboxField
              form={form}
              name="clear_client_secret"
              label="Remove stored client secret"
            />
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              form={form}
              name="scopes"
              label="Scopes"
              maxLength={500}
              description="Space-separated; must include openid."
            />
            <TextField
              form={form}
              name="button_text"
              label="Login button text"
              maxLength={100}
            />
          </div>
        </section>
        <section className={cardVariants({ className: "space-y-4 p-5" })}>
          <h2 className="font-semibold">Users and groups</h2>
          <CheckboxField
            form={form}
            name="auto_create_users"
            label="Automatically create users on first sign-in"
          />
          <TextField
            form={form}
            name="groups_claim"
            label="Groups claim"
            maxLength={255}
            description="Name of the provider claim containing group names."
          />
          <GroupMappings form={form} roles={provider.available_roles} />
        </section>
      </fieldset>
      {error && <ErrorNotice>{error}</ErrorNotice>}
      {writable && (
        <LoadingButton
          type="submit"
          loading={save.isPending}
          disabled={!isDirty}
        >
          {!save.isPending && <Save aria-hidden="true" />}
          Save settings
        </LoadingButton>
      )}
    </form>
  )
}
