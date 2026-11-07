import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { useRef } from "react"
import { useForm, useWatch } from "react-hook-form"
import { type NotePublic, NotesService } from "@/client"
import {
  notesReadNoteQueryKey,
  notesReadNotesQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { ErrorNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { allOf } from "@/lib/queryKeys"
import { getErrorMessage } from "@/utils"
import {
  type NoteFormValues,
  noteSchema,
  toFormValues,
  toPayload,
} from "./schema"

/**
 * Create (no `note`) or edit a note. Keyed by id and revision in the parent,
 * so a saved or reloaded note starts a fresh form. Ctrl/Cmd+S saves.
 */
export function NoteEditor({ note }: { note?: NotePublic }) {
  const { user, can } = useAuth()
  const navigate = useNavigate({ from: "/notes" })
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const writable = can("notes:write")
  const owner = !note || note.owner_id === user?.id
  const form = useForm<NoteFormValues>({
    resolver: zodResolver(noteSchema),
    defaultValues: toFormValues(note),
    mode: "onTouched",
  })
  const shared = useWatch({ control: form.control, name: "is_shared" })
  // Set before the post-save navigation, which must not ask to discard.
  const finished = useRef(false)
  const save = useMutation({
    mutationFn: async (values: NoteFormValues) => {
      const body = toPayload(values)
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
      finished.current = true
      queryClient.setQueryData(
        notesReadNoteQueryKey({ path: { note_id: saved.id } }),
        saved,
      )
      void queryClient.invalidateQueries({
        queryKey: allOf(notesReadNotesQueryKey),
      })
      void navigate({ search: { note: saved.id } })
    },
  })
  const remove = useMutation({
    mutationFn: () => NotesService.deleteNote({ path: { note_id: note!.id } }),
    onSuccess: () => {
      finished.current = true
      if (note)
        queryClient.removeQueries({
          queryKey: notesReadNoteQueryKey({ path: { note_id: note.id } }),
          exact: true,
        })
      void queryClient.invalidateQueries({
        queryKey: allOf(notesReadNotesQueryKey),
      })
      void navigate({ search: { note: undefined } })
    },
  })
  const busy = save.isPending || remove.isPending
  const { isDirty } = form.formState
  useUnsavedChanges(() => isDirty && !finished.current, "note changes")
  if (!note && !writable) return <p>Select a note to read it.</p>
  const submit = form.handleSubmit((values) => {
    if (writable && !busy) save.mutate(values)
  })
  return (
    <form
      noValidate
      className={cardVariants({ className: "min-w-0 space-y-4 p-4 sm:p-6" })}
      onKeyDown={(event) => {
        if (
          (event.ctrlKey || event.metaKey) &&
          event.key.toLowerCase() === "s"
        ) {
          event.preventDefault()
          if (writable && !busy && (isDirty || !note)) void submit()
        }
      }}
      onSubmit={submit}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{note ? "Note" : "New note"}</h2>
        <span role="status" className="text-xs text-muted-foreground">
          {remove.isPending
            ? "Deleting note…"
            : save.isPending
              ? "Saving changes…"
              : isDirty
                ? "Unsaved changes"
                : note
                  ? "Saved"
                  : "New draft"}
        </span>
      </div>
      <fieldset disabled={busy} className="space-y-4">
        <TextField
          form={form}
          name="title"
          label="Title"
          maxLength={200}
          readOnly={!writable}
          placeholder="Note title"
        />
        <TextField
          form={form}
          name="text"
          label="Text"
          multiline
          rows={16}
          maxLength={100000}
          readOnly={!writable}
          placeholder="Write your note…"
          controlClassName="min-h-72 resize-y leading-relaxed sm:min-h-96"
        />
        <TextField
          form={form}
          name="tags"
          label="Tags (comma-separated)"
          readOnly={!writable}
          placeholder="ideas, project"
        />
        {writable && owner ? (
          <CheckboxField
            form={form}
            name="is_shared"
            label="Shared note"
            description={
              shared
                ? "Visible to users with Notes access; users with write access can edit. Only the creator can change visibility or delete."
                : "Private: visible only to you."
            }
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            {shared
              ? "Shared note. Only the creator can change visibility or delete."
              : "Private note."}
          </p>
        )}
        {note && (
          <p className="text-xs text-muted-foreground">
            Updated {new Date(note.updated_at).toLocaleString()}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {writable && (
            <LoadingButton
              type="submit"
              loading={save.isPending}
              disabled={busy || (!!note && !isDirty)}
            >
              Save note
            </LoadingButton>
          )}
          {note && owner && can("notes:delete") && (
            <Button
              type="button"
              variant="destructive"
              disabled={busy}
              onClick={async () => {
                if (
                  await confirm({
                    title: "Delete this note?",
                    description: "Unsaved changes will also be discarded.",
                    confirmLabel: "Delete note",
                    destructive: true,
                  })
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
        <ErrorNotice>{getErrorMessage(save.error ?? remove.error)}</ErrorNotice>
      )}
      {save.isSuccess && <p role="status">Note saved.</p>}
    </form>
  )
}
