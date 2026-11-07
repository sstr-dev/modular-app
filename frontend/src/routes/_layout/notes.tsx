import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link, redirect } from "@tanstack/react-router"
import { NotebookPen, SearchX } from "lucide-react"
import { useEffect, useState } from "react"

import { UsersService } from "@/client"
import {
  notesReadNoteOptions,
  notesReadNotesOptions,
} from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice, ErrorNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { LoadingState } from "@/components/Common/QueryState"
import { SavedFilters, useSavedFilters } from "@/components/Common/SavedFilters"
import { NoteEditor } from "@/components/Notes/NoteEditor"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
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
    meta: [{ title: "Notes" }],
  }),
})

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
    return (
      <AccessNotice>You do not have permission to view notes.</AccessNotice>
    )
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
          <div className="flex items-center gap-2">
            <label htmlFor="notes-scope">Show</label>
            <NativeSelect
              id="notes-scope"
              wrapperClassName="w-auto"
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
            </NativeSelect>
          </div>
          <SavedFilters key={user?.id} state={filters} />
          {list.isPending ? (
            <LoadingState message="Loading notes…" rows={5} />
          ) : list.isError ? (
            <ErrorNotice
              onRetry={() => {
                void list.refetch()
              }}
            >
              Unable to load notes.
            </ErrorNotice>
          ) : (
            <>
              {list.data.data.length === 0 && (
                <EmptyState
                  compact
                  icon={search || scope !== "all" ? SearchX : NotebookPen}
                  title={
                    search || scope !== "all"
                      ? "No matching notes"
                      : "No notes yet"
                  }
                  description={
                    search || scope !== "all"
                      ? "Try another search or reset your filters."
                      : "Create your first note to get started."
                  }
                />
              )}
              <div className="grid gap-3">
                {list.data.data.map((note) => (
                  <Link
                    key={note.id}
                    to="/notes"
                    search={{ note: note.id }}
                    aria-current={noteId === note.id ? "page" : undefined}
                    className={cardVariants({
                      interactive: true,
                      className:
                        "min-w-0 space-y-2 p-4 aria-[current=page]:border-primary aria-[current=page]:bg-muted",
                    })}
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
              <Pager
                page={page}
                onPageChange={setPage}
                count={list.data.count}
                pageSize={20}
                noun="notes"
                busy={list.isFetching}
              />
            </>
          )}
        </section>
        {noteId ? (
          detail.isPending ? (
            <LoadingState message="Loading note…" rows={6} />
          ) : detail.isError ? (
            <ErrorNotice
              onRetry={() => {
                void detail.refetch()
              }}
            >
              Note unavailable. It may be private, deleted, or access may have
              changed.
            </ErrorNotice>
          ) : (
            <NoteEditor
              key={`${detail.data.id}:${detail.data.revision}`}
              note={detail.data}
            />
          )
        ) : (
          <NoteEditor key="new" />
        )}
      </div>
    </div>
  )
}
