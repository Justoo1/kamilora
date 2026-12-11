# Purchase Module — Implementation TODOs

## Step 3: Inventory Integration — DONE

### Services (`services.py`)

- [x] `create_receipt_from_po()` implemented
  - [x] `_qty_received_map` determines which lines have qty left to receive
  - [x] Builds the picking directly (the `replenish.py` pattern) rather than via
        `create_picking`, which commits and returns a Pydantic response — building
        it here is what allows stamping `purchase_order_id`
  - [x] Stamps `purchase_order_id` on the created picking
  - [x] Stamps `purchase_order_line_id` on each `StockMove`

### Inventory Module Changes (`backend/app/api/v1/inventory/`)

- [x] ~~Extend `StockMoveCreate` / `_add_move` with `purchase_order_line_id`~~ — not
      needed. `_add_move` *returns* the `StockMove`, so the caller stamps the FK
      afterwards. This keeps the inventory schema unchanged and maps PO line → move
      1:1; matching on product instead would be ambiguous when two PO lines share
      a product.
- [x] `_qty_received_map()` aggregates `SUM(StockMoveLine.qty_done)` over moves in
      state `done`, joined via `StockMove.purchase_order_line_id`

### Tests

- [x] Confirm PO → create receipt: StockPicking created with `purchase_order_id`
- [x] `StockMove` rows have `purchase_order_line_id` set (1:1 with the PO line)
- [x] `qty_received` rollup reflects received quantities (0 while draft, N once done)
- [x] Lines without a product are skipped — they never move stock
- [x] Second receipt with nothing outstanding is refused (422)
- [ ] Partial receipts (receive some qty on first picking, rest on backorder)
- [ ] Port these to `backend/tests/` — currently verified by scripts, not pytest

---

## Step 4: Accounting Integration — DONE

### Services (`services.py`)

- [x] `create_bill_from_po()` implemented
  - [x] `_qty_billed_map` determines which lines have qty left to bill
  - [x] Builds a `BillCreate` payload from the PO lines (taxes carried over)
  - [x] Calls `accounting.services.create_bill(...)` via local import
  - [x] Stamps `purchase_order_id` on the `Invoice`
  - [x] Stamps `purchase_order_line_id` on each `InvoiceLine`
  - [x] The caller supplies `account_id` — a PO line carries no expense account
        of its own, and nothing in the codebase maps one

### Accounting Module Changes

- [x] `purchase_order_id` FK on `Invoice`, `purchase_order_line_id` on `InvoiceLine`
- [x] `BillCreate.purchase_order_id` and `InvoiceLineCreate.purchase_order_line_id`
      added, threaded through `_build_invoice_lines`
- [x] `_qty_billed_map()` aggregates `SUM(InvoiceLine.quantity)` joined via
      `InvoiceLine.purchase_order_line_id`

  NOTE: this TODO previously said to filter `Invoice.status != cancelled`, but
  `InvoiceStatus` has no `cancelled` member — it is `draft/posted/paid/reversed`.
  A fully-reversed bill is `reversed`, so that is what gets excluded.

### Controllers (`controllers.py`)

- [x] `/orders/{id}/create-bill` wired
- [x] Accepts optional `line_ids` to bill partial qty

### Tests

- [x] Confirm PO → create bill: Invoice created with `purchase_order_id`
- [x] `InvoiceLine` rows have `purchase_order_line_id` set
- [x] `qty_billed` rollup reflects billed quantities
- [x] Billing a draft order is refused (409); nothing-left-to-bill is refused (422)
- [ ] Post the bill (`post_bill`) — verify `AccountMove` created
- [ ] Partial bills (bill 5 of 10 units on first bill, rest on second)
- [ ] Port these to `backend/tests/` — currently verified by scripts, not pytest

---

## Step 5: Cross-Integration Tests

- [ ] Full flow: Create PO → Send RFQ → Confirm → Create receipt → Create bill → Post bill
- [ ] Verify amounts flow through correctly (no loss of precision, taxes preserved if/when added)
- [ ] Test cancellation mid-flow: cancel PO → verify receipts/bills cannot be further created (guards in `cancel_purchase_order`)

