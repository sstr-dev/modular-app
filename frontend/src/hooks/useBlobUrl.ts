import { useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"

/**
 * Object URL for a file the API serves only with the access token (so it
 * cannot be a plain <img src>). The blob is cached by `queryKey`; the URL is
 * created and revoked by the same effect, so StrictMode re-runs and a second
 * mount get a fresh URL.
 */
export function useBlobUrl(
  queryKey: readonly unknown[],
  fetchBlob: (signal: AbortSignal) => Promise<unknown>,
  enabled = true,
) {
  const content = useQuery({
    queryKey,
    queryFn: async ({ signal }) => (await fetchBlob(signal)) as Blob,
    staleTime: Number.POSITIVE_INFINITY,
    enabled,
  })
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!content.data) return
    const created = URL.createObjectURL(content.data)
    setUrl(created)
    return () => {
      URL.revokeObjectURL(created)
      setUrl(undefined)
    }
  }, [content.data])
  return { url, content }
}
