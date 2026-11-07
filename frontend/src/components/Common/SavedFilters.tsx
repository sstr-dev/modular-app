import { useEffect, useState } from "react"
import { WarningNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"

type Filters = Record<string, string>
type Stored = { current: Filters; views: Record<string, Filters> }

function normalize(value: unknown, defaults: Filters): Filters {
  if (!value || typeof value !== "object") return { ...defaults }
  return Object.fromEntries(
    Object.entries(defaults).map(([key, fallback]) => [
      key,
      key in value && typeof (value as Filters)[key] === "string"
        ? (value as Filters)[key].slice(0, 500)
        : fallback,
    ]),
  )
}

function read(key: string, defaults: Filters): Stored {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || "null")
    return {
      current: normalize(raw?.current, defaults),
      views: Object.fromEntries(
        Object.entries(raw?.views ?? {})
          .slice(0, 20)
          .map(([name, value]) => [
            name.slice(0, 50),
            normalize(value, defaults),
          ]),
      ),
    }
  } catch {
    return { current: { ...defaults }, views: {} }
  }
}

export function useSavedFilters(
  scope: string,
  userId: string | undefined,
  defaults: Filters,
) {
  const key = `workspace-filters:v1:${userId ?? "anonymous"}:${scope}`
  const [saved, setSaved] = useState(() => ({ key, ...read(key, defaults) }))
  // Do not display or persist another account's filters while authentication changes.
  const current = saved.key === key ? saved : { key, ...read(key, defaults) }
  const [storageError, setStorageError] = useState(false)
  useEffect(() => {
    if (!userId || saved.key !== key) return
    try {
      localStorage.setItem(
        key,
        JSON.stringify({ current: saved.current, views: saved.views }),
      )
      setStorageError(false)
    } catch {
      setStorageError(true)
    }
  }, [key, saved, userId])
  const setFilters = (filters: Filters) =>
    setSaved({ ...current, current: normalize(filters, defaults) })
  const save = (name: string) =>
    setSaved({
      ...current,
      views: { ...current.views, [name]: current.current },
    })
  const remove = (name: string) =>
    setSaved({
      ...current,
      views: Object.fromEntries(
        Object.entries(current.views).filter(([key]) => key !== name),
      ),
    })
  return {
    filters: current.current,
    setFilters,
    views: current.views,
    save,
    remove,
    reset: () => setFilters(defaults),
    storageError,
  }
}

export function SavedFilters({
  state,
}: {
  state: ReturnType<typeof useSavedFilters>
}) {
  const [name, setName] = useState("")
  const [selected, setSelected] = useState("")
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <NativeSelect
          aria-label="Saved filters"
          wrapperClassName="w-auto"
          value={selected}
          onChange={(event) => {
            const name = event.target.value
            setSelected(name)
            if (state.views[name]) state.setFilters(state.views[name])
          }}
        >
          <option value="">Saved filters</option>
          {Object.keys(state.views).map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </NativeSelect>
        <Input
          aria-label="Filter name"
          className="w-44"
          placeholder="Name this filter"
          maxLength={50}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <Button
          variant="outline"
          disabled={
            !name.trim() ||
            (Object.keys(state.views).length >= 20 && !state.views[name.trim()])
          }
          onClick={() => {
            const trimmed = name.trim()
            state.save(trimmed)
            setSelected(trimmed)
            setName("")
          }}
        >
          Save filter
        </Button>
        <Button
          variant="outline"
          disabled={!selected || !state.views[selected]}
          onClick={() => {
            state.remove(selected)
            setSelected("")
          }}
        >
          Delete filter
        </Button>
        <Button
          variant="ghost"
          onClick={() => {
            state.reset()
            setSelected("")
          }}
        >
          Reset filters
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Filters are remembered for your account in this browser.
      </p>
      {state.storageError && (
        <WarningNotice>
          Browser storage unavailable. Filters will not survive a reload.
        </WarningNotice>
      )}
    </div>
  )
}
