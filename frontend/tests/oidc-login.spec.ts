import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockLogin(
  page: Page,
  options: { fail?: boolean; disabled?: boolean } = {},
) {
  let exchanges = 0
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith("/app-settings/public-info"))
      return route.fulfill({
        json: {
          app_name: "Workshop",
          public_url: null,
          default_language: "en",
          default_timezone: "UTC",
          registration_enabled: false,
          password_login_enabled: true,
          auth_mode: options.disabled ? "disabled" : "required",
        },
      })
    if (path.endsWith("/oidc/public-info")) {
      expect(new URL(route.request().url()).origin).toBe(
        new URL(page.url()).origin,
      )
      return route.fulfill({
        json: {
          enabled: true,
          providers: [
            {
              id: 1,
              button_text: "Continue with Authentik",
              icon_url: null,
              login_url: "/api/v1/oidc/authentik/start",
            },
          ],
        },
      })
    }
    if (path.endsWith("/oidc/authentik/start"))
      return route.fulfill({
        contentType: "text/html",
        body: "Identity provider",
      })
    if (path.endsWith("/oidc/complete")) {
      expect(new URL(route.request().url()).origin).toBe(
        new URL(page.url()).origin,
      )
      exchanges++
      expect(route.request().method()).toBe("POST")
      expect(route.request().postDataJSON()).toEqual({ code: "test-handoff" })
      return options.fail
        ? route.fulfill({ status: 400, json: { detail: "Expired login" } })
        : route.fulfill({
            json: { access_token: "local-session", token_type: "bearer" },
          })
    }
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "oidc-user",
          email: "oidc@example.com",
          full_name: "SSO User",
          is_active: true,
          is_superuser: false,
          permissions: [],
        }),
      })
    return mockApiFallback(route)
  })
  return () => exchanges
}

test("enabled provider button navigates to backend start", async ({ page }) => {
  await mockLogin(page)
  await page.goto("/login")
  const button = page.getByRole("button", { name: "Continue with Authentik" })
  await expect(button).toBeEnabled()
  await Promise.all([
    page.waitForRequest((request) =>
      request.url().endsWith("/api/v1/oidc/authentik/start"),
    ),
    button.click(),
  ])
})

test("handoff is exchanged once, removed from URL and stored as local session", async ({
  page,
}) => {
  const exchanges = await mockLogin(page)
  await page.goto("/login#oidc_code=test-handoff")
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByTestId("user-menu")).toContainText("SSO User")
  expect(exchanges()).toBe(1)
  expect(await page.evaluate(() => localStorage.getItem("access_token"))).toBe(
    "local-session",
  )
})

test("expired handoff shows restart without storing a token", async ({
  page,
}) => {
  const exchanges = await mockLogin(page, { fail: true })
  await page.goto("/login#oidc_code=test-handoff")
  await expect(page.getByRole("alert")).toContainText(
    "SSO login could not be completed",
  )
  await expect(page).toHaveURL(/\/login$/)
  expect(exchanges()).toBe(1)
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).toBeNull()
})

test("provider rejection is visible and disabled login hides SSO", async ({
  page,
}) => {
  await mockLogin(page)
  await page.goto("/login?error=oidc_failed")
  await expect(page.getByRole("alert")).toContainText("SSO login failed")
  await page.unrouteAll()
  await mockLogin(page, { disabled: true })
  await page.goto("/login")
  await expect(
    page.getByText("Login is disabled.", { exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Continue with Authentik" }),
  ).toHaveCount(0)
})
