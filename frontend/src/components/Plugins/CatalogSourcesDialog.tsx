import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import { type PluginCatalogSourcePublic, PluginsService } from "@/client"
import {
  pluginsListCatalogSourcesOptions,
  pluginsListCatalogSourcesQueryKey,
  pluginsReadPluginCatalogQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { IconButton } from "@/components/Common/IconButton"
import { ErrorNotice } from "@/components/Common/Notice"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { getErrorMessage, handleError } from "@/utils"

const sourceKeys = [
  pluginsListCatalogSourcesQueryKey(),
  pluginsReadPluginCatalogQueryKey(),
]

/** Mirrors PluginCatalogSourceFields in app/modules/plugins/schemas.py. */
const sourceSchema = z
  .object({
    name: z.string().trim().min(1, "Enter a name.").max(100),
    kind: z.enum(["forgejo", "github", "url"]),
    enabled: z.boolean(),
    url: z.string().trim().max(500),
    owner: z.string().trim().max(100),
    repository: z.string().trim().max(100),
    ref: z.string().trim().max(200),
    file_url: z.string().trim().max(500),
    token: z.string().max(500),
    remove_token: z.boolean(),
  })
  .superRefine((source, context) => {
    const missing = (path: string, message: string) =>
      context.addIssue({ code: "custom", path: [path], message })
    if (source.kind !== "github" && !/^https?:\/\/\S+$/.test(source.url))
      missing("url", "Enter an HTTP(S) URL.")
    if (source.kind === "url") {
      if (!source.file_url.includes("{file}"))
        missing("file_url", "The pattern must contain {file}.")
    } else {
      if (!source.owner) missing("owner", "Enter the owner.")
      if (!source.repository) missing("repository", "Enter the repository.")
    }
  })
type SourceForm = z.infer<typeof sourceSchema>

const KIND_LABELS = {
  forgejo: "Forgejo",
  github: "GitHub",
  url: "URL",
} as const

function formValues(source?: PluginCatalogSourcePublic): SourceForm {
  return {
    name: source?.name ?? "",
    kind: source?.kind ?? "forgejo",
    enabled: source?.enabled ?? true,
    url: source?.url ?? "",
    owner: source?.owner ?? "",
    repository: source?.repository ?? "",
    ref: source?.ref ?? "main",
    file_url: source?.file_url ?? "",
    token: "",
    remove_token: false,
  }
}

function body(values: SourceForm) {
  const repository = values.kind !== "url"
  return {
    name: values.name,
    kind: values.kind,
    enabled: values.enabled,
    // GitHub: the server sets the repository page.
    url: values.kind === "github" ? null : values.url,
    owner: repository ? values.owner : null,
    repository: repository ? values.repository : null,
    ref: repository ? values.ref || "main" : null,
    file_url: repository ? null : values.file_url,
    token: values.token || null,
  }
}

/** Added plugin catalogs: list, add, change and remove. */
export function CatalogSourcesDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const { showErrorToast } = useCustomToast()
  const [editing, setEditing] = useState<
    PluginCatalogSourcePublic | "new" | null
  >(null)
  const sources = useQuery(pluginsListCatalogSourcesOptions())
  const remove = useMutation({
    mutationFn: (source: PluginCatalogSourcePublic) =>
      PluginsService.deleteCatalogSource({ path: { source_id: source.id } }),
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, sourceKeys),
  })
  async function onRemove(source: PluginCatalogSourcePublic) {
    const confirmed = await confirm({
      title: `Remove catalog ${source.name}?`,
      description: "Plugins installed from it stay installed.",
      confirmLabel: "Remove",
      destructive: true,
    })
    if (confirmed) remove.mutate(source)
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Plugin catalogs</DialogTitle>
          <DialogDescription>
            The default catalog comes from Settings → Forgejo packages. Add
            other Forgejo repositories or catalogs on any web server.
          </DialogDescription>
        </DialogHeader>
        {editing ? (
          <SourceEditor
            source={editing === "new" ? undefined : editing}
            onDone={() => setEditing(null)}
          />
        ) : (
          <div className="space-y-3">
            {sources.isError && (
              <ErrorNotice>{getErrorMessage(sources.error)}</ErrorNotice>
            )}
            {sources.data?.data.length === 0 && (
              <p className="text-sm text-muted-foreground">
                No catalogs added.
              </p>
            )}
            <ul className="divide-y">
              {sources.data?.data.map((source) => (
                <li
                  key={source.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{source.name}</span>
                      <Badge variant="outline">
                        {KIND_LABELS[source.kind]}
                      </Badge>
                      {!source.enabled && (
                        <Badge variant="secondary">Disabled</Badge>
                      )}
                    </div>
                    <p className="break-all text-xs text-muted-foreground">
                      {source.kind === "url"
                        ? source.url
                        : `${source.url} · ${source.owner}/${source.repository}@${source.ref}`}
                    </p>
                  </div>
                  <div className="flex gap-1">
                    <IconButton
                      label={`Edit ${source.name}`}
                      variant="ghost"
                      onClick={() => setEditing(source)}
                    >
                      <Pencil />
                    </IconButton>
                    <IconButton
                      label={`Remove ${source.name}`}
                      variant="ghost"
                      disabled={remove.isPending}
                      onClick={() => void onRemove(source)}
                    >
                      <Trash2 />
                    </IconButton>
                  </div>
                </li>
              ))}
            </ul>
            <DialogFooter>
              <Button variant="outline" onClick={onClose}>
                Close
              </Button>
              <Button onClick={() => setEditing("new")}>
                <Plus />
                Add catalog
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

function SourceEditor({
  source,
  onDone,
}: {
  source?: PluginCatalogSourcePublic
  onDone: () => void
}) {
  const queryClient = useQueryClient()
  const form = useForm<SourceForm>({
    resolver: zodResolver(sourceSchema),
    defaultValues: formValues(source),
    mode: "onTouched",
  })
  const kind = form.watch("kind")
  const save = useMutation({
    mutationFn: (values: SourceForm) =>
      source
        ? PluginsService.updateCatalogSource({
            path: { source_id: source.id },
            body: { ...body(values), remove_token: values.remove_token },
          })
        : PluginsService.createCatalogSource({ body: body(values) }),
    onSuccess: onDone,
    onSettled: () => invalidate(queryClient, sourceKeys),
  })
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
    >
      <fieldset disabled={save.isPending} className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={100} />
        <div className="space-y-2">
          <Label htmlFor="catalog-kind">Type</Label>
          <NativeSelect id="catalog-kind" {...form.register("kind")}>
            <option value="forgejo">Forgejo repository</option>
            <option value="github">GitHub repository</option>
            <option value="url">Web server (URL)</option>
          </NativeSelect>
        </div>
        {kind !== "url" ? (
          <>
            {kind === "forgejo" && (
              <TextField
                form={form}
                name="url"
                label="Forgejo URL"
                placeholder="https://git.example.com"
                className="sm:col-span-2"
              />
            )}
            <TextField form={form} name="owner" label="Owner" />
            <TextField form={form} name="repository" label="Repository" />
            <TextField
              form={form}
              name="ref"
              label="Branch or tag"
              description={
                kind === "github"
                  ? "Where index-v1.json is read from. Release files are assets of releases tagged <id>-v<version>."
                  : "Where index-v1.json is read from."
              }
            />
          </>
        ) : (
          <>
            <TextField
              form={form}
              name="url"
              label="Index URL"
              placeholder="https://plugins.example.com/index-v1.json"
              className="sm:col-span-2"
            />
            <TextField
              form={form}
              name="file_url"
              label="File URL pattern"
              placeholder="https://plugins.example.com/{package}/{version}/{file}"
              description="Placeholders: {file} (required), {id}, {package}, {version}. Redirects are not followed."
              className="sm:col-span-2"
            />
          </>
        )}
        <TextField
          form={form}
          name="token"
          label="Access token"
          type="password"
          autoComplete="new-password"
          placeholder={source?.has_token ? "Unchanged" : "Optional"}
          description={
            kind === "forgejo"
              ? "Read access to the repository and packages, only if private."
              : kind === "github"
                ? "Read access (Contents), only if private. Without one, the token from Settings → GitHub is used, if set."
                : "Sent as a Bearer token, only if the server requires one."
          }
          className="sm:col-span-2"
        />
        {source?.has_token && (
          <CheckboxField form={form} name="remove_token" label="Remove token" />
        )}
        <CheckboxField form={form} name="enabled" label="Enabled" />
      </fieldset>
      {save.isError && <ErrorNotice>{getErrorMessage(save.error)}</ErrorNotice>}
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          disabled={save.isPending}
          onClick={onDone}
        >
          Back
        </Button>
        <LoadingButton type="submit" loading={save.isPending}>
          {source ? "Save" : "Add catalog"}
        </LoadingButton>
      </DialogFooter>
    </form>
  )
}
