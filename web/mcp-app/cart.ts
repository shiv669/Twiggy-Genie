import { App, applyDocumentTheme, applyHostFonts, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

type CartLine = {
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price_rupees: number;
  line_total_rupees: number;
};

type Cart = {
  items: CartLine[];
  restaurant?: { name?: string } | null;
  grand_total_rupees?: number;
  revision?: number;
  estimated_delivery_minutes?: number;
};

const root = document.querySelector<HTMLElement>("#cart")!;
const app = new App({ name: "Twiggy Genie Cart", version: "1.0.0" });

function resultCart(result: unknown): Cart | null {
  const outer = result as { structuredContent?: { data?: unknown } };
  let value = outer?.structuredContent?.data as { data?: unknown } | Cart | undefined;
  if (value && "data" in value) value = value.data as Cart;
  return value && Array.isArray((value as Cart).items) ? value as Cart : null;
}

function money(value: number) {
  return `₹${value.toLocaleString("en-IN")}`;
}

function render(cart: Cart) {
  root.replaceChildren();
  const heading = document.createElement("h1");
  heading.textContent = "Your cart";
  root.append(heading);
  const venue = document.createElement("p");
  venue.textContent = cart.restaurant?.name || "Choose one restaurant for this order";
  root.append(venue);
  if (cart.items.length === 0) {
    const empty = document.createElement("p");
    empty.textContent = "Your cart is empty. Explore a menu to get started.";
    root.append(empty);
  }
  for (const line of cart.items) {
    const row = document.createElement("section");
    row.className = "line";
    const details = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = line.dish_name;
    const amount = document.createElement("p");
    amount.textContent = `${line.quantity} × ${money(line.unit_price_rupees)} · ${money(line.line_total_rupees)}`;
    details.append(name, amount);
    const controls = document.createElement("div");
    controls.className = "controls";
    const dec = document.createElement("button");
    dec.type = "button";
    dec.textContent = "−";
    dec.setAttribute("aria-label", `Set ${line.dish_name} quantity to ${Math.max(1, line.quantity - 1)}`);
    dec.disabled = line.quantity <= 1;
    dec.onclick = () => mutate({ action: "set", dish_id: line.dish_id, quantity: line.quantity - 1, expected_revision: cart.revision });
    const count = document.createElement("span");
    count.textContent = String(line.quantity);
    const inc = document.createElement("button");
    inc.type = "button";
    inc.textContent = "+";
    inc.setAttribute("aria-label", `Set ${line.dish_name} quantity to ${line.quantity + 1}`);
    inc.onclick = () => mutate({ action: "set", dish_id: line.dish_id, quantity: line.quantity + 1, expected_revision: cart.revision });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove";
    remove.textContent = "Remove";
    remove.onclick = () => mutate({ action: "remove", dish_id: line.dish_id, expected_revision: cart.revision });
    controls.append(dec, count, inc, remove);
    row.append(details, controls);
    root.append(row);
  }
  const total = document.createElement("p");
  total.className = "total";
  total.textContent = `Total ${money(cart.grand_total_rupees || 0)}`;
  root.append(total);
  const eta = document.createElement("p");
  eta.textContent = cart.estimated_delivery_minutes == null ? "Delivery estimate appears with available items." : `Estimated delivery · ${cart.estimated_delivery_minutes} min`;
  root.append(eta);
}

async function mutate(args: Record<string, unknown>) {
  const result = await app.callServerTool({ name: "add_to_cart", arguments: args });
  const cart = resultCart(result);
  if (cart) render(cart);
  else {
    const current = await app.callServerTool({ name: "view_cart", arguments: {} });
    const actual = resultCart(current);
    if (actual) render(actual);
  }
}

app.ontoolresult = (result) => {
  const cart = resultCart(result);
  if (cart) render(cart);
};
app.onhostcontextchanged = (context) => {
  if (context.theme) applyDocumentTheme(context.theme);
  if (context.styles?.variables) applyHostStyleVariables(context.styles.variables);
  if (context.styles?.css?.fonts) applyHostFonts(context.styles.css.fonts);
  if (context.safeAreaInsets) {
    const { top, right, bottom, left } = context.safeAreaInsets;
    document.body.style.padding = `${top}px ${right}px ${bottom}px ${left}px`;
  }
};
app.onerror = () => {
  root.textContent = "Cart details are temporarily unavailable. Reopen the cart to refresh.";
};
app.connect().catch(() => {
  root.textContent = "Open this cart from an MCP Apps compatible assistant.";
});
