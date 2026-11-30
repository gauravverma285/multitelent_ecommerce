# Phase 6 plan — Inventory and warehouses

Status: complete (2026-11-30). See [phase-6-report.md](phase-6-report.md). Decided autonomously per owner instruction.
Source: master prompt §9 "Inventory Management": "Use transaction-safe stock operations. Prevent
overselling during concurrent orders."

## Principles

- **The stock ledger is the source of truth.** Every change is an immutable `StockMovement` row
  (receipt, adjustment, transfer out/in, damage, reservation, release, sale, return). Balances
  (`StockLevel`) are a materialised sum that is updated in the same transaction. A
  reconciliation check proves balance = sum(movements).
- **Concurrency.**
  - Every stock operation locks the affected `StockLevel` rows with `SELECT … FOR UPDATE`, always
    in a deterministic order (by id) so two operations cannot deadlock.
  - A DB CHECK constraint prevents on-hand stock from going negative, and prevents reserved stock
    from exceeding on-hand stock.
  - Overselling is impossible even if application code is wrong. A concurrency test drives
    parallel reservations against one unit.
- **Reservations, not deductions, at checkout.** Phase 8 checkout will call `reserve()`, which
  holds stock with an expiry, then `commit()` or `release()`. Phase 6 ships these as services with
  tests, plus a Celery task that releases expired reservations.
- Tenant isolation follows Phase 5: RLS on every table, plus triggers that reject cross-tenant
  references.

## Scope

| Area | Scope |
| --- | --- |
| Locations | Warehouses and stores are both "locations" (type: warehouse, store, or seller location in Phase 9). Each has a code, address, active flag, a default location, and a flag for whether it fulfils online orders. |
| Stock levels | Per variant per location: on hand, reserved, available (on hand − reserved), damaged (kept apart from sellable stock), reorder point and reorder quantity. Central view: totals across locations. |
| Batches & expiry | Optional per variant ("track batches"). Batch number, manufacture and expiry dates. Stock is held per batch, and picking is first-expiry-first-out (FEFO). Expired batches are not sellable. |
| Operations | Adjustment (with a reason: count, correction, loss, found), damage (moves stock from sellable to damaged), write-off, transfer between locations (draft → in transit → received, with partial receive), and a stock count. |
| Suppliers | Supplier directory (contact, tax id, lead time, currency, payment terms) and supplier SKUs/costs per variant. |
| Purchase orders | Draft → ordered → partially received → received / cancelled. Lines are variant, quantity and unit cost. Goods received notes (GRN) receive lines into a location, optionally with a batch and expiry. Receiving updates the moving-average cost. |
| Valuation | Moving-average unit cost per variant (updated on receipts). Inventory value per location and in total. A valuation report as of now. |
| Low stock | Alerts when available stock ≤ reorder point (in-app list and a daily email digest to users with `inventory.stock.view`), plus a suggested purchase order quantity. |
| History | Stock movement history: filterable by variant, location, type and date, exportable as CSV. |
| Barcode | Look up a variant by barcode or SKU (scan-to-find in adjustments, counts and GRN). |
| Storefront | Availability on the public product API: in stock / low / out of stock per variant, computed from stock at online-fulfilment locations. Exact quantities stay private unless the store allows showing them. |
| Admin UI | Inventory overview (search, location filter, low-stock filter), the per-variant stock card with movements, adjustments, transfers, counts, suppliers, purchase orders with GRN, and the valuation report. |
| Permissions | `inventory.location.*`, `inventory.stock.{view,adjust,transfer,count}`, `inventory.supplier.*`, `inventory.purchase_order.{view,create,edit,approve,receive}`, `inventory.report.view`. |

**Phase 9:** seller-wise stock uses seller-owned locations. The location model includes a nullable
seller owner from the start, but nothing assigns it until Phase 9.

## Tests

- Ledger invariants: the balance equals the sum of movements after every operation.
- Negative stock is refused at the DB level. Parallel reservations on the last unit: exactly one
  succeeds.
- Transfers, partial receipts, GRN with batches, FEFO picking, expiry, and the effect of
  moving-average cost on valuation.
- Permissions, data scope and tenant isolation (including the cross-tenant triggers).
- Public availability never shows exact quantities unless enabled.
- Playwright: create a warehouse, a supplier and a purchase order; receive it with a batch; adjust
  stock; transfer between locations; see a low-stock alert; see the storefront availability change.
