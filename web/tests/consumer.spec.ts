import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";

const evidence = path.resolve(process.cwd(), "..", "results", "genie-browser");

test("registration, constrained ordering, review, placement, reload and private sessions", async ({ browser, page }) => {
  await mkdir(evidence, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Food that fits/ })).toBeVisible();
  await page.screenshot({ path: path.join(evidence, "auth-desktop.png"), fullPage: true });

  const email = `genie-${crypto.randomUUID()}@example.test`;
  await page.getByLabel("Your name").fill("Mira Browser Test");
  await page.getByLabel("City").fill("Bengaluru");
  await page.getByLabel("Diet").selectOption("veg");
  await page.locator('input[name="allergens"][value="peanut"]').check();
  await page.getByLabel(/Usual spend/).fill("5000");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("TwiggyTestPassword!2026");
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByRole("heading", { name: "What sounds good?" })).toBeVisible({ timeout: 20_000 });
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
  const authCookie = (await page.context().cookies()).find((cookie) => cookie.name === "twiggy_session");
  expect(authCookie?.httpOnly).toBe(true);

  await page.screenshot({ path: path.join(evidence, "conversation-desktop.png"), fullPage: true });
  const composer = page.getByRole("textbox", { name: "Message Genie" });
  await composer.fill("Find a vegetarian dosa, no peanuts, under 600 rupees, and add one to my cart.");
  const submitted = page.waitForResponse((response) => response.url().includes("/api/genie/conversations/") && response.url().endsWith("/messages") && response.status() === 200);
  await page.getByRole("button", { name: "Send message" }).click();
  await submitted;
  await page.reload();
  await expect(page.locator(".cart-item").first()).toBeVisible({ timeout: 120_000 });
  await expect(page.locator(".review-box")).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: path.join(evidence, "review-desktop.png"), fullPage: true });
  const ownConversationId = ((await (await page.request.get("/api/genie/conversations")).json()).items[0].id) as string;
  const oldReview = (await (await page.request.get(`/api/genie/conversations/${ownConversationId}/review`)).json()).pending_review;
  const oldSnapshot = oldReview.preview;

  const selectedDish = await page.locator(".cart-item .dish-detail strong").first().innerText();
  expect(selectedDish.toLowerCase()).toContain("dosa");
  await page.locator(".cart-item").first().getByRole("button", { name: `Add ${selectedDish}` }).click();
  await expect(page.locator(".qty span").first()).toHaveText("2", { timeout: 20_000 });
  await expect(page.locator(".review-box")).toContainText("Cart changed");
  await page.screenshot({ path: path.join(evidence, "cart-updated-stale-review.png"), fullPage: true });
  const staleReply = await page.request.post(`/api/genie/conversations/${ownConversationId}/reviews/${oldReview.review_id}/confirm`, {
    headers: { origin: new URL(page.url()).origin },
    data: { cart_revision: oldSnapshot.cart_revision, total_rupees: oldSnapshot.grand_total_rupees },
  });
  expect(staleReply.status()).toBe(200);
  expect((await staleReply.json()).code).toBe("CART_CHANGED");
  await page.reload();
  await composer.fill("Make it three and raise my spending limit to 2,500 rupees.");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.locator(".qty span").first()).toHaveText("3", { timeout: 120_000 });
  await expect(page.locator(".review-box")).toBeVisible();
  const trackingResponse = page.waitForResponse((response) => /\/api\/genie\/orders\/[^/]+\/events$/.test(response.url()), { timeout: 20_000 });
  await page.getByRole("button", { name: "Confirm and place order" }).click();
  const tracking = await trackingResponse;
  expect(tracking.status()).toBe(200);
  await expect(page.locator(".order-box")).toBeVisible({ timeout: 25_000 });
  await expect(page.locator(".order-status")).toHaveText("PLACED");
  await expect(page.locator(".order-live.connected")).toBeVisible({ timeout: 15_000 });
  const ownOrderId = ((await (await page.request.get(`/api/genie/conversations/${ownConversationId}`)).json()).last_order.order_id) as string;
  const receipt = await (await page.request.get(`/api/genie/orders/${ownOrderId}`)).json();
  expect(receipt.items.length).toBeGreaterThan(0);
  await expect(page.locator(".order-box")).toContainText(receipt.items[0].dish_name);
  await page.screenshot({ path: path.join(evidence, "placed-desktop.png"), fullPage: true });

  await page.reload();
  await expect(page.locator(".order-box")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".order-status")).toHaveText("PLACED");
  await expect(page.locator(".order-live.connected")).toBeVisible({ timeout: 15_000 });
  await page.setViewportSize({ width: 360, height: 780 });
  await expect(page.getByRole("textbox", { name: "Message Genie" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Send message" })).toHaveText("Send");
  expect(await page.getByRole("button", { name: "Send message" }).evaluate((button) => button.getBoundingClientRect().width)).toBeGreaterThanOrEqual(48);
  await expect(page.locator(".cart-panel")).toBeHidden();
  await expect(page.locator(".mobile-cart-tab")).toBeVisible();
  const mobile = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, height: window.innerHeight, composer: document.querySelector(".composer")?.getBoundingClientRect().bottom }));
  expect(mobile.width).toBeLessThanOrEqual(360);
  expect(mobile.composer).toBeLessThanOrEqual(mobile.height);
  await expect(page.locator(".mobile-cart-tab")).toContainText(/Track order.*PLACED/);
  await page.screenshot({ path: path.join(evidence, "placed-mobile-360.png") });
  await page.locator(".mobile-cart-tab").click();
  await expect(page.locator(".cart-panel")).toBeVisible();
  await expect(page.locator(".cart-heading")).toBeInViewport();
  await page.screenshot({ path: path.join(evidence, "cart-mobile-360.png") });
  for (const width of [390, 768, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(width);
  }
  await page.getByRole("button", { name: "Cancel this order" }).click();
  await expect(page.locator(".order-status")).toHaveText("CANCELLED");

  const second = await browser.newPage();
  await second.goto("/");
  await second.getByLabel("Your name").fill("Ravi Separate");
  await second.getByLabel("City").fill("Bengaluru");
  await second.getByLabel("Diet").selectOption("veg");
  await second.getByLabel(/Usual spend/).fill("10000");
  await second.getByLabel("Email").fill(`other-${crypto.randomUUID()}@example.test`);
  await second.getByLabel("Password").fill("TwiggyTestPassword!2026");
  await second.getByRole("button", { name: "Create my account" }).click();
  await expect(second.getByRole("heading", { name: "What sounds good?" })).toBeVisible({ timeout: 20_000 });
  await expect(second.locator(".cart-item")).toHaveCount(0);
  await expect(second.locator(".empty-cart strong")).toBeVisible();
  expect((await second.request.get(`/api/genie/orders/${ownOrderId}`)).status()).toBe(404);
  const catalogueResponse = await second.request.get("/api/catalogue/search?city=Bengaluru&diet=veg");
  expect(catalogueResponse.ok()).toBeTruthy();
  const catalogue = await catalogueResponse.json();
  const names = new Map<string, number>();
  for (const item of catalogue.items as { dish: { name: string; price_rupees: number } }[]) names.set(item.dish.name, (names.get(item.dish.name) ?? 0) + 1);
  const costly = (catalogue.items as { dish: { name: string; price_rupees: number } }[])
    .find((item) => item.dish.price_rupees >= 251 && names.get(item.dish.name) === 1);
  expect(costly, "a unique available dish that can exceed Rs 2,000 at quantity nine").toBeTruthy();
  if (!costly) throw new Error("No unique high value dish is available for browser acceptance");
  const highComposer = second.getByRole("textbox", { name: "Message Genie" });
  await highComposer.fill(`Please add exactly nine servings of ${costly.dish.name} to my cart.`);
  await second.getByRole("button", { name: "Send message" }).click();
  await expect(second.locator(".review-box")).toBeVisible({ timeout: 120_000 });
  await second.screenshot({ path: path.join(evidence, "high-value-review.png"), fullPage: true });
  const highConversation = ((await (await second.request.get("/api/genie/conversations")).json()).items[0].id) as string;
  const pending = (await (await second.request.get(`/api/genie/conversations/${highConversation}/review`)).json()).pending_review;
  expect(pending.preview.grand_total_rupees).toBeGreaterThan(2000);
  await second.getByRole("button", { name: "Confirm and place order" }).click();
  await expect(second.getByText(/over .*2,000/)).toBeVisible();
  const additionalDecision = second.getByRole("button", { name: /Confirm .* order/ });
  await expect(additionalDecision).toBeEnabled();
  await second.screenshot({ path: path.join(evidence, "high-value-second-confirmation.png"), fullPage: true });
  expect((await (await second.request.get(`/api/genie/conversations/${highConversation}`)).json()).last_order).toBeNull();
  await additionalDecision.click();
  await expect(second.locator(".order-box")).toBeVisible({ timeout: 25_000 });
  await expect(second.locator(".order-status")).toHaveText("PLACED");
  expect((await (await second.request.get(`/api/genie/conversations/${highConversation}`)).json()).last_order.order_id).toBeTruthy();
  await second.close();
});
