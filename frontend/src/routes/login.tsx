import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createFileRoute,
  Link as RouterLink,
  redirect,
  useNavigate,
} from "@tanstack/react-router"
import { KeyRound } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import type { Body_login_login_access_token as AccessToken } from "@/client"
import { client } from "@/client/client.gen"
import { AuthLayout } from "@/components/Common/AuthLayout"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import { PasswordInput } from "@/components/ui/password-input"
import useAppSettings, { registrationAllowed } from "@/hooks/useAppSettings"
import useAuth, { isLoggedIn } from "@/hooks/useAuth"

const formSchema = z.object({
  username: z.email({ message: "Invalid email address" }),
  password: z
    .string()
    .min(1, { message: "Password is required" })
    .min(8, { message: "Password must be at least 8 characters" }),
}) satisfies z.ZodType<AccessToken>

type FormData = z.infer<typeof formSchema>

export const Route = createFileRoute("/login")({
  component: Login,
  validateSearch: (
    search: Record<string, unknown>,
  ): { admin?: boolean; error?: string } => ({
    error: search.error === "oidc_failed" ? "oidc_failed" : undefined,
    admin: search.admin === true || search.admin === "true" ? true : undefined,
  }),
  beforeLoad: async () => {
    if (
      isLoggedIn() &&
      !new URLSearchParams(window.location.hash.slice(1)).has("oidc_code")
    ) {
      throw redirect({
        to: "/",
      })
    }
  },
  head: () => ({
    meta: [
      {
        title: "Log In",
      },
    ],
  }),
})

type PublicOIDCInfo = {
  enabled: boolean
  providers: {
    id: number
    button_text: string
    icon_url: string | null
    login_url: string | null
  }[]
}

function OIDCLoginButtons() {
  const query = useQuery({
    queryKey: ["oidc-public-info"],
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await client.request<{ 200: PublicOIDCInfo }, unknown, true>({
          url: "/api/v1/oidc/public-info",
          method: "GET",
          signal,
          timeout: 10000,
          throwOnError: true,
        })
      ).data,
  })
  return (
    <div className="mt-6 grid gap-3">
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading SSO providers…"
        errorMessage="Unable to load SSO providers."
        onRetry={() => void query.refetch()}
      />
      {query.data?.enabled &&
        query.data.providers.map((provider) => (
          <Button
            key={provider.id}
            type="button"
            variant="outline"
            disabled={!provider.login_url}
            onClick={() => {
              if (!provider.login_url) return
              const url = new URL(
                provider.login_url,
                client.getConfig().baseURL || window.location.origin,
              )
              if (url.protocol === "https:" || url.protocol === "http:")
                window.location.assign(url.href)
            }}
          >
            {provider.icon_url ? (
              <img
                src={provider.icon_url}
                alt=""
                className="size-4 object-contain"
                referrerPolicy="no-referrer"
              />
            ) : (
              <KeyRound className="size-4" aria-hidden="true" />
            )}
            {provider.button_text}
          </Button>
        ))}
      {query.data?.enabled &&
        query.data.providers.some((provider) => !provider.login_url) && (
          <p className="text-center text-sm text-muted-foreground">
            SSO login is not available yet.
          </p>
        )}
    </div>
  )
}

