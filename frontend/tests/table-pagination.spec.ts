import { expect, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "table-test"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith("/users/me")) {
      await route.fulfill({
        json: mockUser({
          id: "test-admin",
          email: "admin@example.com",
          full_name: "Test Admin",
          is_active: true,
          is_superuser: true,
        }),
      })
    } else if (url.pathname.includes("/users/")) {
      await route.fulfill({
        json: {
          data: Array.from({ length: 23 }, (_, index) => ({
            ...mockUser({
              id: `user-${index + 1}`,
              full_name: `User ${index + 1}`,
              email: `user${index + 1}@example.com`,
            }),
          })),
          count: 23,
        },
      })
    } else if (url.pathname.includes("/permissions")) {
      const skip = Number(url.searchParams.get("skip") ?? 0)
      const limit = Number(url.searchParams.get("limit") ?? 20)
      const permissions = Array.from({ length: 23 }, (_, index) => ({
        id: index + 1,
        key: `permission_${index + 1}`,
        category: "Test",
        description: "Demo permission",
        is_system: false,
      }))
      await route.fulfill({
        json: {
          data: permissions.slice(skip, skip + limit),
          count: permissions.length,
        },
      })
    } else {
      await mockApiFallback(route)
    }
  })
})

test("client pagination updates rows, page size and navigation", async ({
  page,
}) => {
  await page.goto("/admin")
  const rows = page.locator("tbody tr")
  await expect(rows).toHaveCount(10)
  await expect(
    page.getByRole("cell", { name: "User 1", exact: true }),
  ).toBeVisible()
  await page
    .getByRole("button", { name: "Go to next page", exact: true })
    .click()
  await expect(
    page.getByRole("cell", { name: "User 11", exact: true }),
  ).toBeVisible()
  await page
    .getByRole("button", { name: "Go to last page", exact: true })
    .click()
  await expect(rows).toHaveCount(3)
  await expect(
    page.getByRole("button", { name: "Go to next page", exact: true }),
  ).toBeDisabled()
  await page
    .getByRole("button", { name: "Go to previous page", exact: true })
    .click()
  await expect(rows).toHaveCount(10)
  await page
    .getByRole("button", { name: "Go to first page", exact: true })
    .click()
  await page.getByRole("combobox").click()
  await page.getByRole("option", { name: "5", exact: true }).click()
  await expect(rows).toHaveCount(5)
  await expect(
    page.getByRole("cell", { name: "User 1", exact: true }),
  ).toBeVisible()
  await page
    .getByRole("button", { name: "Go to next page", exact: true })
    .click()
  await expect(
    page.getByRole("cell", { name: "User 6", exact: true }),
  ).toBeVisible()
})

test("manual pagination displays the complete server page", async ({
  page,
}) => {
  await page.goto("/admin?tab=permissions")
  await expect(page.locator("tbody tr")).toHaveCount(20)
  await expect(page.getByText("Rows per page")).toHaveCount(0)
  await page.getByRole("button", { name: "Next", exact: true }).click()
  await expect(page.locator("tbody tr")).toHaveCount(3)
  await expect(
    page.getByRole("cell", { name: "permission_21", exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Next", exact: true }),
  ).toBeDisabled()
  await page.getByRole("button", { name: "Previous", exact: true }).click()
  await expect(page.locator("tbody tr")).toHaveCount(20)
})

test("empty server results retain the empty message", async ({ page }) => {
  await page.route("**/api/v1/roles**", (route) =>
    route.fulfill({ json: { data: [], count: 0 } }),
  )
  await page.goto("/admin?tab=roles")
  await expect(
    page.getByText("No roles found. Create a role to get started."),
  ).toBeVisible()
})
