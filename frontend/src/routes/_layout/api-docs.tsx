import { createFileRoute, redirect } from "@tanstack/react-router"

import { UsersService } from "@/client"
import { Iframe } from "@/components/ui/iframe"

export const Route = createFileRoute("/_layout/api-docs")({
  staticData: { breadcrumb: "API Docs" },
  component: ApiDocs,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [
      { title: `API Docs - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` },
    ],
  }),
})

function ApiDocs() {
  const apiUrl = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "")

  return (
    <div className="space-y-6">
      <h1 data-page-title className="text-xl font-semibold tracking-tight">
        API Docs
      </h1>
      <Iframe
        src={`${apiUrl}/docs`}
        title="Swagger API documentation"
        className="h-[calc(100dvh-14rem)] min-h-96 bg-white"
        loading="eager"
        showLoader
      />
    </div>
  )
}
