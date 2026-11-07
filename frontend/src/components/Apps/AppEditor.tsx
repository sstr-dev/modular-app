import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useId } from "react"
import { useForm, useWatch } from "react-hook-form"
import { type ApplicationPublic, AppsService } from "@/client"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useCustomToast from "@/hooks/useCustomToast"
import { rbacKeys } from "@/hooks/useRbacCatalog"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { invalidate } from "@/lib/queryKeys"
import { cn } from "@/lib/utils"
import { handleError } from "@/utils"
import { appKeys } from "./queryKeys"
import {
  type AppFormValues,
  appDefaults,
  appSchema,
  asCreate,
  installMethods,
  isGitHub,
  toFormValues,
} from "./schema"

/**
 * Create or edit an application. `app` undefined means "new application".
 * Keyed by the caller per app, so the form starts fresh each time.
 */
export function AppEditor({
  app,
  onClose,
}: {
  app?: ApplicationPublic
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const methodId = useId()
  const form = useForm<AppFormValues>({
    resolver: zodResolver(appSchema),
    defaultValues: app ? toFormValues(app) : appDefaults,
    mode: "onTouched",
  })
  const method = useWatch({ control: form.control, name: "install_method" })
  const save = useMutation({
    mutationFn: async (values: AppFormValues) => {
      if (app) {
        const { id, ...body } = values
        return (
          await AppsService.updateApplication({ path: { app_id: id }, body })
        ).data
      }
      return (await AppsService.createApplication({ body: asCreate(values) }))
        .data
    },
    onSuccess: async () => {
      showSuccessToast("Application saved")
      onClose()
      await Promise.all([
        invalidate(queryClient, appKeys),
        invalidate(queryClient, rbacKeys.permissions),
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  // Read during render: react-hook-form only tracks subscribed formState.
  const { isDirty } = form.formState
  const { confirmDiscard } = useUnsavedChanges(
    isDirty && !save.isSuccess,
    "application changes",
  )
  const close = async () => {
    if (!save.isPending && (await confirmDiscard())) onClose()
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) void close()
      }}
    >
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {app ? "Edit application" : "New application"}
          </DialogTitle>
          <DialogDescription>
            Configure catalog information and the installation source.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-6"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <fieldset disabled={save.isPending}>
            <FieldGroup className="grid gap-4 sm:grid-cols-2">
              <TextField
                form={form}
                name="id"
                label="Slug"
                placeholder="e.g. markdown-editor"
                readOnly={!!app}
                description={
                  app ? "The slug cannot be changed after creation." : undefined
                }
                className="sm:col-span-2"
              />
              <TextField
                form={form}
                name="name"
                label="Name"
                placeholder="e.g. Markdown Editor"
              />
              <TextField
                form={form}
                name="description"
                label="Description"
                placeholder="e.g. Write and preview Markdown in your browser"
              />
              <TextField
                form={form}
                name="category"
                label="Category"
                placeholder="e.g. Productivity"
              />
              <TextField
                form={form}
                name="icon"
                label="Icon identifier"
                placeholder="e.g. file-text"
              />
              <TextField
                form={form}
                name="homepage"
                label="Project homepage"
                type="url"
                placeholder="https://example.com"
              />
              <Field>
                <FieldLabel htmlFor={methodId}>Installation source</FieldLabel>
                <NativeSelect
                  id={methodId}
                  {...form.register("install_method")}
                >
                  {Object.entries(installMethods).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <TextField
                form={form}
                name="sort_order"
                label="Menu order"
                type="number"
                step={1}
                placeholder="e.g. 10"
              />
              {method === "external" ? (
                <TextField
                  form={form}
                  name="url"
                  label="Launch URL"
                  type="url"
                  placeholder="https://app.example.com"
                  className="sm:col-span-2"
                />
              ) : (
                <>
                  <TextField
                    form={form}
                    name="entrypoint"
                    label="Entrypoint"
                    placeholder="index.html"
                  />
                  <TextField
                    form={form}
                    name="strip_directory"
                    label="Archive directory to strip"
                    placeholder="e.g. dist (leave empty to keep the archive structure)"
                  />
                  <TextField
                    form={form}
                    name="entry_pattern"
                    label="Entrypoint pattern (optional)"
                    placeholder="e.g. */index.html (optional)"
                  />
                  {isGitHub(method) && (
                    <>
                      <TextField
                        form={form}
                        name="repository"
                        label="GitHub owner/repository"
                        placeholder="e.g. owner/browser-app"
                      />
                      <TextField
                        form={form}
                        name="asset_pattern"
                        multiline={method === "github_repo_files"}
                        label={
                          method === "github_repo_files"
                            ? "Repository files (one path per line)"
                            : "ZIP asset pattern"
                        }
                        placeholder={
                          method === "github_repo_files"
                            ? "index.html"
                            : "e.g. browser-app-*.zip"
                        }
                        className={cn(
                          method === "github_repo_files" && "sm:col-span-2",
                        )}
                      />
                      <TextField
                        form={form}
                        name="check_interval"
                        label="Check interval (seconds)"
                        type="number"
                        min={1}
                        placeholder="86400 (24 hours)"
                      />
                    </>
                  )}
                </>
              )}
              <CheckboxField form={form} name="is_enabled" label="Enabled" />
              <CheckboxField
                form={form}
                name="embedded"
                label="Open embedded"
              />
              <CheckboxField
                form={form}
                name="public_access"
                label="Public access"
                description="Anyone with the direct link can open installed app files without signing in or launch permissions. No session or automatic renewal is used. External sites keep their own authentication."
              />
              <CheckboxField
                form={form}
                name="frame_maximized"
                label="Fill available frame space"
              />
              <CheckboxField
                form={form}
                name="trusted_content"
                label="Trusted app content"
                description="Allows browser storage and Serial/USB access. Only enable for apps you trust: apps sharing the main frontend's origin can access its storage, including login tokens."
              />
            </FieldGroup>
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={() => void close()}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              Save application
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
