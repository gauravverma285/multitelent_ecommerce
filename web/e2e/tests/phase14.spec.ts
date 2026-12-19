/**
 * Phase 14: marketing growth.
 *
 * Step 1: loyalty points. A fresh store on a plan with the Loyalty module sees "Loyalty points
 * are off" until the module is turned on, then sets 2 points per ₹100 and a 50-point first-order
 * bonus (the page explains what that means for a ₹1,000 order). A customer signs up, sees "Earn
 * 10 points" on a ₹500 product and in the cart, and pays cash on delivery. Once the store
 * delivers, the customer's account shows 60 pending points (10 + the bonus) and none to spend yet,
 * because the 7-day return window has not passed. The owner finds the customer in Marketing →
 * Loyalty points, sees the pending entries, and adds 25 points with a reason; the customer then
 * has 25 points to spend, with the reason in their history.
 *
 * Step 2: spending points. With 25 points the cart explains the 100-point minimum. After the
 * owner adds 275, the customer ticks "Use 250 points" (half of the ₹500 order is the most) in
 * the cart, still sees it ticked at checkout, pays the rest cash on delivery and keeps 50 points;
 * the order shows "Points (250)" to the customer and to the store.
 *
 * Step 3: gift cards. With the module on, the owner issues a ₹750 card to Meera with a message;
 * the code is shown once and emailed to her. The owner takes ₹50 off with a reason, and Meera's
 * balance page shows ₹700.00. Once the owner disables the card, the balance page says so.
 *
 * Step 4: selling and paying. The owner turns on selling gift cards online. Ishaan buys a ₹500
 * card for Kavya on the storefront (paid online, simulated) and the code reaches Kavya by email.
 * The code then pays for a whole ₹500 order at checkout ("Paid in full by gift card"); the order
 * shows the card to the customer and on the admin order page.
 *
 * Step 5: referrals. The owner turns on the Referrals module (the page explains the default
 * rewards) and asks to approve each reward. Ishaan's account shows a code and a link. A friend
 * opens the link: sign-up has the code filled in and says who invited them and what they get.
 * After verifying her email, the friend's cart takes 10% off by itself (her welcome coupon,
 * hers alone). The owner sees the referral waiting for the friend's first order, with the
 * coupon. (Rewarding the referrer needs the 7-day return window to pass: covered by the backend
 * tests.)
 *
 * Step 6: marketing audience. The owner turns on the Marketing audience module. Ishaan ticks
 * "Email me offers" at checkout, then turns offers off on his account page. The owner's
 * Audience page counts one "no", and the consent history shows both choices with where they
 * were made. The owner builds a segment "Buyers" (at least 1 order) and sees the live count
 * (Ishaan, not the friend who has not ordered) before saving it.
 *
 * Step 7: email campaigns. The store has no email server of its own yet, so Marketing → Email
 * campaigns lists what is missing. The owner creates a campaign, writes a subject and adds a
 * heading, a product and a button; the preview (rendered by the server) shows them, and a
 * "javascript:" link is refused on its field. A test send works through the platform sender
 * (said on the page) and arrives as "[Test] …"; "Send now" is refused until the store sends
 * from its own server. (Real sending, unsubscribe, tracking and attribution need an SMTP
 * server: covered by the backend tests.)
 *
 * Step 8: WhatsApp campaigns. The store has no WhatsApp account, so the Campaigns page says what
 * WhatsApp campaigns need. The owner creates a WhatsApp campaign: the page notes that Meta bills
 * each marketing message and limits how many one person receives; "Load approved templates"
 * explains that no WhatsApp account is chosen, and "Send now" is refused. No call reaches Meta.
 * (Templates, sending, Meta's limits and receipts are covered by the backend tests with Meta's
 * documented responses.)
 *
 * Step 9: product comparison. With the module on, a shopper ticks "Compare" on two mugs' product
 * pages; the bar at the bottom counts them and links to the comparison. The table shows both
 * side by side and highlights the Material row (clay vs steel) but not the price they share.
 * "Show only differences" hides the shared rows; removing one mug leaves nothing to highlight.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor, storeUrl, uniqueEmail } from "./env";

const GIFT_CODE = /\b[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}\b/;

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const slug = `grow14${run}`;
const ownerEmail = `p14-owner+${run}@example.com`;
const OWNER_PASSWORD = "E2e-Owner-Pass-2026";
const buyerEmail = uniqueEmail("points");
const productName = `Terracotta Pot ${run}`;
const productSlug = `pot-${run}`;

async function api(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const r = await fetch(path, {
        method,
        credentials: "same-origin",
        headers: { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf) },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const text = await r.text();
      if (!r.ok) throw new Error(`${method} ${path} -> ${r.status}: ${text}`);
      return text ? JSON.parse(text) : null;
    },
    { method, path, body },
  );
}

async function ownerSignIn(page: Page) {
  await page.goto(adminUrl(slug, "/login"));
  await page.getByLabel("Email").fill(ownerEmail);
  await page.getByLabel("Password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Orders" })).toBeVisible();
}

test("platform: a store on a plan with loyalty points and gift cards", async ({ page }) => {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await api(page, "POST", "/api/v1/platform/plans", { code: `p14-plan-${run}`, name: `Growth 14 ${run}`, price_minor: 0, trial_days: 0, modules: ["loyalty", "gift_cards", "referrals", "campaigns", "comparison"] });
  await api(page, "POST", "/api/v1/platform/tenants", { slug, name: `Grow ${run}`, owner_email: ownerEmail, plan_code: `p14-plan-${run}` });
  const link = await latestLinkFor(ownerEmail);
  await page.goto(adminUrl(slug, `/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(OWNER_PASSWORD);
  await page.getByLabel("Confirm password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();
});

test("owner turns loyalty on and sets the rules", async ({ page }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/loyalty"));
  await expect(page.getByText("Loyalty points are off for this store.")).toBeVisible();
  await api(page, "PATCH", "/api/v1/admin/modules/loyalty", { enabled: true });
  await page.reload();
  const rules = page.getByRole("form", { name: "Loyalty rules" });
  await expect(rules.getByLabel("Points per ₹100")).toHaveValue("1.00");
  await rules.getByLabel("Points per ₹100").fill("2");
  await rules.getByLabel("First order bonus").fill("50");
  await expect(rules.getByText("A ₹1,000 order earns 20 points, worth ₹20 later (2% back).")).toBeVisible();
  await rules.getByRole("button", { name: "Save rules" }).click();
  await expect(page.getByText("Loyalty rules saved.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Loyalty points" })).toHaveAttribute("aria-current", "page");

  // A product to sell, cash on delivery, free shipping, and a 7-day return window.
  const p = await api(page, "POST", "/api/v1/admin/catalog/products", {
    name: productName, slug: productSlug, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku: `POT-${run}`, price: "500" }],
  });
  const loc = await api(page, "POST", "/api/v1/admin/inventory/locations", { name: `Store ${run}` });
  await api(page, "POST", "/api/v1/admin/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 5, reason: "found" });
  await api(page, "PATCH", "/api/v1/admin/settings/checkout", { shipping_fee: "0", free_shipping_threshold: null, return_window_days: 7 });
  await api(page, "PATCH", "/api/v1/admin/settings/payments", { cod_enabled: true, cod_max_amount: null });
});

test("a customer earns pending points on a delivered order", async ({ page, browser }) => {
  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/register"));
  await shop.getByLabel("First name").fill("Ishaan");
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Create account" }).click();
  await expect(shop.getByText(`We sent a verification link to ${buyerEmail}`)).toBeVisible();

  await shop.goto(storeUrl(slug, `/p/${productSlug}`));
  await expect(shop.getByTestId("earn-points")).toHaveText("Earn 10 points once delivered");
  await shop.getByRole("button", { name: "Add to cart" }).click();
  await expect(shop.getByText("Added to your cart.")).toBeVisible();
  await shop.goto(storeUrl(slug, "/cart"));
  await expect(shop.getByTestId("earn-points")).toHaveText("Earn 10 points once delivered");
  await shop.goto(storeUrl(slug, "/checkout"));
  await shop.getByLabel("Full name").fill("Ishaan Mehta");
  await shop.getByLabel("Mobile number").fill("9123456781");
  await shop.getByLabel("House / flat, street").fill("3 Lake View");
  await shop.getByLabel("City").fill("Pune");
  await shop.getByLabel("State").selectOption("Maharashtra");
  await shop.getByLabel("PIN code").fill("411001");
  await shop.getByRole("radio", { name: /Cash on delivery/ }).check();
  await shop.getByRole("button", { name: "Place order" }).click();
  await expect(shop.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  const number = (await shop.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();

  // The store packs, ships and delivers.
  await ownerSignIn(page);
  const list = await api(page, "GET", `/api/v1/admin/orders?q=${encodeURIComponent(number)}`);
  const id = list.results.find((o: { number: string }) => o.number === number).id;
  await api(page, "POST", `/api/v1/admin/orders/${id}/status`, { status: "packed" });
  const shipped = await api(page, "POST", `/api/v1/admin/orders/${id}/shipments`, { carrier: "Hand delivery" });
  for (const s of shipped.shipments) {
    await api(page, "PATCH", `/api/v1/admin/orders/${id}/shipments/${s.id}`, { status: "delivered" });
  }

  await shop.goto(storeUrl(slug, "/account"));
  await expect(shop.getByTestId("points-pending")).toHaveText("60");
  await expect(shop.getByTestId("points-balance")).toHaveText("0");
  await expect(shop.getByText("Pending points become yours once the return period for the order has passed.")).toBeVisible();
  const history = shop.getByRole("list", { name: "Points history" });
  await expect(history.getByText(`First order bonus (${number})`)).toBeVisible();
  await expect(history.getByText(`Order ${number}`)).toBeVisible();
  await shop.context().close();
});

test("the owner sees the customer's points and adds some", async ({ page, browser }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/loyalty"));
  await expect(page.getByText("0 points to spend · 60 pending")).toBeVisible();
  await page.getByLabel("Find a customer").fill(buyerEmail);
  await page.getByRole("button", { name: "Find" }).click();
  await page.getByRole("list", { name: "Search results" }).getByRole("button", { name: /Ishaan/ }).click();
  await expect(page.getByLabel("Points summary")).toContainText("Pending60");
  const history = page.getByRole("table", { name: "Points history" });
  await expect(history.getByText("First order bonus", { exact: false })).toBeVisible();
  await expect(history.getByText("Pending").first()).toBeVisible();

  const adjust = page.getByRole("form", { name: "Adjust points" });
  await adjust.getByLabel("Points").fill("-5");
  await adjust.getByLabel("Reason (shown to the customer)").fill("Too many");
  await adjust.getByRole("button", { name: "Adjust points" }).click();
  await expect(adjust.getByText("The customer has only 0 points.")).toBeVisible();
  await adjust.getByLabel("Points").fill("25");
  await adjust.getByLabel("Reason (shown to the customer)").fill("Thanks for your patience");
  await adjust.getByRole("button", { name: "Adjust points" }).click();
  await expect(adjust.getByText("Added 25 points.")).toBeVisible();
  await expect(history.getByText("Thanks for your patience")).toBeVisible();

  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/login?next=/account"));
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await expect(shop.getByTestId("points-balance")).toHaveText("25");
  await expect(shop.getByRole("list", { name: "Points history" }).getByText("Thanks for your patience")).toBeVisible();
  await shop.context().close();
});

test("the customer spends points at checkout", async ({ page, browser }) => {
  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/login?next=/cart"));
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await shop.goto(storeUrl(slug, `/p/${productSlug}`));
  await shop.getByRole("button", { name: "Add to cart" }).click();
  await expect(shop.getByText("Added to your cart.")).toBeVisible();

  // 25 points is below the store's minimum of 100.
  await shop.goto(storeUrl(slug, "/cart"));
  await expect(shop.getByTestId("points-problem")).toHaveText("You have 25 points. You can use points once you have 100.");

  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/loyalty"));
  await page.getByLabel("Find a customer").fill(buyerEmail);
  await page.getByRole("button", { name: "Find" }).click();
  await page.getByRole("list", { name: "Search results" }).getByRole("button", { name: /Ishaan/ }).click();
  const adjust = page.getByRole("form", { name: "Adjust points" });
  await adjust.getByLabel("Points").fill("275");
  await adjust.getByLabel("Reason (shown to the customer)").fill("Festival gift");
  await adjust.getByRole("button", { name: "Adjust points" }).click();
  await expect(adjust.getByText("Added 275 points.")).toBeVisible();

  // 300 points, but at most half of a ₹500 order: 250 points.
  await shop.reload();
  const choice = shop.getByRole("checkbox", { name: /Use 250 points/ });
  await expect(choice).not.toBeChecked();
  await choice.click();
  await expect(choice).toBeChecked();
  await expect(shop.getByTestId("points-discount")).toContainText("250.00");

  await shop.goto(storeUrl(slug, "/checkout"));
  await expect(shop.getByRole("checkbox", { name: /Use 250 points/ })).toBeChecked();
  await expect(shop.getByTestId("points-discount")).toContainText("250.00");
  await expect(shop.getByRole("radio", { name: /Ishaan Mehta/ })).toBeChecked(); // the saved address
  await shop.getByRole("radio", { name: /Cash on delivery/ }).check();
  await shop.getByRole("button", { name: "Place order" }).click();
  await expect(shop.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(shop.getByText("Points (250)")).toBeVisible();
  const number = (await shop.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();

  await shop.goto(storeUrl(slug, "/account"));
  await expect(shop.getByTestId("points-balance")).toHaveText("50");

  // The store sees the points on the order.
  const list = await api(page, "GET", `/api/v1/admin/orders?q=${encodeURIComponent(number)}`);
  const id = list.results.find((o: { number: string }) => o.number === number).id;
  await page.goto(adminUrl(slug, `/orders/${id}`));
  await expect(page.getByTestId("order-points")).toContainText("250.00");
  await shop.context().close();
});

test("the owner issues a gift card and the recipient checks it", async ({ page, browser }) => {
  const meera = uniqueEmail("gift");
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/gift-cards"));
  await expect(page.getByText("Gift cards are off for this store.")).toBeVisible();
  await api(page, "PATCH", "/api/v1/admin/modules/gift_cards", { enabled: true });
  await page.reload();
  await expect(page.getByRole("link", { name: "Gift cards" })).toHaveAttribute("aria-current", "page");

  const form = page.getByRole("form", { name: "Issue a gift card" });
  await form.getByLabel("Amount (₹)").fill("750");
  await form.getByLabel("Recipient name").fill("Meera");
  await form.getByLabel("Recipient email").fill(meera);
  await form.getByLabel("From").fill("Ishaan");
  await form.getByLabel("Message").fill("Happy Diwali!");
  await form.getByRole("button", { name: "Issue gift card" }).click();
  const issued = page.getByRole("status", { name: "New gift card" });
  await expect(issued).toContainText("₹750.00 gift card created");
  await expect(issued).toContainText(`It has been emailed to ${meera}.`);
  const code = (await page.getByTestId("gift-card-code").textContent())!.trim();
  expect(code).toMatch(GIFT_CODE);
  // The email carries the same code.
  expect(await latestLinkFor(meera, 15_000, GIFT_CODE)).toBe(code);

  // The card is selected; the owner takes ₹50 off with a reason.
  const summary = page.getByLabel("Card summary");
  await expect(summary).toContainText("₹750.00");
  const adjust = page.getByRole("form", { name: "Adjust balance" });
  await adjust.getByLabel("Amount (₹)").fill("-50");
  await adjust.getByLabel("Reason").fill("Wrong amount");
  await adjust.getByRole("button", { name: "Adjust balance" }).click();
  await expect(page.getByText("Removed ₹50.00.")).toBeVisible();
  await expect(page.getByRole("table", { name: "Card history" }).getByText("Wrong amount")).toBeVisible();
  await expect(page.getByRole("table", { name: "Gift cards" })).toContainText(`•••• ${code.slice(-4)}`);
  await expect(page.getByRole("table", { name: "Gift cards" })).not.toContainText(code);

  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/gift-cards/balance"));
  await shop.getByLabel("Gift card code").fill(code.toLowerCase().replaceAll("-", " "));
  await shop.getByRole("button", { name: "Check balance" }).click();
  await expect(shop.getByTestId("gift-card-balance")).toHaveText("₹700.00");
  await expect(shop.getByRole("status", { name: "Gift card" })).toContainText(`Card ending ${code.slice(-4)}`);

  await page.getByRole("button", { name: "Disable card" }).click();
  await expect(page.getByText("Card disabled.", { exact: false })).toBeVisible();
  await shop.getByRole("button", { name: "Check balance" }).click();
  await expect(shop.getByText("This gift card has been disabled by the store.")).toBeVisible();
  await shop.context().close();
});

test("a customer buys a gift card and its code pays for an order", async ({ page, browser }) => {
  const kavya = uniqueEmail("kavya");
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/gift-cards"));
  const rules = page.getByRole("form", { name: "Gift card rules" });
  await rules.getByLabel("Sell gift cards on the storefront", { exact: false }).check();
  await rules.getByRole("button", { name: "Save rules" }).click();
  await expect(rules.getByText("Gift card rules saved.")).toBeVisible();

  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/login?next=/gift-cards"));
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await expect(shop.getByRole("heading", { name: "Gift cards" })).toBeVisible();
  const buy = shop.getByRole("form", { name: "Buy a gift card" });
  await buy.getByText("₹500.00").click();
  await buy.getByLabel("Recipient's name").fill("Kavya");
  await buy.getByLabel("Recipient's email").fill(kavya);
  await buy.getByLabel("Message (optional)").fill("For your new home");
  await buy.getByRole("button", { name: "Pay ₹500.00" }).click();
  await expect(shop.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  const code = await latestLinkFor(kavya, 15_000, GIFT_CODE);

  // The code pays for a whole ₹500 order.
  await shop.goto(storeUrl(slug, `/p/${productSlug}`));
  await shop.getByRole("button", { name: "Add to cart" }).click();
  await expect(shop.getByText("Added to your cart.")).toBeVisible();
  await shop.goto(storeUrl(slug, "/checkout"));
  await shop.getByLabel("Gift card code").fill(code);
  await shop.getByRole("button", { name: "Apply" }).click();
  await expect(shop.getByTestId("gift-card-applied")).toHaveText("−₹500.00");
  await expect(shop.getByTestId("amount-due")).toHaveText("₹0.00");
  await expect(shop.getByTestId("paid-by-gift-card")).toHaveText("Paid in full by gift card.");
  await shop.getByRole("button", { name: "Place order" }).click();
  await expect(shop.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(shop.getByTestId("order-gift-card")).toContainText(`•••• ${code.slice(-4)}`);
  const number = (await shop.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();
  await shop.context().close();

  const list = await api(page, "GET", `/api/v1/admin/orders?q=${encodeURIComponent(number)}`);
  const id = list.results.find((o: { number: string }) => o.number === number).id;
  await page.goto(adminUrl(slug, `/orders/${id}`));
  await expect(page.getByTestId("order-gift-card")).toContainText(`Gift card •••• ${code.slice(-4)}`);
});

test("a friend joins with a referral link and gets a welcome coupon", async ({ page, browser }) => {
  const friendEmail = uniqueEmail("friend");
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/referrals"));
  await expect(page.getByText("Referrals are off for this store.")).toBeVisible();
  await api(page, "PATCH", "/api/v1/admin/modules/referrals", { enabled: true });
  await page.reload();
  const rules = page.getByRole("form", { name: "Referral rules" });
  await expect(rules.getByTestId("referral-explain")).toHaveText(
    "An invited friend gets 10% off their first order of ₹500 or more. The customer who invited them gets ₹100 off once that friend's first order (at least ₹500 of items) has passed the return window. At most 10 rewards a month per customer.",
  );
  await rules.getByLabel("Staff approve each reward before it is given").click();
  await expect(rules.getByLabel("Staff approve each reward before it is given")).toBeChecked();
  await expect(rules.getByTestId("referral-explain")).toContainText("after staff approve it");
  await rules.getByRole("button", { name: "Save rules" }).click();
  await expect(rules.getByText("Referral rules saved.")).toBeVisible();

  // Ishaan's code and link.
  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/login?next=/account"));
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await expect(shop.getByRole("heading", { name: "Invite friends" })).toBeVisible();
  const code = (await shop.getByTestId("referral-code").textContent())!.trim();
  expect(code).toMatch(/^[A-HJKMNP-Z2-9]{8}$/);
  await expect(shop.getByTestId("referral-link")).toHaveText(storeUrl(slug, `/r/${code}`));
  await expect(shop.getByText("No friends have joined with your link yet.")).toBeVisible();

  // The friend opens the link and signs up.
  const friend = await (await browser.newContext()).newPage();
  await friend.goto(storeUrl(slug, `/r/${code}`));
  await expect(friend).toHaveURL(new RegExp(`/register\\?ref=${code}$`));
  await expect(friend.getByTestId("referral-code-input")).toHaveValue(code);
  await expect(friend.getByText("Invited by Ishaan. You get 10% off your first order of ₹500 or more once you verify your email.")).toBeVisible();
  await friend.getByLabel("First name").fill("Nisha");
  await friend.getByLabel("Email").fill(friendEmail);
  await friend.getByLabel("Password").fill(PASSWORD);
  await friend.getByRole("button", { name: "Create account" }).click();
  await expect(friend.getByText(`We sent a verification link to ${friendEmail}`)).toBeVisible();
  const link = new URL(await latestLinkFor(friendEmail));
  await friend.goto(storeUrl(slug, `${link.pathname}${link.search}`));
  await expect(friend.getByText("Your email is verified.")).toBeVisible();

  // Her welcome coupon applies by itself.
  await friend.goto(storeUrl(slug, `/p/${productSlug}`));
  await friend.getByRole("button", { name: "Add to cart" }).click();
  await expect(friend.getByText("Added to your cart.")).toBeVisible();
  await friend.goto(storeUrl(slug, "/cart"));
  await expect(friend.getByTestId("cart-discount")).toHaveText("−₹50.00");
  await friend.context().close();

  await shop.reload();
  const invited = shop.getByRole("list", { name: "Friends you invited" });
  await expect(invited.getByText("Nisha")).toBeVisible();
  await expect(invited.getByText("Signed up, waiting for their first order")).toBeVisible();
  await shop.context().close();

  await page.reload();
  const row = page.getByTestId(`referral-${friendEmail}`);
  await expect(row).toContainText("Waiting for the first order");
  await expect(row).toContainText(/Friend: coupon REF[A-HJKMNP-Z2-9]{8}/);
  await expect(page.getByRole("list", { name: "Top referrers" })).toContainText(buyerEmail);
});

test("consent to offers is recorded and segments count customers", async ({ page, browser }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/audience"));
  await expect(page.getByText("The marketing audience is off for this store.")).toBeVisible();
  await api(page, "PATCH", "/api/v1/admin/modules/campaigns", { enabled: true });
  const found = await api(page, "GET", `/api/v1/admin/catalog/products?q=${encodeURIComponent(productName)}`);
  const p = await api(page, "GET", `/api/v1/admin/catalog/products/${found.results[0].id}`);
  const locs = await api(page, "GET", "/api/v1/admin/inventory/locations");
  const loc = (locs.results ?? locs)[0];
  await api(page, "POST", "/api/v1/admin/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 2, reason: "found" });

  // Ishaan ticks "Email me offers" at checkout, then turns offers off on his account page.
  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, "/login?next=/account"));
  await shop.getByLabel("Email").fill(buyerEmail);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Sign in" }).click();
  await expect(shop.getByRole("heading", { name: "Offers" })).toBeVisible();
  await expect(shop.getByLabel(/Email me offers/)).not.toBeChecked();
  await shop.goto(storeUrl(slug, `/p/${productSlug}`));
  await shop.getByRole("button", { name: "Add to cart" }).click();
  await expect(shop.getByText("Added to your cart.")).toBeVisible();
  await shop.goto(storeUrl(slug, "/checkout"));
  const offers = shop.getByLabel("Email me offers and news. You can unsubscribe from any email.");
  await expect(offers).not.toBeChecked();
  await offers.click();
  await expect(offers).toBeChecked();
  await shop.getByRole("radio", { name: /Cash on delivery/ }).check();
  await shop.getByRole("button", { name: "Place order" }).click();
  await expect(shop.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await shop.goto(storeUrl(slug, "/account"));
  const box = shop.getByLabel(/Email me offers/);
  await expect(box).toBeChecked();
  await box.click();
  await expect(box).not.toBeChecked();
  await shop.reload();
  await expect(shop.getByLabel(/Email me offers/)).not.toBeChecked();
  await shop.context().close();

  // The owner sees the count and the history.
  await page.reload();
  await expect(page.getByTestId("email-opted-out")).toHaveText("1");
  await expect(page.getByTestId("email-opted-in")).toHaveText("0");
  await page.getByLabel("Find an email or phone").fill(buyerEmail);
  await page.getByRole("button", { name: "Find" }).click();
  const history = page.getByRole("table", { name: "Consent history" });
  await expect(history.getByRole("row")).toHaveCount(3);
  await expect(history.getByRole("row").nth(1)).toContainText("No");
  await expect(history.getByRole("row").nth(1)).toContainText("Account page");
  await expect(history.getByRole("row").nth(2)).toContainText("Yes");
  await expect(history.getByRole("row").nth(2)).toContainText("Checkout");
  await expect(page.getByRole("link", { name: "Download email opt-ins (CSV)" })).toBeVisible();

  // A segment with a live count.
  await page.getByRole("button", { name: "New segment" }).click();
  const seg = page.getByRole("form", { name: "Segment" });
  await seg.getByLabel("Name").fill("Buyers");
  await expect(seg.getByTestId("segment-count")).toContainText("2 customers match");
  await seg.getByLabel("Add a rule").selectOption("orders_count");
  await expect(seg.getByTestId("rule-0")).toContainText("At least 1 order");
  await expect(seg.getByTestId("segment-count")).toContainText("1 customer matches");
  await expect(seg.getByTestId("segment-sample")).toHaveText(buyerEmail);
  await seg.getByRole("button", { name: "Save segment" }).click();
  const segments = page.getByRole("list", { name: "Segments" });
  await expect(segments).toContainText("Buyers");
  await expect(segments).toContainText("At least 1 order");
});

test("an email campaign is written, previewed and tested, but not sent without the store's server", async ({ page }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/campaigns"));
  await expect(page.getByRole("link", { name: "Campaigns", exact: true })).toHaveAttribute("aria-current", "page");
  const gate = page.getByTestId("campaigns-not-ready");
  await expect(gate).toContainText("Set up the store's own email server");
  await expect(gate).toContainText("postal address");

  await page.getByLabel("New campaign").fill(`Spring ${run}`);
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { name: `Spring ${run}` })).toBeVisible();
  await expect(page.getByTestId("campaign-status")).toHaveText("Draft");
  await page.getByLabel("Subject").fill(`New pots ${run}`);
  await page.getByLabel("Preview text").fill("Fresh from the kiln");
  await page.getByLabel("Add a block").selectOption("heading");
  await page.getByLabel("Heading", { exact: true }).fill("Spring is here");
  await page.getByLabel("Add a block").selectOption("products");
  await page.getByLabel("Find a product").fill(productName);
  await page.getByRole("button", { name: `+ ${productName}` }).click();
  await page.getByLabel("Add a block").selectOption("button");
  await page.getByLabel("Link", { exact: true }).fill("javascript:alert(1)");
  await expect(page.getByText("Use an address starting with https:// or /.")).toBeVisible();
  await page.getByLabel("Link", { exact: true }).fill("/c/pots");

  const preview = page.frameLocator('iframe[title="Email preview"]');
  await expect(preview.getByRole("heading", { name: "Spring is here" })).toBeVisible();
  await expect(preview.getByText(productName)).toBeVisible();
  await expect(preview.getByRole("link", { name: "Shop now" })).toBeVisible();
  await expect(preview.getByText("You are getting this email because you agreed to receive offers")).toBeVisible();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();

  await page.getByRole("button", { name: "Send me a test" }).click();
  await expect(page.getByTestId("test-sent")).toContainText(`Test sent to ${ownerEmail}`);
  await expect(page.getByTestId("test-sent")).toContainText("through the platform");
  const subject = await latestLinkFor(ownerEmail, 15_000, new RegExp(`Subject: \\[Test\\] New pots ${run}`));
  expect(subject).toContain("[Test]");

  await page.getByRole("button", { name: "Send now" }).click();
  await page.getByRole("button", { name: "Yes, send" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "own email server" })).toBeVisible();
  await expect(page.getByTestId("campaign-status")).toHaveText("Draft");

  await page.getByRole("link", { name: "All campaigns" }).click();
  const row = page.getByRole("table", { name: "Campaigns" }).getByRole("row", { name: new RegExp(`Spring ${run}`) });
  await expect(row).toContainText("Draft");
  await expect(row).toContainText(`New pots ${run}`);
});

test("a WhatsApp campaign explains what it needs and is not sent without an account", async ({ page }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketing/campaigns"));
  await expect(page.getByTestId("whatsapp-not-ready")).toContainText("Turn on the WhatsApp module");
  await page.getByLabel("New campaign").fill(`Monsoon ${run}`);
  await page.getByLabel("Channel").selectOption("whatsapp");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { name: `Monsoon ${run}` })).toBeVisible();
  await expect(page.getByTestId("whatsapp-cost")).toContainText("Meta bills your WhatsApp Business account for each marketing message");
  await expect(page.getByText("Agreeing to order updates on WhatsApp does not count.")).toBeVisible();
  await expect(page.getByText("0 customers would get it now.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send me a test" })).toHaveCount(0);

  await page.getByRole("button", { name: "Load approved templates" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Choose the WhatsApp account first." })).toBeVisible();

  await page.getByRole("button", { name: "Send now" }).click();
  await page.getByRole("button", { name: "Yes, send" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Turn on the WhatsApp module" })).toBeVisible();
  await expect(page.getByTestId("campaign-status")).toHaveText("Draft");

  await page.getByRole("link", { name: "All campaigns" }).click();
  const row = page.getByRole("table", { name: "Campaigns" }).getByRole("row", { name: new RegExp(`Monsoon ${run}`) });
  await expect(row).toContainText("WhatsApp");
  await expect(row).toContainText("Draft");
});

test("a shopper compares two products side by side", async ({ page, browser }) => {
  await ownerSignIn(page);
  await api(page, "PATCH", "/api/v1/admin/modules/comparison", { enabled: true });
  const material = await api(page, "POST", "/api/v1/admin/catalog/attributes", { name: "Material", type: "text", is_global: true });
  const loc = await api(page, "POST", "/api/v1/admin/inventory/locations", { name: `Shelf ${run}` });
  const mugs = [["Clay", "Clay"], ["Steel", "Steel"]] as const;
  for (const [name, value] of mugs) {
    const p = await api(page, "POST", "/api/v1/admin/catalog/products", {
      name: `${name} Mug ${run}`, slug: `${name.toLowerCase()}-mug-${run}`, type: "simple", fulfilment: "physical", status: "active",
      attributes: { [material.code]: value },
      variants: [{ sku: `${name.toUpperCase()}-MUG-${run}`, price: "300" }],
    });
    await api(page, "POST", "/api/v1/admin/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 3, reason: "found" });
  }

  const shop = await (await browser.newContext()).newPage();
  await shop.goto(storeUrl(slug, `/p/clay-mug-${run}`));
  await shop.getByRole("checkbox", { name: `Compare Clay Mug ${run}` }).check();
  const bar = shop.getByRole("complementary", { name: "Compare products" });
  await expect(bar).toContainText("Compare (1 of 4)");
  await expect(bar.getByRole("link", { name: "Compare now" })).toHaveCount(0);
  await shop.goto(storeUrl(slug, `/p/steel-mug-${run}`));
  await shop.getByRole("checkbox", { name: `Compare Steel Mug ${run}` }).check();
  await expect(bar).toContainText("Compare (2 of 4)");
  await bar.getByRole("link", { name: "Compare now" }).click();

  await expect(shop).toHaveURL(/\/compare\?ids=/);
  const table = shop.getByRole("table", { name: "Product comparison" });
  await expect(table).toContainText(`Clay Mug ${run}`);
  await expect(table).toContainText(`Steel Mug ${run}`);
  const materialRow = table.getByRole("row", { name: /^Material/ });
  await expect(materialRow).toHaveAttribute("data-differs", "true");
  await expect(materialRow).toContainText("Clay");
  await expect(materialRow).toContainText("Steel");
  const priceRow = table.getByRole("row", { name: /^Price/ });
  await expect(priceRow).not.toHaveAttribute("data-differs", "true");
  await expect(table.getByRole("button", { name: "Add to cart" })).toHaveCount(2);

  await shop.getByLabel("Show only differences").check();
  await expect(priceRow).toHaveCount(0);
  await expect(materialRow).toBeVisible();
  await shop.getByLabel("Show only differences").uncheck();

  await table.getByRole("button", { name: "Remove" }).last().click();
  await expect(table).not.toContainText(`Steel Mug ${run}`);
  await expect(materialRow).not.toHaveAttribute("data-differs", "true");
});
