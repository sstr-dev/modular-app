import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useRef, useState } from "react"
import { DatastoreService } from "@/client"
import {
  datastoreGetItemOptions,
  datastoreGetItemQueryKey,
  datastoreListNamespacesOptions,
  datastoreListNamespacesQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { parseJson } from "@/components/Common/JsonEditor"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { allOf, invalidate } from "@/lib/queryKeys"

/** Backend rule for namespace and key names. */
export const validName = (value: string) =>
  value.trim().length > 0 && value.length <= 255 && !value.includes("\0")

type Manage = {
  action: "create" | "clear" | "remove" | "delete"
  name: string
  key?: string
}

/**
 * State and actions of the datastore page. Every action that would replace the
 * draft value first asks to discard unsaved edits.
 */
export function useDatastore(enabled: boolean) {
  const queryClient = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const confirm = useConfirm()
  const [namespace, setNamespace] = useState<string | null>(null)
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const [keyName, setKeyName] = useState("")
  const [value, setValue] = useState("null")
  const [validation, setValidation] = useState("")
  const dirty = useRef(false)
  const { confirmDiscard } = useUnsavedChanges(
    () => dirty.current,
    "datastore changes",
  )
  const namespaces = useQuery({
    ...datastoreListNamespacesOptions(),
    select: (data) => data.namespaces,
    enabled,
  })
  const entries = useQuery({
    ...datastoreGetItemOptions({ query: { namespace: namespace ?? "" } }),
    select: (data) => data.value as Record<string, unknown>,
    enabled: enabled && namespace !== null,
  })
  const refresh = () =>
    invalidate(queryClient, [
      allOf(datastoreListNamespacesQueryKey),
      allOf(datastoreGetItemQueryKey),
    ])
  const resetEditor = () => {
    dirty.current = false
    setSelectedKey(null)
    setKeyName("")
    setValue("null")
    setValidation("")
  }
  const save = useMutation({
    mutationFn: (body: { namespace: string; key: string; value: unknown }) =>
      DatastoreService.setItem({ body }),
    onSuccess: async (_, body) => {
      dirty.current = false
      setSelectedKey(body.key)
      showSuccessToast("Value saved")
      await refresh()
    },
  })
  const manage = useMutation({
    mutationFn: async ({ action, name, key }: Manage) => {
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
      if (action === "create") setNamespace(name)
      if (action === "remove") setNamespace(null)
      showSuccessToast(
        action === "create" ? "Namespace ready" : "Deleted successfully",
      )
      await refresh()
    },
  })

  return {
    namespaces,
    entries,
    namespace,
    selectedKey,
    keyName,
    value,
    validation,
    save,
    manage,
    busy: save.isPending || manage.isPending,
    refresh,
    /** Draft edits, marking the editor dirty. */
    editKey: (next: string) => {
      dirty.current = true
      setKeyName(next)
    },
    editValue: (next: string) => {
      dirty.current = true
      setValue(next)
      setValidation("")
    },
    selectNamespace: async (name: string) => {
      if (!(await confirmDiscard())) return false
      resetEditor()
      save.reset()
      manage.reset()
      setNamespace(name)
      return true
    },
    /** Resolves to true if creation started (not cancelled). */
    createNamespace: async (name: string) => {
      if (!validName(name) || !(await confirmDiscard())) return false
      manage.mutate({ action: "create", name })
      return true
    },
    newValue: async () => {
      if (await confirmDiscard()) {
        resetEditor()
        save.reset()
      }
    },
    selectKey: async (key: string) => {
      if (!(await confirmDiscard())) return
      dirty.current = false
      setSelectedKey(key)
      setKeyName(key)
      setValue(JSON.stringify(entries.data?.[key], null, 2))
      setValidation("")
      save.reset()
    },
    saveValue: async () => {
      if (namespace === null) return
      setValidation("")
      if (!validName(keyName))
        return setValidation(
          "Enter a nonblank key of up to 255 characters without NUL characters.",
        )
      let parsed: unknown
      try {
        parsed = parseJson(value)
      } catch {
        return setValidation(
          "Enter valid JSON, for example an object, string, number, boolean or null.",
        )
      }
      if (
        selectedKey === null &&
        entries.data &&
        keyName in entries.data &&
        !(await confirm({
          title: `Replace the existing value for “${keyName}”?`,
          confirmLabel: "Replace",
        }))
      )
        return
      save.mutate({ namespace, key: keyName, value: parsed })
    },
    clearValues: async () => {
      if (
        namespace !== null &&
        (await confirm({
          title: `Delete all values in “${namespace}”?`,
          description:
            "The namespace will remain. Unsaved edits will be discarded.",
          confirmLabel: "Delete values",
          destructive: true,
        }))
      )
        manage.mutate({ action: "clear", name: namespace })
    },
    removeNamespace: async () => {
      if (
        namespace !== null &&
        (await confirm({
          title: `Delete namespace “${namespace}”?`,
          description:
            "All its values will be deleted. Unsaved edits will be discarded.",
          confirmLabel: "Delete namespace",
          destructive: true,
        }))
      )
        manage.mutate({ action: "remove", name: namespace })
    },
    deleteValue: async () => {
      if (
        namespace !== null &&
        selectedKey !== null &&
        (await confirm({
          title: `Delete “${selectedKey}” from “${namespace}”?`,
          description: "Unsaved edits will be discarded.",
          confirmLabel: "Delete value",
          destructive: true,
        }))
      )
        manage.mutate({ action: "delete", name: namespace, key: selectedKey })
    },
  }
}

export type Datastore = ReturnType<typeof useDatastore>
