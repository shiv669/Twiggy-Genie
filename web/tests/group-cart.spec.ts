import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";

async function register(page: import("@playwright/test").Page, name: string) {
  await page.goto("/");
  await page.getByLabel("Your name").fill(name);
  await page.getByLabel("City").fill("Bengaluru");
  await page.getByLabel("Diet").selectOption("veg");
  await page.locator('input[name="allergens"][value="peanut"]').check();
  await page.getByLabel(/Usual spend/).fill("1500");
  await page.getByLabel("Email").fill(`group-${crypto.randomUUID()}@example.test`);
  await page.getByLabel("Password").fill("TwiggyGroupTestPassword!2026");
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByRole("heading", { name: "What sounds good?" })).toBeVisible({ timeout: 20_000 });
}

test("two authenticated users share a cart and the owner explicitly checks out", async ({ browser, page }) => {
  const evidence = path.resolve(process.cwd(), "..", "results", "genie-browser");
  await mkdir(evidence, { recursive: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await register(page, "Asha Group Owner");
  await page.getByRole("button", { name: "Group order" }).click();
  const dialog = page.getByRole("dialog", { name: "Shared cart" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Create shared cart" }).click();
  await expect(dialog.getByText("Bengaluru shared cart")).toBeVisible();
  await expect(dialog.locator(".group-dialog-head")).toContainText("owner reviews and places");
  await dialog.getByRole("button", { name: "Invite someone" }).click();
  const inviteInput = dialog.getByLabel("Share this one-time invite code");
  await expect(inviteInput).toHaveValue(/.{32,}/);
  const invite = await inviteInput.inputValue();

  const other = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await register(other, "Dev Group Member");
  await other.getByRole("button", { name: "Group order" }).click();
  const memberDialog = other.getByRole("dialog", { name: "Shared cart" });
  await memberDialog.getByLabel("Join with an invite code").fill(invite);
  await memberDialog.getByRole("button", { name: "Join" }).click();
  await expect(memberDialog.getByText("Bengaluru shared cart")).toBeVisible();
  await memberDialog.getByRole("button", { name: "Find", exact: true }).click();
  const dishSelect = memberDialog.locator("select");
  await expect(dishSelect.locator("option")).toHaveCount(41, { timeout: 30_000 });
  await dishSelect.selectOption({ index: 1 });
  const selectedLabel = await dishSelect.locator("option:checked").textContent();
  await memberDialog.getByRole("button", { name: "Add to shared cart" }).click();
  await expect(memberDialog.locator(".group-items")).toContainText("added by Dev Group Member", { timeout: 15_000 });
  await expect(memberDialog).toContainText(selectedLabel?.split(" · ")[0] ?? "");
  await expect(memberDialog.getByRole("button", { name: "Review group order" })).toHaveCount(0);

  await page.reload();
  await page.getByRole("button", { name: "Group order" }).click();
  const ownerDialog = page.getByRole("dialog", { name: "Shared cart" });
  await ownerDialog.getByRole("button", { name: /Bengaluru.*Owner/ }).click();
  await expect(ownerDialog.locator(".group-items")).toContainText("added by Dev Group Member", { timeout: 15_000 });
  await expect(ownerDialog.locator(".group-summary")).toContainText("1 dishes");
  await ownerDialog.getByRole("button", { name: "Review group order" }).click();
  const review = ownerDialog.getByRole("region", { name: "Group order review" });
  await expect(review).toContainText("Review this group order");
  await expect(review).toContainText("Total");
  await expect(review.getByRole("button", { name: "Place group order" })).toBeVisible();
  await page.screenshot({ path: path.join(evidence, "group-review-mobile-390.png"), fullPage: true });
  await expect(ownerDialog).not.toContainText("Group order placed");
  await review.getByRole("button", { name: "Place group order" }).click();
  await expect(ownerDialog.getByText("Group order placed")).toBeVisible({ timeout: 15_000 });
  await expect(ownerDialog.locator(".group-busy")).toBeHidden();
  await expect(page.evaluate(() => document.documentElement.scrollWidth)).resolves.toBeLessThanOrEqual(390);
  await page.screenshot({ path: path.join(evidence, "group-cart-mobile-390.png"), fullPage: true });
  await other.close();
});
