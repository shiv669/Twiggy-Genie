import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const evidence = path.resolve(process.cwd(), "..", "results", "genie-browser");

test("provider failure is visible and leaves the real cart empty", async ({ page }) => {
  test.skip(process.env.GENIE_BROWSER_PROVIDER_FAULT !== "1", "requires the isolated unavailable-model backend");
  await page.goto("/");
  await page.getByLabel("Your name").fill("Provider Fault Test");
  await page.getByLabel("City").fill("Bengaluru");
  await page.getByLabel("Diet").selectOption("veg");
  await page.getByLabel("Email").fill(`provider-${crypto.randomUUID()}@example.test`);
  await page.getByLabel("Password").fill("TwiggyTestPassword!2026");
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByRole("heading", { name: "What sounds good?" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("textbox", { name: "Message Genie" }).fill("Find a vegetarian dosa and add one to my cart.");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.locator(".error-banner")).toContainText("reach its food-finding service", { timeout: 45_000 });
  await expect(page.locator(".cart-item")).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Message Genie" })).toBeEnabled();
  await mkdir(evidence, { recursive: true });
  await page.screenshot({ path: path.join(evidence, "provider-failure.png"), fullPage: true });
  const state = await (await page.request.get("/api/genie/conversations")).json();
  const conversationId = state.items[0].id as string;
  const cart = await (await page.request.get(`/api/genie/conversations/${conversationId}/state`)).json();
  expect(cart.cart.items).toHaveLength(0);
  expect(cart.conversation.last_order).toBeNull();
});
