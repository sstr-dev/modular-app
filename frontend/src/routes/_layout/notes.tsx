import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createFileRoute,
  Link,
  redirect,
  useBlocker,
} from "@tanstack/react-router"
import { useEffect, useRef, useState } from "react"

import { type NotePublic, NotesService, UsersService } from "@/client"
import {
  notesReadNoteOptions,
  notesReadNoteQueryKey,
  notesReadNotesOptions,
  notesReadNotesQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { PageHeader } from "@/components/Common/PageHeader"
import { SavedFilters, useSavedFilters } from "@/components/Common/SavedFilters"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import useAuth, { hasPermission } from "@/hooks/useAuth"
import { allOf } from "@/lib/queryKeys"

export const Route = createFileRoute("/_layout/notes")({
  staticData: { breadcrumb: "Notes" },
  component: Notes,
  validateSearch: (search: Record<string, unknown>): { note?: string } => ({
    note: typeof search.note === "string" ? search.note : undefined,
  }),
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!hasPermission(data, "notes:read")) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Notes" }],
  }),
})

function errorMessage(error: unknown) {
  if (
    error &&
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string"
  )
    return error.detail
  return "Unable to save changes. Check your input, connection and permissions."
}

function Editor({ note }: { note?: NotePublic }) {
  const { user, can } = useAuth()
  const navigate = Route.useNavigate()
  const client = useQueryClient()
  const dirty = useRef(false)
  const [changed, setChanged] = useState(false)
  const [title, setTitle] = useState(note?.title ?? "")
  const [text, setText] = useState(note?.text ?? "")
  const [tags, setTags] = useState(note?.tags?.join(", ") ?? "")
  const [shared, setShared] = useState(note?.is_shared ?? false)
  const owner = !note || note.owner_id === user?.id
  const writable = can("notes:write")
  useBlocker({
    shouldBlockFn: () =>
      dirty.current && !window.confirm("Discard unsaved note changes?"),
    enableBeforeUnload: () => dirty.current,
  })
  const save = useMutation({
    mutationFn: async () => {
      const body = {
        title,
        text,
        tags: tags
          .split(",")
          .map((tag) => tag.trim())
          .filter(Boolean),
        is_shared: shared,
      }
      return note
        ? (
            await NotesService.updateNote({
              path: { note_id: note.id },
              body: { ...body, revision: note.revision },
            })
          ).data
        : (await NotesService.createNote({ body })).data
    },
    onSuccess: (saved) => {
      dirty.current = false
      setChanged(false)
      client.setQueryData(
        notesReadNoteQueryKey({ path: { note_id: saved.id } }),
        saved,
      )
      void client.invalidateQueries({ queryKey: allOf(notesReadNotesQueryKey) })
      void navigate({ search: { note: saved.id } })
    },
  })
  const remove = useMutation({
    mutationFn: () => NotesService.deleteNote({ path: { note_id: note!.id } }),
    onSuccess: () => {
      dirty.current = false
      setChanged(false)
      if (note)
        client.removeQueries({
          queryKey: notesReadNoteQueryKey({ path: { note_id: note.id } }),
          exact: true,
        })
      void client.invalidateQueries({ queryKey: allOf(notesReadNotesQueryKey) })
      void navigate({ search: { note: undefined } })
    },
  })
  const busy = save.isPending || remove.isPending
  if (!note && !writable) return <p>Select a note to read it.</p>
  return (
    <form
      className="min-w-0 space-y-4 rounded-xl border bg-card p-4 sm:p-6"
      onChange={() => {
        dirty.current = true
        setChanged(true)
      }}
      onKeyDown={(event) => {
        if (
          (event.ctrlKey || event.metaKey) &&
          event.key.toLowerCase() === "s"
        ) {
          event.preventDefault()
          if (writable && !busy && title.trim() && (changed || !note))
            event.currentTarget.requestSubmit()
        }
      }}
      onSubmit={(event) => {
        event.preventDefault()
        if (writable && !busy) save.mutate()
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{note ? "Note" : "New note"}</h2>
        <span role="status" className="text-xs text-muted-foreground">
          {remove.isPending
            ? "Deleting note…"
            : save.isPending
              ? "Saving changes…"
              : changed
                ? "Unsaved changes"
                : note
                  ? "Saved"
                  : "New draft"}
        </span>
      </div>
      <fieldset disabled={busy} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="note-title">Title</Label>
          <Input
            id="note-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            maxLength={200}
            readOnly={!writable}
            placeholder="Note title"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="note-text">Text</Label>
          <Textarea
            id="note-text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="min-h-72 resize-y leading-relaxed sm:min-h-96"
            rows={16}
            maxLength={100000}
            readOnly={!writable}
            placeholder="Write your note…"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="note-tags">Tags (comma-separated)</Label>
          <Input
            id="note-tags"
            value={tags}
            onChange={(e) => setTags(e.target.value)}
            readOnly={!writable}
            placeholder="ideas, project"
          />
        </div>
        <div className="space-y-2">
          <label htmlFor="note-shared" className="flex items-center gap-2">
            <Checkbox
              id="note-shared"
              checked={shared}
              disabled={!writable || !owner}
              onCheckedChange={(value) => {
                setShared(value === true)
                dirty.current = true
                setChanged(true)
              }}
            />
            Shared note
          </label>
          <p className="text-sm text-muted-foreground">
            {shared
              ? "Visible to users with Notes access; users with write access can edit. Only the creator can change visibility or delete."
              : "Private: visible only to you."}
          </p>
        </div>
        {note && (
          <p className="text-xs text-muted-foreground">
            Updated {new Date(note.updated_at).toLocaleString()}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {writable && (
            <Button
              type="submit"
              disabled={busy || !title.trim() || (!!note && !changed)}
            >
              {save.isPending ? "Saving…" : "Save note"}
            </Button>
          )}
          {note && owner && can("notes:delete") && (
            <Button
              type="button"
              variant="destructive"
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    "Delete this note? Unsaved changes will also be discarded.",
                  )
                )
                  remove.mutate()
              }}
            >
              Delete note
            </Button>
          )}
        </div>
      </fieldset>
      {(save.isError || remove.isError) && (
        <p role="alert" className="text-destructive">
          {errorMessage(save.error ?? remove.error)}
        </p>
      )}
      {save.isSuccess && <p role="status">Note saved.</p>}
    </form>
  )
}