function Login() {
  const { loginMutation } = useAuth()
  const settings = useAppSettings()
  const { admin = false, error: oidcError } = Route.useSearch()
  const [oidcCode] = useState(() =>
    new URLSearchParams(window.location.hash.slice(1)).get("oidc_code"),
  )
  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: {
      username: "",
      password: "",
    },
  })

  const onSubmit = (data: FormData) => {
    if (loginMutation.isPending) return
    loginMutation.mutate(data)
  }

  if (oidcCode)
    return (
      <AuthLayout>
        <OIDCCompletion code={oidcCode} />
      </AuthLayout>
    )
  if (!settings.data)
    return (
      <AuthLayout>
        <QueryState
          pending={settings.isPending}
          error={settings.isError}
          loadingMessage="Loading login settings…"
          errorMessage="Unable to load login settings."
          onRetry={() => void settings.refetch()}
        />
      </AuthLayout>
    )
  const config = settings.data
  const passwordAllowed =
    admin || (config.auth_mode !== "disabled" && config.password_login_enabled)
  return (
    <AuthLayout>
      {oidcError && (
        <p role="alert" className="mb-4 text-destructive">
          SSO login failed. Please try again or contact your administrator.
        </p>
      )}
      {admin && <p className="mb-4 text-center">Administrator login</p>}
      {passwordAllowed && (
        <Form {...form}>
          <form
            onSubmit={form.handleSubmit(onSubmit)}
            className="flex flex-col gap-6"
          >
            <div className="flex flex-col items-center gap-2 text-center">
              <h1 className="text-2xl font-bold">Login to your account</h1>
            </div>

            <div className="grid gap-4">
              <FormField
                control={form.control}
                name="username"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Email</FormLabel>
                    <FormControl>
                      <Input
                        data-testid="email-input"
                        placeholder="user@example.com"
                        type="email"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage className="text-xs" />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="password"
                render={({ field }) => (
                  <FormItem>
                    <div className="flex items-center">
                      <FormLabel>Password</FormLabel>
                      <RouterLink
                        to="/recover-password"
                        className="ml-auto text-sm underline-offset-4 hover:underline"
                      >
                        Forgot your password?
                      </RouterLink>
                    </div>
                    <FormControl>
                      <PasswordInput
                        data-testid="password-input"
                        placeholder="Password"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage className="text-xs" />
                  </FormItem>
                )}
              />

              <LoadingButton type="submit" loading={loginMutation.isPending}>
                Log In
              </LoadingButton>
            </div>

            {registrationAllowed(config) && !admin && (
              <div className="text-center text-sm">
                Don't have an account yet?{" "}
                <RouterLink
                  to="/signup"
                  className="underline underline-offset-4"
                >
                  Sign up
                </RouterLink>
              </div>
            )}
          </form>
        </Form>
      )}
      {!admin && config.auth_mode !== "disabled" && <OIDCLoginButtons />}
      {!admin && config.auth_mode === "disabled" && <p>Login is disabled.</p>}
      {config.auth_mode !== "required" && (
        <RouterLink to="/" className="mt-4 block text-center underline">
          Continue as guest
        </RouterLink>
      )}
      {!admin && (
        <RouterLink
          to="/login"
          search={{ admin: true }}
          className="mt-4 block text-center text-sm underline"
        >
          Administrator login
        </RouterLink>
      )}
    </AuthLayout>
  )
}

function OIDCCompletion({ code }: { code: string }) {
  const started = useRef(false)
  const [failed, setFailed] = useState(false)
  const cache = useQueryClient()
  const navigate = useNavigate()
  useEffect(() => {
    if (started.current) return
    started.current = true
    window.history.replaceState(
      window.history.state,
      "",
      window.location.pathname + window.location.search,
    )
    void client
      .request<{ 200: { access_token: string } }, unknown, true>({
        url: "/api/v1/oidc/complete",
        baseURL: "",
        method: "POST",
        body: { code },
        headers: { "Content-Type": "application/json" },
        withCredentials: true,
        timeout: 15000,
        throwOnError: true,
      })
      .then(({ data }) => {
        localStorage.setItem("access_token", data.access_token)
        cache.clear()
        void navigate({ to: "/", replace: true })
      })
      .catch(() => setFailed(true))
  }, [code, cache, navigate])
  return failed ? (
    <div className="space-y-4">
      <p role="alert">SSO login could not be completed. Please start again.</p>
      <a href="/login" className="underline">
        Back to login
      </a>
    </div>
  ) : (
    <p role="status">Completing SSO login…</p>
  )
}
