import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createFileRoute,
  Link,
  redirect,
  useBlocker,
} from "@tanstack/react-router"
import { useRef, useState } from "react"

import { type NotePublic, NotesService, UsersService } from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import useAuth, { hasPermission } from "@/hooks/useAuth"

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
    meta: [{ title: `Notes - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` }],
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
      client.setQueryData(["note", user?.id, saved.id], saved)
      void client.invalidateQueries({ queryKey: ["notes"] })
      void navigate({ search: { note: saved.id } })
    },
  })
  const remove = useMutation({
    mutationFn: () => NotesService.deleteNote({ path: { note_id: note!.id } }),
    onSuccess: () => {
      dirty.current = false
      client.removeQueries({
        queryKey: ["note", user?.id, note?.id],
        exact: true,
      })
      void client.invalidateQueries({ queryKey: ["notes"] })
      void navigate({ search: { note: undefined } })
    },
  })
  const busy = save.isPending || remove.isPending
  if (!note && !writable) return <p>Select a note to read it.</p>
  return (
    <form
      className="space-y-4 rounded-lg border p-4"
      onChange={() => {
        dirty.current = true
      }}
      onSubmit={(event) => {
        event.preventDefault()
        if (writable && !busy) save.mutate()
      }}
    >
      <h2 className="text-lg font-semibold">{note ? "Note" : "New note"}</h2>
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
            rows={12}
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
            <Button type="submit" disabled={busy || !title.trim()}>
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
  const [search, setSearch] = useState("")
  const [scope, setScope] = useState<"all" | "private" | "shared">("all")
  const [page, setPage] = useState(0)
  const list = useQuery({
    queryKey: ["notes", user?.id, search, scope, page],
    queryFn: async ({ signal }) =>
      (
        await NotesService.readNotes({
          query: { q: search, scope, skip: page * 20, limit: 20 },
          signal,
        })
      ).data,
    enabled: can("notes:read"),
  })
  const detail = useQuery({
    queryKey: ["note", user?.id, noteId],
    queryFn: async ({ signal }) =>
      (await NotesService.readNote({ path: { note_id: noteId! }, signal }))
        .data,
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
      <h1 data-page-title className="text-xl font-semibold">
        Notes
      </h1>
      <p data-page-description className="text-sm text-muted-foreground">
        Your private notes and notes shared with the team.
      </p>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section aria-label="Notes list" className="space-y-4">
          {can("notes:write") && (
            <Button asChild>
              <Link to="/notes" search={{ note: undefined }}>
                New note
              </Link>
            </Button>
          )}
          <Input
            aria-label="Search notes"
            type="search"
            maxLength={200}
            placeholder="Search title, text or tags"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(0)
            }}
          />
          <label className="flex items-center gap-2">
            Show
            <select
              className="rounded-md border bg-background p-2"
              value={scope}
              onChange={(e) => {
                setScope(e.target.value as typeof scope)
                setPage(0)
              }}
            >
              <option value="all">All notes</option>
              <option value="private">Private notes</option>
              <option value="shared">Shared notes</option>
            </select>
          </label>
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
                <p className="text-muted-foreground">No notes found.</p>
              )}
              <div className="grid gap-3">
                {list.data.data.map((note) => (
                  <Link
                    key={note.id}
                    to="/notes"
                    search={{ note: note.id }}
                    aria-current={noteId === note.id ? "page" : undefined}
                    className="space-y-2 rounded-lg border p-4 hover:bg-muted/50 aria-[current=page]:bg-muted"
                  >
                    <h2 className="font-semibold">{note.title}</h2>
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
                <span>Page {page + 1}</span>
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
