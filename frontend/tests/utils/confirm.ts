import { expect, type Page } from "@playwright/test"

/** Accepts the in-app confirmation dialog (ConfirmProvider) with the given title. */
export async function acceptConfirm(
  page: Page,
  title: string | RegExp,
  button: string,
) {
  const dialog = page.getByRole("alertdialog", { name: title })
  await dialog.getByRole("button", { name: button, exact: true }).click()
  await expect(dialog).toHaveCount(0)
}

/** Dismisses the in-app confirmation dialog with Escape. */
export async function dismissConfirm(page: Page, title: string | RegExp) {
  const dialog = page.getByRole("alertdialog", { name: title })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole("button").first()).toBeFocused()
  await page.keyboard.press("Escape")
  await expect(dialog).toHaveCount(0)
}
