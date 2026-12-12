import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { createRouter, RouterProvider } from "@tanstack/react-router"
import { StrictMode } from "react"
import ReactDOM from "react-dom/client"
import { client } from "./client/client.gen"
import { ConfirmProvider } from "./components/Common/ConfirmProvider"
import { ThemeProvider } from "./components/theme-provider"
import { Toaster } from "./components/ui/sonner"
import "./index.css"
import "./styles/themes.css"
import { closeRpcClient } from "./lib/rpc"
import { sessionEnded } from "./lib/session"
import { routeTree } from "./routeTree.gen"

client.setConfig({
  baseURL: import.meta.env.VITE_API_URL ?? "",
  auth: (auth) =>
    auth.scheme === "bearer"
      ? localStorage.getItem("access_token") || undefined
      : undefined,
})

const handleApiError = (error: Error) => {
  if (!sessionEnded(error)) return
  // Parallel queries can all fail; only act on the first one.
  if (localStorage.getItem("access_token") === null) return
  // Drop the token and everything cached with it, so the login page opens
  // (it redirects away while a token is stored) and nothing stale remains.
  localStorage.removeItem("access_token")
  queryClient.clear()
  closeRpcClient()
  void router.navigate({ to: "/login", search: { expired: true } })
}
const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: handleApiError,
  }),
  mutationCache: new MutationCache({
    onError: handleApiError,
  }),
})

const router = createRouter({ routeTree })
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider defaultTheme="dark">
      <QueryClientProvider client={queryClient}>
        <ConfirmProvider>
          <RouterProvider router={router} />
        </ConfirmProvider>
        <Toaster richColors closeButton />
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