---

## Step 6: Print/PDF — DONE

### Templates

- [x] `backend/app/templates/reports/purchase/purchase_order.html`, mirroring
      `sales/sale_order.html`. Header adapts to state (RFQ vs Purchase Order),
      lines table carries the 3-way match columns (Received / Billed per line)

### Report Contexts

- [x] `purchase_order_pdf_ctx()` in `report_contexts.py` (not `reports.py`) returns
      the `{company, report, order, vendor, buyer_name}` shape the template needs,
      with a 404 guard. The previous stub returned a response object and no
      company/report keys, so it could not have rendered

### Controllers

- [x] `GET /orders/{id}/pdf` wired — async, `asyncio.to_thread` for both the
      context build and the render, returns `pdf_response(...)`

### Tests

- [x] Template renders every context field; no unrendered Jinja left
- [x] Confirmed orders print as "Purchase Order", drafts as "Request for Quotation"
- [x] Full pipeline produces a valid PDF (`%PDF` magic, ~15KB)
- [ ] HTTP-level test: 200 + `application/pdf` Content-Type
- [ ] Port to `backend/tests/` — currently verified by scripts, not pytest

---

## Step 7: Frontend

### Files to Create

- [ ] `frontend/lib/purchase.ts`
  - Types: `PurchaseOrderState`, `PurchaseOrder`, `PurchaseOrderLine`, `PurchaseOrderListItem`, `PurchaseReceiptCreate`, `PurchaseBillCreate`
  - Fetch functions: CRUD + `confirmPO`, `sendRFQ`, `cancelPO`, `createReceiptFromPO`, `createBillFromPO`, `getPurchaseOrderPdf`
  - Reuse `formatCurrency`/`CURRENCY_SYMBOLS` from accounting.ts

- [ ] Update `frontend/lib/query-keys.ts`
  - Add `purchase.orders(...)` and `purchase.order(id)` keys