function Notes() {
  const { user, can } = useAuth()
  const { note: noteId } = Route.useSearch()
  const filters = useSavedFilters("notes", user?.id, {
    search: "",
    scope: "all",
    page: "0",
  })
  const search = filters.filters.search
  const scope =
    filters.filters.scope === "private" || filters.filters.scope === "shared"
      ? filters.filters.scope
      : "all"
  const page = Math.max(0, Number.parseInt(filters.filters.page, 10) || 0)
  const setPage = (value: number) =>
    filters.setFilters({ ...filters.filters, page: String(value) })
  const [query, setQuery] = useState(search)
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search), 250)
    return () => clearTimeout(timer)
  }, [search])
  const list = useQuery({
    ...notesReadNotesOptions({
      query: { q: query, scope, skip: page * 20, limit: 20 },
    }),
    enabled: can("notes:read"),
  })
  const detail = useQuery({
    ...notesReadNoteOptions({ path: { note_id: noteId ?? "" } }),
    enabled: can("notes:read") && Boolean(noteId),
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
  if (!can("notes:read"))
    return <p role="alert">You do not have permission to view notes.</p>
  return (
    <div className="space-y-4">
      <PageHeader
        title="Notes"
        description="Your private notes and notes shared with the team."
        actions={
          can("notes:write") && (
            <Button asChild>
              <Link to="/notes" search={{ note: undefined }}>
                New note
              </Link>
            </Button>
          )
        }
      />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(280px,1fr)_minmax(0,2fr)]">
        <section aria-label="Notes list" className="min-w-0 space-y-4">
          <Input
            aria-label="Search notes"
            type="search"
            maxLength={200}
            placeholder="Search title, text or tags"
            value={search}
            onChange={(e) => {
              filters.setFilters({
                ...filters.filters,
                search: e.target.value,
                page: "0",
              })
            }}
          />
          <label className="flex items-center gap-2">
            Show
            <select
              className="rounded-md border bg-background p-2"
              value={scope}
              onChange={(e) => {
                filters.setFilters({
                  ...filters.filters,
                  scope: e.target.value,
                  page: "0",
                })
              }}
            >
              <option value="all">All notes</option>
              <option value="private">Private notes</option>
              <option value="shared">Shared notes</option>
            </select>
          </label>
          <SavedFilters key={user?.id} state={filters} />
          {list.isPending ? (
            <p role="status">Loading notes…</p>
          ) : list.isError ? (
            <div role="alert">
              <p>Unable to load notes.</p>
              <Button
                variant="outline"
                onClick={() => {
                  void list.refetch()
                }}
              >
                Retry
              </Button>
            </div>
          ) : (
            <>
              {list.data.data.length === 0 && (
                <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
                  {search || scope !== "all"
                    ? "No matching notes. Try another search or reset your filters."
                    : "No notes yet. Create your first note to get started."}
                </div>
              )}
              <div className="grid gap-3">
                {list.data.data.map((note) => (
                  <Link
                    key={note.id}
                    to="/notes"
                    search={{ note: note.id }}
                    aria-current={noteId === note.id ? "page" : undefined}
                    className="min-w-0 space-y-2 rounded-lg border p-4 transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:border-primary aria-[current=page]:bg-muted"
                  >
                    <h2 className="break-words font-semibold">{note.title}</h2>
                    <p className="line-clamp-2 whitespace-pre-wrap text-sm text-muted-foreground">
                      {note.text}
                    </p>
                    <div className="flex flex-wrap gap-1">
                      <Badge variant="secondary">
                        {note.is_shared ? "Shared" : "Private"}
                      </Badge>
                      {(note.tags ?? []).map((tag) => (
                        <Badge key={tag} variant="outline">
                          {tag}
                        </Badge>
                      ))}
                    </div>
                    <time
                      dateTime={note.updated_at}
                      className="block text-xs text-muted-foreground"
                    >
                      Updated {new Date(note.updated_at).toLocaleString()}
                    </time>
                  </Link>
                ))}
              </div>
              <div className="flex items-center gap-3">
                <Button
                  variant="outline"
                  disabled={page === 0}
                  onClick={() => setPage(page - 1)}
                >
                  Previous
                </Button>
                <span className="text-sm text-muted-foreground">
                  Page {page + 1} · {list.data.count} notes
                </span>
                <Button
                  variant="outline"
                  disabled={(page + 1) * 20 >= list.data.count}
                  onClick={() => setPage(page + 1)}
                >
                  Next
                </Button>
              </div>
            </>
          )}
        </section>
        {noteId ? (
          detail.isPending ? (
            <p role="status">Loading note…</p>
          ) : detail.isError ? (
            <div role="alert">
              <p>
                Note unavailable. It may be private, deleted, or access may have
                changed.
              </p>
              <Button
                variant="outline"
                onClick={() => {
                  void detail.refetch()
                }}
              >
                Retry
              </Button>
            </div>
          ) : (
            <Editor
              key={`${detail.data.id}:${detail.data.revision}`}
              note={detail.data}
            />
          )
        ) : (
          <Editor key="new" />
        )}
      </div>
    </div>
  )
}
