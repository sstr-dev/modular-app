import type { Page } from "@playwright/test"

/** Opens a row's ⋮ menu (RowActionsMenu) and picks an action. */
export async function rowAction(page: Page, action: string, row?: string) {
  const triggers = page.getByRole("button", {
    name: row ? `Actions for ${row}` : /^Actions for /,
  })
  await triggers.first().click()
  await page.getByRole("menuitem", { name: action, exact: true }).click()
}
