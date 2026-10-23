import { createFileRoute } from "@tanstack/react-router"

import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/")({
  staticData: { breadcrumb: "Dashboard" },
  component: Dashboard,
  head: () => ({
    meta: [
      {
        title: `Dashboard - ${import.meta.env.VITE_BRAND_NAME || "Apps"}`,
      },
    ],
  }),
})

function Dashboard() {
  const { user: currentUser } = useAuth()

  return (
    <div>
      <div>
        <h1 data-page-title className="text-2xl truncate max-w-sm">
          Hi, {currentUser?.full_name || currentUser?.email} 👋
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Welcome back, nice to see you again!!!
        </p>
      </div>
    </div>
  )
}
