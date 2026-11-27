import { useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { integrationsListIntegrationsOptions } from "@/client/@tanstack/react-query.gen"

/** Whether an integration (e.g. "paperless") is configured. */
export function useIntegration(key: string) {
  const list = useQuery({
    ...integrationsListIntegrationsOptions(),
    staleTime: 60_000,
  })
  return list.data?.find((item) => item.key === key)?.configured === true
}

/** `value` once it has not changed for `delay` ms (search boxes). */
export function useDebounced<T>(value: T, delay = 300) {
  const [current, setCurrent] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return current
}
