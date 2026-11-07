import { expect, test } from "bun:test"
import { noteSchema, parseTags, toPayload } from "@/components/Notes/schema"
import { isCancellable } from "@/components/Workers/tasks"

test("only waiting tasks and running app jobs can be cancelled", () => {
  expect(isCancellable({ state: "queued", name: "x" })).toBe(true)
  expect(isCancellable({ state: "retrying", name: "x" })).toBe(true)
  expect(isCancellable({ state: "active", name: "x" })).toBe(false)
  expect(isCancellable({ state: "active", name: "app.apps.run_job" })).toBe(
    true,
  )
  expect(isCancellable({ state: "succeeded", name: "app.apps.run_job" })).toBe(
    false,
  )
})

test("note tags are trimmed, de-duplicated and limited", () => {
  expect(parseTags(" ideas, project,,ideas ")).toEqual(["ideas", "project"])
  const values = { title: " Plan ", text: "", tags: "a, b", is_shared: false }
  expect(toPayload(values)).toEqual({
    title: "Plan",
    text: "",
    tags: ["a", "b"],
    is_shared: false,
  })
  expect(noteSchema.safeParse({ ...values, title: "  " }).success).toBe(false)
  expect(
    noteSchema.safeParse({ ...values, tags: "x".repeat(51) }).success,
  ).toBe(false)
  const many = Array.from({ length: 21 }, (_, index) => `t${index}`).join(",")
  expect(noteSchema.safeParse({ ...values, tags: many }).success).toBe(false)
})
