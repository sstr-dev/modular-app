import { ReactQueryDevtools } from "@tanstack/react-query-devtools"
import {
  Asset,
  createRootRoute,
  Outlet,
  useRouter,
  useTags,
} from "@tanstack/react-router"
import { TanStackRouterDevtools } from "@tanstack/react-router-devtools"
import { useEffect } from "react"
import ErrorComponent from "@/components/Common/ErrorComponent"
import NotFound from "@/components/Common/NotFound"
import useAppSettings from "@/hooks/useAppSettings"
import { PRODUCT_NAME } from "@/lib/product"

export const Route = createRootRoute({
  component: () => (
    <>
      <AppHead />
      <Outlet />
      <TanStackRouterDevtools position="bottom-right" />
      <ReactQueryDevtools initialIsOpen={false} />
    </>
  ),
  notFoundComponent: () => <NotFound />,
  errorComponent: () => <ErrorComponent />,
})

function AppHead() {
  const { data } = useAppSettings()
  const appName = data?.app_name || PRODUCT_NAME
  const language = data?.default_language
  useEffect(() => {
    if (language) document.documentElement.lang = language
  }, [language])
  const tags = useTags()
  const nonce = useRouter().options.ssr?.nonce
  return (
    <>
      {tags.map((tag) => (
        <Asset
          {...(tag.tag === "title"
            ? { ...tag, children: `${tag.children} - ${appName}` }
            : tag)}
          key={`app-meta-${JSON.stringify(tag)}`}
          nonce={nonce}
        />
      ))}
      {!tags.some((tag) => tag.tag === "title") && <title>{appName}</title>}
    </>
  )
}