- [ ] Update `frontend/lib/nav-configs.ts`
  - Add `PURCHASE_NAV` const (icon: ShoppingBag or similar, distinct from Sales' ShoppingCart)
  - Add to `NAV_CONFIGS` map

- [x] `frontend/app/(dashboard)/purchase/` route tree:
  - `layout.tsx` — `SidebarLayout appId="purchase"`
  - `page.tsx` — redirects to `/purchase/rfq`
  - `rfq/page.tsx` — draft orders
  - `orders/page.tsx` — everything except draft
  - `cancelled/page.tsx` — state = cancel
  - `new/page.tsx` — new RFQ form
  - `orders/[id]/page.tsx` — detail + tabs + actions
  - `components/` — `PurchaseListContent` (one parameterised list backing all three
    list pages), `NewPurchaseOrderContent`, `PurchaseOrderDetailContent`

- [ ] `purchase/[id]/page.tsx` still exists alongside `purchase/orders/[id]/page.tsx`
      — two detail routes for the same record. Consolidate onto one.

### Component Implementation

- [x] Vendor picker: reuses `getPartners({ is_vendor: true })`
- [x] Product picker: reuses `searchProducts`, default price from ProductSupplier
- [x] Receive button: one click (receives everything outstanding)
- [x] Bill button: opens an inline panel for journal + expense account, since a
      PO line carries no account
- [x] Print button: fetches the PDF as a blob through `apiClient` (so auth headers
      are attached) and opens it — not `window.open` on a bare URL, which would be
      unauthenticated
- [ ] Line-item selection when receiving/billing part of an order (the API already
      accepts `line_ids`; the UI always sends the full outstanding set)

### Tests (Manual + E2E)

- [ ] Navigate `/purchase` → redirect to `/purchase/rfqs` ✓
- [ ] Create new RFQ → lands on detail page with empty lines
- [ ] Add line (vendor lookup, product lookup, price defaults from supplier) ✓
- [ ] Send RFQ → state becomes "sent"
- [ ] Confirm → PO number assigned, state → "purchase"
- [ ] Create receipt → stock moves appear, qty_received updates
- [ ] Create bill → invoice appears, qty_billed updates
- [ ] Print PO → PDF downloads ✓

---

## Step 8: Permissions Verification — DONE

- [x] `APP_PERMISSIONS` syncs to `security_groups` at boot — verified

  FIXED: the app was declared as `purchasing` while the module directory and
  every frontend `PermissionGate appId` use `purchase`. Since `appId` IS the
  backend `app_name`, non-admin users matched no group at all in this module.
  It was invisible because `require_permission` short-circuits on `user.is_admin`.
  Migration `6e7f8a9b0c1d` retires the orphaned `purchasing` rows.

- [x] FIXED: no purchase endpoint had `require_permission` at all — every
      mutating route was auth-only. All 10 now carry create/update/delete.
- [ ] Create a test user with `Purchase User` role and verify GET works but
      POST/DELETE are refused (needs a non-admin user; admins bypass)
- [ ] Verify pagination on list endpoints

---

## Optional Future Enhancements (Out of Scope for v1)

- [ ] Multi-level approval workflow (threshold-based, similar to HR `ApprovalState`)
- [ ] Purchase Agreements / Blanket Orders (umbrella framework)
- [ ] Purchase Requisitions / Tendering (RFx workflows)
- [x] ~~Tax computation on lines~~ — DONE. `purchase_order_line_taxes` M2M added
      (migration `5d6e7f8a9b0c`), reusing the existing `core/tax_utils.py`
      `compute_line_taxes`. Taxes are selectable per line, scoped to
      `type_tax_use in (purchase, none)`.
- [ ] Vendor lead-time forecasting
- [ ] Integration with Procurement Analytics / Spend reporting

---

## Conventions worth knowing

- **A purchase order carries at most one receipt and at most one bill.**
  Enforced in `create_receipt_from_po` / `create_bill_from_po` (409), reflected
  in `can_receive` / `can_bill` so the buttons hide, and backed by partial
  unique indexes (migration `8a9b0c1d2e3f`) so a race cannot slip a second one
  through.

  "At most one" means at most one *live* document: a **cancelled** picking or a
  **reversed** bill frees the order, so a document raised by mistake does not
  block it forever — and a plain unique index on `purchase_order_id` could not
  express that, since an order may legitimately accumulate several cancelled
  pickings over its life.

- **Reset-to-draft and cancel are blocked while a live receipt or bill exists**
  (`_assert_no_live_documents`), surfaced as `can_reset` / `can_cancel` so the
  buttons hide. Draft state unlocks line editing, and `update_purchase_order`
  replaces the line set wholesale; because `StockMove.purchase_order_line_id`
  and `InvoiceLine.purchase_order_line_id` are both ON DELETE SET NULL, that
  silently detached every receipt and bill line from the order. Measured before
  the fix: an order with 10 units received and billed reported
  `received=0 billed=0` and a total of 1.00 after a reset-and-edit, while still
  listing the receipt and bill as related — so it looked intact. Worse, the
  zeroed rollups would have allowed the same goods to be received twice.

  This also closes the `TODO` that used to sit in `cancel_purchase_order`.

  HISTORICAL DAMAGE: orders edited *before* this guard existed can still carry
  the severed links, which show up as a `RECEIVED`/`BILLED` column reading 0
  next to a related document that plainly exists. PO00047 had exactly this (its
  receipt predated a line replacement by four minutes) and has been re-linked.
  To find any others — this database now returns 0 for both:

  ```sql
  SELECT p.name, o.name FROM stock_moves m
    JOIN stock_pickings p ON p.id = m.picking_id
    JOIN purchase_orders o ON o.id = p.purchase_order_id
   WHERE m.purchase_order_line_id IS NULL;

  SELECT i.number FROM invoice_lines il
    JOIN invoices i ON i.id = il.invoice_id
   WHERE i.purchase_order_id IS NOT NULL
     AND il.purchase_order_line_id IS NULL;
  ```

  Re-linking is only safe where the order has exactly one line matching the
  move's/line's product; anything else needs a human to decide.

  CONSEQUENCE: this makes partial receive/bill terminal. The API still accepts
  `line_ids`, but once a receipt exists for part of an order there is no way to
  raise a second one for the remainder — the only route is to cancel the first
  and redo it whole. If partial fulfilment is ever needed, this rule and the
  `line_ids` parameter are in direct tension and one of them has to go.

  A short receipt is the exception that works (2026-10-19): Inventory's
  backorder for the rest now carries the order and each move its PO line, so
  the order lists it and counts what it brings. The partial unique index is
  one *open* receipt per order (`uq_stock_pickings_one_open_per_po`), so a done
  receipt and its open backorder can both hold the order. A hand-made receipt
  in Inventory may not name an order's number as its Source Document, and a
  receipt from an order keeps that number and the order's vendor.

  And receiving is no longer terminal (2026-10-20). A vendor return carries
  the PO lines it reverses, so `_qty_received_map` counts received net of
  returns; Receive is refused only while a receipt is still open
  (`_open_receipt`), so the replacement for returned goods is received on a
  new receipt from the order. Reset and cancel still look at any
  non-cancelled receipt (`_live_receipt`). One consequence: after "Receive 4,
  cancel 3" the order offers Receive for the 3 again, because they were
  ordered and never came; pressing it is the buyer's call.

- **Purchase orders are numbered on save, not on confirm.** `create_purchase_order`
  draws from the `po` sequence so a saved RFQ already has a reference to quote to
  the vendor. This **diverges from sales**, which still numbers on confirm
  (`confirm_sale_order` draws `so`). The draw in `confirm_purchase_order` is now
  only a fallback for rows created before this change.

  Consequences: creating an order fails with 422 if no `po` sequence is
  configured (previously it deferred that error to confirm); `reset_to_draft`
  keeps the number, and re-confirming never re-draws. The `po` sequence is
  `no_gap`, so a create that rolls back after the draw returns the number —
  verified, zero gap.

## Open: tighten the price_unit DB constraint

The app requires `price_unit > 0` (Pydantic `gt=0`, plus `_resolve_price_unit`,
which refuses rather than falling back to zero when a vendor has no price on
file). The DB `CHECK` is still the weaker `price_unit >= 0`.

The gap was deliberate: one pre-existing row (PO00005) was priced at zero, so
the tightening ALTER would not have validated.

STATUS: that row is no longer present — `SELECT COUNT(*) FROM
purchase_order_lines WHERE price_unit <= 0` now returns 0, so nothing blocks the
tightening any more. Re-check before running it, then add a migration with
`op.create_check_constraint("ck_purchase_order_line_price_positive", "purchase_order_lines", "price_unit > 0")`
and drop `ck_purchase_order_line_price_non_negative`.

## Known issues found while implementing the above

- **`InvoiceStatus` has no `cancelled` member** despite this file and several
  code comments referencing one. Members are `draft/posted/paid/reversed`.
- **`TaxAmountType` has a stray `cancelled` member** that exists in Python but
  not in the Postgres enum `tax_amount_type_enum`, so it would fail on insert.
  Looks copy-pasted from `PaymentState`.
- **Duplicated tax math on the frontend**: `InvoiceLineEditor.tsx` hand-ports
  `compute_line_taxes` and returns the *gross* as `subtotal`, where the backend
  returns the net base. They disagree for price-inclusive taxes. The shared
  `lib/tax-math.ts` added here follows the backend; invoices still use the local
  copy.
- **`delete_tax` only guards against `invoice_lines`** — deleting a tax in use on
  sale-order lines, product templates, or now purchase-order lines silently
  cascades the association rows away.
- **Purchase has no pytest coverage.** Everything above was verified with
  throwaway scripts against the dev database; none of it is in `backend/tests/`.
