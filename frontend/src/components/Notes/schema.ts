import { z } from "zod"
import type { NotePublic } from "@/client"

/** Comma-separated tags, trimmed, without empties or duplicates. */
export const parseTags = (value: string) => [
  ...new Set(
    value
      .split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
  ),
]

/** Mirrors NoteInput in app/modules/notes/schemas.py. */
export const noteSchema = z.object({
  title: z.string().trim().min(1, "Enter a title.").max(200),
  text: z.string().max(100000),
  tags: z
    .string()
    .refine((value) => parseTags(value).length <= 20, "Use at most 20 tags.")
    .refine(
      (value) => parseTags(value).every((tag) => tag.length <= 50),
      "Each tag can have at most 50 characters.",
    ),
  is_shared: z.boolean(),
})

export type NoteFormValues = z.input<typeof noteSchema>

export const toFormValues = (note?: NotePublic): NoteFormValues => ({
  title: note?.title ?? "",
  text: note?.text ?? "",
  tags: note?.tags?.join(", ") ?? "",
  is_shared: note?.is_shared ?? false,
})

export const toPayload = (values: NoteFormValues) => ({
  title: values.title.trim(),
  text: values.text,
  tags: parseTags(values.tags),
  is_shared: values.is_shared,
})
