import { z } from "zod"
import type { ApplicationCreate, ApplicationPublic } from "@/client"

/** Mirrors the backend rules in app/modules/apps/schemas.py. */
const relativePath = (value: string) =>
  !value ||
  !(
    value.startsWith("/") ||
    value.includes("\\") ||
    value.includes(":") ||
    value
      .split("/")
      .some((part) => part === "" || part === "." || part === "..") ||
    [...value].some((character) => character.charCodeAt(0) < 32)
  )
const RELATIVE_PATH =
  "Use a relative path without leading /, .. or backslashes."

const httpUrl = (value: string) => {
  if (!value) return true
  try {
    return ["http:", "https:"].includes(new URL(value).protocol)
  } catch {
    return false
  }
}
const HTTP_URL = "Enter an http:// or https:// URL."

export const installMethods = {
  external: "External link",
  upload: "ZIP upload",
  github_release: "GitHub release",
  github_repo_files: "GitHub repository files",
} as const

export const isGitHub = (method: AppFormValues["install_method"]) =>
  method === "github_release" || method === "github_repo_files"

export const appSchema = z
  .object({
    id: z
      .string()
      .min(1, "Enter a slug.")
      .max(64)
      .regex(
        /^[a-z0-9]+(?:-[a-z0-9]+)*$/,
        "Use lowercase letters, digits and single hyphens, e.g. markdown-editor.",
      ),
    name: z.string().trim().min(1, "Enter a name.").max(100),
    description: z.string().max(2000),
    category: z.string().trim().min(1, "Enter a category.").max(100),
    icon: z.string().max(100),
    homepage: z.string().max(2048).refine(httpUrl, HTTP_URL),
    url: z.string().max(2048).refine(httpUrl, HTTP_URL),
    sort_order: z.number({ error: "Enter a whole number." }).int(),
    install_method: z.enum([
      "external",
      "upload",
      "github_release",
      "github_repo_files",
    ]),
    entrypoint: z
      .string()
      .min(1, "Enter the entry file.")
      .max(200)
      .refine(relativePath, RELATIVE_PATH),
    strip_directory: z.string().max(200).refine(relativePath, RELATIVE_PATH),
    entry_pattern: z.string().max(200).refine(relativePath, RELATIVE_PATH),
    repository: z.string().max(200),
    asset_pattern: z.string().max(200),
    check_interval: z
      .number({ error: "Enter a number of seconds." })
      .positive("Use a positive interval."),
    is_enabled: z.boolean(),
    embedded: z.boolean(),
    trusted_content: z.boolean(),
    frame_maximized: z.boolean(),
    public_access: z.boolean(),
  })
  .superRefine((app, context) => {
    if (app.install_method === "external" && !app.url)
      context.addIssue({
        code: "custom",
        path: ["url"],
        message: "External apps need a launch URL.",
      })
    if (isGitHub(app.install_method)) {
      if (!app.repository)
        context.addIssue({
          code: "custom",
          path: ["repository"],
          message: "Enter the GitHub repository.",
        })
      else if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(app.repository))
        context.addIssue({
          code: "custom",
          path: ["repository"],
          message: "Use owner/repository, e.g. owner/browser-app.",
        })
    }
    if (app.install_method === "github_repo_files") {
      const paths = app.asset_pattern.split("\n")
      const message = !app.asset_pattern
        ? "List at least one file."
        : paths.some((path) => !path)
          ? "Remove empty lines."
          : new Set(paths).size !== paths.length
            ? "List each file only once."
            : paths.every(relativePath)
              ? null
              : RELATIVE_PATH
      if (message)
        context.addIssue({ code: "custom", path: ["asset_pattern"], message })
    }
  })

export type AppFormValues = z.infer<typeof appSchema>

export const appDefaults: AppFormValues = {
  id: "",
  name: "",
  description: "",
  category: "Apps",
  icon: "",
  is_enabled: true,
  sort_order: 0,
  url: "",
  homepage: "",
  embedded: true,
  trusted_content: false,
  frame_maximized: false,
  public_access: false,
  entrypoint: "index.html",
  install_method: "external",
  repository: "",
  asset_pattern: "*.zip",
  strip_directory: "",
  entry_pattern: "",
  check_interval: 86400,
}

/** Form values for an existing app (only the editable fields). */
export function toFormValues(app: ApplicationPublic): AppFormValues {
  const values = {} as Record<keyof AppFormValues, unknown>
  for (const key of Object.keys(appDefaults) as (keyof AppFormValues)[])
    values[key] = app[key]
  return values as AppFormValues
}

// Compile-time check: the form produces a valid create payload.
export const asCreate = (values: AppFormValues): ApplicationCreate => values
