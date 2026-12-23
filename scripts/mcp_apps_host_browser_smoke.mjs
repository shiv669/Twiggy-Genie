import { chromium } from '../web/node_modules/@playwright/test/index.mjs';

const token = process.env.TWIGGY_TEST_BEARER;
if (!token) throw new Error('test bearer was not supplied');
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1000, height: 780 } });
  const mcpUrl = process.env.TWIGGY_MCP_URL;
  await page.route('**/api/servers', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify([mcpUrl]) }));
  page.on('console', message => console.log('browser-console:', message.type(), message.text()));
  page.on('pageerror', error => console.log('page-error:', error.message));
  page.on('frameattached', frame => frame.on('console', message => console.log('frame-console:', message.type(), message.text())));
  page.on('framenavigated', frame => console.log('frame-url:', frame.url()));
  page.on('requestfailed', request => console.log('request-failed:', request.url(), request.failure()?.errorText));
  page.on('dialog', dialog => dialog.accept(token));
  await page.goto('http://127.0.0.1:8080/?tool=view_cart&call=true', { waitUntil: 'domcontentloaded' });
  let frame;
  const until = Date.now() + 20000;
  while (!frame && Date.now() < until) {
    for (const candidate of page.frames()) {
      try {
        const content = await candidate.locator('body').innerText({ timeout: 500 });
        if (content.includes('Your cart')) { frame = candidate; break; }
      } catch {}
    }
    if (!frame) await page.waitForTimeout(250);
  }
  if (!frame) throw new Error('rendered cart resource was not found in host frames');
  const controls = frame.getByRole('button');
  if (await controls.count() < 3) throw new Error('interactive cart controls not rendered');
  const qtyButton = frame.getByRole('button', { name: /quantity to 2$/ }).first();
  await qtyButton.click();
  await frame.getByRole('button', { name: /quantity to 3$/ }).waitFor({ timeout: 10000 });
  await page.screenshot({ path: 'results/mcp-apps-cart-host.png', fullPage: true });
  const appText = await frame.locator('body').innerText();
  if (!appText.includes('Twiggy') && !appText.includes('Your cart')) throw new Error('app resource did not render');
  console.log(JSON.stringify({ host: 'official ext-apps basic-host', resource_rendered: true,
    interactive_controls: true, quantity_edit_applied: true, cart_content_visible: appText.includes('Total'),
    screenshot: 'results/mcp-apps-cart-host.png' }));
} finally {
  await browser.close();
}
