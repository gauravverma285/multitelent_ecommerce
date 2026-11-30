# Phase 6 report — Inventory and warehouses

Status date: 2026-11-30. Scope as planned in [phase-6-plan.md](phase-6-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **271 tests pass** on PostgreSQL 17 under RLS (15 new for Phase 6, including a real 8-thread race), coverage 93%; ruff clean; no missing migrations; strict OpenAPI export and generated client in sync |
| Web | Typecheck, ESLint, unit tests (36), production builds |
| End-to-end | **41/41 Playwright tests pass, twice in a row** (37 earlier + 4 new in `inventory.spec.ts`) |

## How overselling is prevented

1. **Every change is a ledger entry.** Each stock change writes one immutable `StockMovement`.
   The balance row (`StockLevel`) is updated in the same transaction. A DB trigger refuses any
   UPDATE or DELETE of movements, and `reconcile()` (asserted after every ledger test) proves
   that balance equals the sum of movements.
2. **Row locks in a fixed order.** Balance rows are locked with `SELECT … FOR UPDATE` in id order,
   and multi-item reservations are sorted by variant. Concurrent operations queue up instead of
   deadlocking.
3. **The database refuses bad states.** CHECK constraints refuse negative on-hand, reserved or
   damaged stock, and refuse reserving more than is on hand, even if application code were wrong.
4. **Proven under a real race.** Eight threads race for the last 3 units. Exactly 3 succeed, 5 are
   told "not enough stock", and the ledger still reconciles.

## Delivered

**Backend (`apps.inventory`)**
- **Locations.** Warehouses and stores, with an address, a single default, an active flag and a
  "fulfils online orders" flag. Locations with stock history cannot be deleted (deactivate them
  instead). A seller owner field is reserved for Phase 9.
- **Stock levels.** Per variant, location and batch: on hand, reserved, damaged and available,
  plus a combined total across locations.
- **Batches and expiry.** Batch tracking is set per variant and can only change before the variant
  has any stock. Reservations take the earliest-expiring batch first (FEFO). Expired batches are
  never sellable. A trigger ensures a batch belongs to the same variant as the stock it holds.
- **Operations.**
  - Adjustments with a reason. Stock reserved for orders can't be removed.
  - Marking stock damaged, and writing damaged stock off.
  - Stock counts, recorded as `SC-` documents with expected and counted quantities. A count
    below the reserved quantity is refused.
  - Transfers (`TR-`): draft → dispatched (stock leaves the source) → received, including partly.
    Cancelling an in-transit transfer returns whatever wasn't received to the source.
- **Suppliers.** Contact details, tax id, lead time, payment terms, currency, and a price list per
  product variant.
- **Purchase orders.**
  - `PO-` documents move from draft → ordered → partially received → received, or are cancelled.
  - Goods are received with goods-received notes (`GRN-`), with batch and expiry for tracked
    variants. Over-receiving is refused.
  - Each receipt updates the moving-average cost.
  - Document numbers are gap-free per store.
- **Reservations, ready for checkout in Phase 8.**
  - `reserve` holds stock with an expiry. `reserve_many` handles several items, all or nothing.
  - `commit` turns a hold into a sale and `release` frees it; both can safely be called twice.
  - A Celery beat job releases expired holds every minute.
- **Reports.**
  - Low stock uses per-location reorder rules first, otherwise the store-wide threshold, and
    suggests an order quantity. A daily email digest goes to staff who can view stock.
  - Valuation at moving-average cost, in total and per location.
  - Movement history with filters, and a streamed CSV export that neutralises spreadsheet formulas
    in text cells.
  - Barcode / SKU lookup.
- **Storefront.** Product and card availability is `in_stock`, `low_stock` or `out_of_stock`, from
  active online-fulfilment locations and excluding expired batches. A bundle is available as many
  times as its scarcest component allows. Exact quantities are shown only if the store turns that
  on.
- **Catalog integration.** Deleting products or variants that have stock history returns 409
  ("archive / deactivate instead") rather than a server error.

**Store admin, "Inventory".** Tabs (each shown only with its permission):
- **Stock:** search, location filter, low-stock filter, and scan-to-open.
- **Stock card:** totals, stock per location and batch, a change-stock form, batch tracking and
  reorder points, and recent movements.
- **Transfers, Counts, Purchase orders** (including receiving with batch and expiry), and
  **Suppliers** with a price list.
- **Locations**, including the inventory settings.
- **Reports:** valuation, low stock, movement history and CSV export.

## Security rules and their tests

| Rule | Tests |
| --- | --- |
| Tenant isolation: RLS on all 19 inventory tables | another store's variants and locations are refused or invisible; empty movement history |
| DB-level integrity | cross-tenant references, batch/variant mismatch, negative stock, over-reservation, ledger edits: all refused by the database |
| Permissions | a view-only role can read stock but not adjust it, see valuation, or create locations |
| No public leak | availability only; exact quantities hidden unless enabled; cost never public |
| CSV export | formula injection neutralised (`=HYPERLINK(...)` is exported as text) |

## Found and fixed during Phase 6

- **A race on first use of a new store.** The concurrency test caught it: the first concurrent
  checkouts tried to create the store's inventory settings row at the same time. That creation is
  now race-free (insert-if-missing).
- **The CSV export ran outside the request's tenant context.** The streamed body is produced after
  the view returns. The generator now re-enters the tenant context itself.
- **Admin forms could be reopened and immediately closed.** A form waited for every inventory query
  to refetch before closing, so a quick second click was undone. Refreshes now run in the
  background.
- **The "goods received" confirmation vanished.** It disappeared as the order switched to
  "received". It now shows at the order level.
- **A flaky Phase 5 test.** It asserted that `"300"` did not appear in a response containing random
  UUIDs, so it failed about 1% of the time. It now checks keys and the exact value.
- **End-to-end tests read public JSON through the browser** (`storeApi` helper). Node's resolver
  does not always resolve `*.localhost`.

## Known gaps

- Reservations exist as services with tests; the storefront checkout that calls them is Phase 8.
- Returns into stock (`return` movements) are wired to the ledger, but the returns workflow is
  Phase 8.
- Seller-owned locations are Phase 9.
- Stock counts are recorded in one step (no "count in progress" sheet that freezes stock).
- mypy is not part of the CI gate. Playwright in CI remains non-blocking.
