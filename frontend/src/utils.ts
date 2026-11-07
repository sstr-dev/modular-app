import { AxiosError } from "axios"

/** Readable message for an API or client error (the backend's `detail` if any). */
export function getErrorMessage(err: unknown): string {
  return err instanceof Error
    ? extractErrorMessage(err)
    : "Something went wrong."
}

function extractErrorMessage(err: Error): string {
  if (err instanceof AxiosError) {
    const errDetail = (err.response?.data as { detail?: unknown } | undefined)
      ?.detail
    if (Array.isArray(errDetail) && errDetail.length > 0) {
      return errDetail[0].msg
    }
    if (typeof errDetail === "string") {
      return errDetail
    }
    return err.message
  }
  if (err instanceof Error && err.message) return err.message
  return "Something went wrong."
}

export const handleError = function (this: (msg: string) => void, err: Error) {
  const errorMessage = extractErrorMessage(err)
  this(errorMessage)
}

export const getInitials = (name: string): string => {
  return name
    .split(" ")
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase()
}

export const formatTimestamp = (value?: string | null, fallback = "—") => {
  if (!value) return fallback

  // Naive timestamps from SQLite represent UTC in this API.
  const date = new Date(
    /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`,
  )
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}
