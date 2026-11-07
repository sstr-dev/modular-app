import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Database, Plus, RefreshCw, Trash2 } from "lucide-react"
import { useRef, useState } from "react"

import { DatastoreService, UsersService } from "@/client"
import {
  datastoreGetItemOptions,
  datastoreGetItemQueryKey,
  datastoreListNamespacesOptions,
  datastoreListNamespacesQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { JsonEditor, parseJson } from "@/components/Common/JsonEditor"
import { AccessNotice, ErrorNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { allOf, invalidate } from "@/lib/queryKeys"

export const Route = createFileRoute("/_layout/datastore")({
  staticData: { breadcrumb: "Datastore" },
  component: Datastore,
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Datastore" }],
  }),
})

function validName(value: string) {
  return value.trim().length > 0 && value.length <= 255 && !value.includes("\0")
}

function errorMessage(error: unknown) {
  if (error instanceof Error) return error.message
  if (
    error &&
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string"
  )
    return error.detail
  return "Unable to complete the request. Check your connection and permissions."
}

function Datastore() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [namespace, setNamespace] = useState<string | null>(null)
  const [newNamespace, setNewNamespace] = useState("")
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const [keyName, setKeyName] = useState("")
  const [value, setValue] = useState("null")
  const [filter, setFilter] = useState("")
  const [validation, setValidation] = useState("")
  const dirty = useRef(false)
  const allowed = !!user?.is_superuser
  const confirm = useConfirm()
  const { confirmDiscard: discard } = useUnsavedChanges(
    () => dirty.current,
    "datastore changes",
  )
  const namespaces = useQuery({
    ...datastoreListNamespacesOptions(),
    select: (data) => data.namespaces,
    enabled: allowed,
  })
  const entries = useQuery({
    ...datastoreGetItemOptions({ query: { namespace: namespace ?? "" } }),
    select: (data) => data.value as Record<string, unknown>,
    enabled: allowed && namespace !== null,
  })
  const resetEditor = () => {
    dirty.current = false
    setSelectedKey(null)
    setKeyName("")
    setValue("null")
    setValidation("")
  }
  const refresh = () =>
    invalidate(cache, [
      allOf(datastoreListNamespacesQueryKey),
      allOf(datastoreGetItemQueryKey),
    ])
  const save = useMutation({
    mutationFn: async (body: {
      namespace: string
      key: string
      value: unknown
    }) => DatastoreService.setItem({ body }),
    onSuccess: async (_, body) => {
      dirty.current = false
      setSelectedKey(body.key)
      showSuccessToast("Value saved")
      await refresh()
    },
  })
  const manage = useMutation({
    mutationFn: async ({
      action,
      name,
      key,
    }: {
      action: "create" | "clear" | "remove" | "delete"
      name: string
      key?: string
    }) => {
      if (action === "create")
        return DatastoreService.registerNamespace({
          query: { namespace: name },
        })
      if (action === "remove")
        return DatastoreService.deleteNamespace({ query: { namespace: name } })
      return DatastoreService.deleteItem({
        query: { namespace: name, ...(key === undefined ? {} : { key }) },
      })
    },
    onSuccess: async (_, { action, name }) => {
      resetEditor()
      if (action === "create") {
        setNamespace(name)
        setNewNamespace("")
        setFilter("")
      }
      if (action === "remove") setNamespace(null)
      showSuccessToast(
        action === "create" ? "Namespace ready" : "Deleted successfully",
      )
      await refresh()
    },
  })
  const busy = save.isPending || manage.isPending
  const selectNamespace = async (name: string) => {
    if (!(await discard())) return
    resetEditor()
    save.reset()
    manage.reset()
    setFilter("")
    setNamespace(name)
  }
  if (!allowed)
    return (
      <AccessNotice>Only superusers can manage the datastore.</AccessNotice>
    )
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={
          <>
            <Database className="size-6" />
            Datastore
          </>
        }
        description="Manage shared data for modules and plugins."
        actions={
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => void refresh()}
          >
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        }
      />
      {manage.isError && (
        <ErrorNotice>{errorMessage(manage.error)}</ErrorNotice>
      )}
      <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <aside className={cardVariants({ className: "space-y-4 p-4" })}>
          <h2 className="font-semibold">Namespaces</h2>
          <form
            className="space-y-2"
            onSubmit={async (event) => {
              event.preventDefault()
              if (validName(newNamespace) && (await discard()))
                manage.mutate({ action: "create", name: newNamespace })
            }}
          >
            <Label htmlFor="new-namespace">New namespace</Label>
            <Input
              id="new-namespace"
              maxLength={255}
              value={newNamespace}
              disabled={busy}
              onChange={(event) => setNewNamespace(event.target.value)}
              placeholder="plugin.settings"
            />
            <Button
              type="submit"
              variant="outline"
              className="w-full"
              disabled={busy || !validName(newNamespace)}
            >
              <Plus className="size-4" />
              Create namespace
            </Button>
          </form>
          <QueryState
            pending={namespaces.isPending}
            error={namespaces.isError}
            loadingMessage="Loading namespaces…"
            errorMessage="Unable to load namespaces."
            onRetry={() => void namespaces.refetch()}
          />
          {namespaces.data?.length === 0 && (
            <EmptyState
              compact
              title="No namespaces yet"
              description="Create one to get started."
            />
          )}
          <nav
            aria-label="Namespaces"
            className="flex max-h-96 flex-col gap-1 overflow-auto"
          >
            {namespaces.data?.map((name) => (
              <Button
                key={name}
                variant={namespace === name ? "secondary" : "ghost"}
                className="justify-start"
                disabled={busy}
                aria-pressed={namespace === name}
                onClick={() => selectNamespace(name)}
              >
                <span className="truncate" title={name}>
                  {name}
                </span>
              </Button>
            ))}
          </nav>
        </aside>
        {namespace === null ? (
          <EmptyState
            className="min-h-64"
            icon={Database}
            title="Select or create a namespace."
            description="Its keys and JSON values appear here."
          />
        ) : (
          <section
            className={cardVariants({ className: "min-w-0 space-y-4 p-4" })}
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="break-all font-semibold">{namespace}</h2>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="outline"
                  disabled={
                    busy ||
                    !entries.data ||
                    Object.keys(entries.data).length === 0
                  }
                  onClick={async () => {
                    if (
                      await confirm({
                        title: `Delete all values in “${namespace}”?`,
                        description:
                          "The namespace will remain. Unsaved edits will be discarded.",
                        confirmLabel: "Delete values",
                        destructive: true,
                      })
                    )
                      manage.mutate({ action: "clear", name: namespace })
                  }}
                >
                  Clear values
                </Button>
                <Button
                  variant="destructive"
                  disabled={busy}
                  onClick={async () => {
                    if (
                      await confirm({
                        title: `Delete namespace “${namespace}”?`,
                        description:
                          "All its values will be deleted. Unsaved edits will be discarded.",
                        confirmLabel: "Delete namespace",
                        destructive: true,
                      })
                    )
                      manage.mutate({ action: "remove", name: namespace })
                  }}
                >
                  <Trash2 className="size-4" />
                  Delete namespace
                </Button>
              </div>
            </div>
            <QueryState
              pending={entries.isPending}
              error={entries.isError}
              loadingMessage="Loading values…"
              errorMessage="Unable to load values."
              onRetry={() => void entries.refetch()}
            />
            {entries.isSuccess && (
              <div className="grid gap-6 xl:grid-cols-[220px_minmax(0,1fr)]">
                <div className="space-y-3">
                  <Button
                    variant="outline"
                    className="w-full"
                    disabled={busy}
                    onClick={async () => {
                      if (await discard()) {
                        resetEditor()
                        save.reset()
                      }
                    }}
                  >
                    <Plus className="size-4" />
                    New value
                  </Button>
                  <Input
                    aria-label="Filter keys"
                    placeholder="Filter keys…"
                    value={filter}
                    onChange={(event) => setFilter(event.target.value)}
                  />
                  <fieldset
                    className="flex max-h-96 flex-col gap-1 overflow-auto"
                    aria-label="Keys"
                  >
                    {Object.keys(entries.data)
                      .filter((key) =>
                        key.toLowerCase().includes(filter.toLowerCase()),
                      )
                      .sort()
                      .map((key) => (
                        <Button
                          key={key}
                          variant={selectedKey === key ? "secondary" : "ghost"}
                          className="justify-start"
                          disabled={busy}
                          aria-pressed={selectedKey === key}
                          onClick={async () => {
                            if (!(await discard())) return
                            dirty.current = false
                            setSelectedKey(key)
                            setKeyName(key)
                            setValue(JSON.stringify(entries.data[key], null, 2))
                            setValidation("")
                            save.reset()
                          }}
                        >
                          <span className="truncate" title={key}>
                            {key}
                          </span>
                        </Button>
                      ))}
                  </fieldset>
                  {Object.keys(entries.data).length === 0 && (
                    <EmptyState
                      compact
                      title="This namespace is empty."
                      description="Add a key and value with the form."
                    />
                  )}
                </div>
                <form
                  className="min-w-0 space-y-4"
                  onSubmit={async (event) => {
                    event.preventDefault()
                    setValidation("")
                    if (!validName(keyName)) {
                      setValidation(
                        "Enter a nonblank key of up to 255 characters without NUL characters.",
                      )
                      return
                    }
                    let parsed: unknown
                    try {
                      parsed = parseJson(value)
                    } catch {
                      setValidation(
                        "Enter valid JSON, for example an object, string, number, boolean or null.",
                      )
                      return
                    }
                    if (
                      selectedKey === null &&
                      Object.keys(entries.data).includes(keyName) &&
                      !(await confirm({
                        title: `Replace the existing value for “${keyName}”?`,
                        confirmLabel: "Replace",
                      }))
                    )
                      return
                    save.mutate({ namespace, key: keyName, value: parsed })
                  }}
                >
                  <div className="space-y-2">
                    <Label htmlFor="datastore-key">Key</Label>
                    <Input
                      id="datastore-key"
                      value={keyName}
                      disabled={busy || selectedKey !== null}
                      maxLength={255}
                      onChange={(event) => {
                        dirty.current = true
                        setKeyName(event.target.value)
                      }}
                      placeholder="settings"
                    />
                  </div>
                  <JsonEditor
                    id="datastore-value"
                    label="Value (JSON)"
                    value={value}
                    disabled={busy}
                    className="min-h-72"
                    onChange={(event) => {
                      dirty.current = true
                      setValue(event.target.value)
                      setValidation("")
                    }}
                    help="Objects, arrays, strings, numbers, booleans and null are supported."
                  />
                  {(validation || save.isError) && (
                    <ErrorNotice>
                      {validation || errorMessage(save.error)}
                    </ErrorNotice>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <LoadingButton
                      type="submit"
                      loading={save.isPending}
                      disabled={busy || !validName(keyName)}
                    >
                      Save value
                    </LoadingButton>
                    {selectedKey !== null && (
                      <Button
                        type="button"
                        variant="destructive"
                        disabled={busy}
                        onClick={async () => {
                          if (
                            await confirm({
                              title: `Delete “${selectedKey}” from “${namespace}”?`,
                              description: "Unsaved edits will be discarded.",
                              confirmLabel: "Delete value",
                              destructive: true,
                            })
                          )
                            manage.mutate({
                              action: "delete",
                              name: namespace,
                              key: selectedKey,
                            })
                        }}
                      >
                        Delete value
                      </Button>
                    )}
                  </div>
                </form>
              </div>
            )}
          </section>
        )}
      </div>
    </div>
  )
}
