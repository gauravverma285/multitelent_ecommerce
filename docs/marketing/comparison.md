# Product comparison

Module **Product comparison** (`comparison`), off by default. Turn it on in Settings → Modules.
There is nothing else to set up: the table is built from the product attributes you already
keep (Catalog → Attributes).

Shoppers pick up to 4 products and see them side by side, with the differences highlighted.

## On the website

- Product cards (category pages, search, collections, home page sections, wishlist, recently
  viewed) and the product page get a **Compare** box.
- The choice is kept in the shopper's browser, one list per store. No account is needed.
- A bar at the bottom of the page lists what is chosen ("Compare (2 of 4)"). Each product has
  a × to drop it. **Compare now** appears once two are chosen.
- Ticking a fifth product is refused with "You can compare up to 4 products. Remove one first."
- The compare page (`/compare?ids=…`) shows one column per product:
  - image, name, brand and an **Add to cart** button;
  - then rows for price, rating (published reviews only), stock, and every attribute that at
    least one of the products has.

  Rows whose values are not all the same are highlighted. **Show only differences** hides the
  rest. A product without a value shows "—".
- **Add to cart** appears only when the product can be bought without choices: one variant and
  no customization. Otherwise the button says **Choose options** and opens the product page.
- **Remove** takes a product out of the comparison. The page is not indexed by search engines.

## In the customer app

- Product tiles and the product page get a **Compare** chip. The choice is kept on the device.
- Once something is chosen, a compare icon with a count appears in the top bar.
- The compare screen shows the same rows and highlights. It scrolls sideways when the products do
  not fit.

## Which attributes are shown

- Only attributes marked as **specifications** are shown. Internal attributes (untick
  "Show in specifications") and image or file attributes never are.
- They come from each product's categories plus global attributes, so products from different
  categories can be compared. An attribute only one of them has still gets a row.
- Rows follow the store's attribute order (Catalog → Attributes), then the name.

## What shoppers can see

Only products a shopper could open anyway, by the same rule as category pages. Drafts,
hidden products and products of other stores are left out silently, and the page says when a
product is no longer available. At most 4 products are compared, and asking for more is refused.

API: `GET /api/v1/store/compare?ids=<id>,<id>` (public, 403 while the module is off).
