import { describe, expect, test } from "bun:test"
import { appDefaults, appSchema } from "@/components/Apps/schema"

const valid = {
  ...appDefaults,
  id: "markdown-editor",
  name: "Markdown Editor",
  url: "https://app.example.com",
}
const issues = (values: object) => {
  const result = appSchema.safeParse({ ...valid, ...values })
  return result.success
    ? {}
    : Object.fromEntries(
        result.error.issues.map((issue) => [
          issue.path.join("."),
          issue.message,
        ]),
      )
}

describe("app form schema", () => {
  test("accepts a complete external app", () => {
    expect(issues({})).toEqual({})
  })

  test("validates the slug format", () => {
    expect(issues({ id: "Markdown_Editor" })).toHaveProperty("id")
    expect(issues({ id: "a--b" })).toHaveProperty("id")
    expect(issues({ id: "a-b-1" })).toEqual({})
  })

  test("requires a launch URL only for external apps", () => {
    expect(issues({ url: "" })).toHaveProperty("url")
    expect(issues({ url: "", install_method: "upload" })).toEqual({})
    expect(issues({ url: "ftp://example.com" })).toHaveProperty("url")
  })

  test("requires owner/repository for GitHub sources", () => {
    const github = { install_method: "github_release", url: "" }
    expect(issues(github)).toHaveProperty("repository")
    expect(issues({ ...github, repository: "not a repo" })).toHaveProperty(
      "repository",
    )
    expect(issues({ ...github, repository: "owner/app" })).toEqual({})
  })

  test("checks repository file lists", () => {
    const files = {
      install_method: "github_repo_files",
      url: "",
      repository: "owner/app",
    }
    expect(issues({ ...files, asset_pattern: "index.html\napp.js" })).toEqual(
      {},
    )
    expect(issues({ ...files, asset_pattern: "a.js\na.js" })).toHaveProperty(
      "asset_pattern",
    )
    expect(issues({ ...files, asset_pattern: "a.js\n\nb.js" })).toHaveProperty(
      "asset_pattern",
    )
    expect(issues({ ...files, asset_pattern: "../secret" })).toHaveProperty(
      "asset_pattern",
    )
  })

  test("rejects path traversal and absolute paths", () => {
    expect(issues({ entrypoint: "/index.html" })).toHaveProperty("entrypoint")
    expect(issues({ strip_directory: "dist/../.." })).toHaveProperty(
      "strip_directory",
    )
    expect(issues({ entry_pattern: "*/index.html" })).toEqual({})
  })

  test("needs numbers for order and interval", () => {
    expect(issues({ sort_order: Number.NaN })).toHaveProperty("sort_order")
    expect(issues({ check_interval: 0 })).toHaveProperty("check_interval")
  })
})
