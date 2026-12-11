# Sequence Configuration Guide (Odoo-style ir.sequence)

This guide explains the unified document-numbering system based on Odoo's `ir.sequence` architecture.

## Overview

The new system replaces three incompatible ad-hoc numbering strategies with a single, composable engine:

- **Standard** (`implementation='standard'`) — Native PostgreSQL `SEQUENCE` objects, atomic lock-free `NEXTVAL()`
- **No Gap** (`implementation='no_gap'`) — Row-level `FOR UPDATE NOWAIT` locking, guarantees no gaps on concurrent access
- **Date Range Support** (`use_date_range=true`) — Auto-creates child sequences spanning Jan 1 – Dec 31 per year
- **Rich Templating** — 13+ placeholder base names: `%(year)s`, `%(doy)s`, `%(range_year)s`, `%(current_year)s`, etc.
● Here are all the placeholders listed
  in the guide file:

  13 Base Placeholder Names:

  1. %(year)s — 4-digit year
     (e.g., 2026)
  2. %(month)s — 2-digit month
     (e.g., 09)
  3. %(day)s — 2-digit day of month
     (e.g., 07)
  4. %(y)s — 2-digit year (e.g., 26)
  5. %(doy)s — Day of year (001–366)
  6. %(woy)s — Week of year (01–53)
  7. %(weekday)s — Day of week (1=Mon,
     7=Sun)
  8. %(h24)s — Hour 24h (00–23)
  9. %(h12)s — Hour 12h (01–12)
  10. %(min)s — Minute (00–59)
  11. %(sec)s — Second (00–59)
  12. %(isoyear)s — ISO 8601 year
  13. %(isoy)s — ISO 8601 2-digit year
  14. %(isoweek)s — ISO 8601 week
      (01–53)

  Plus Variants:

  Range-Scoped (when
  use_date_range=true):
  - %(range_year)s, %(range_month)s,
    %(range_day)s, etc. — Uses date
    range start instead of draw date

  Current-Time (real now() at draw):
  - %(current_year)s,
    %(current_month)s,
    %(current_day)s, etc. — Uses
    real-time value

  All support the %(name)s syntax and
  can be freely combined in
  prefix/suffix fields.

## Frontend: Creating and Managing Sequences

### Via Settings Page

Navigate to **Settings → Sequence Numbers** (`/settings/sequences`):

1. **View all sequences** — Table shows all configured sequences, sorted by well-known codes (PO, SO, Bill, etc.)
2. **Edit inline** — Click "Edit" on any row, modify `Prefix`/`Suffix`/`Padding`/`Next #`, then "Save"
3. **Delete** — Click trash icon (with confirmation)
4. **Create new** — "New Sequence" button opens a dialog:
   - **Name** (required) — Human-readable label, e.g., "Custom Order Numbers"
   - **Code** (optional) — Machine name for programmatic lookup, e.g., `"custom_order"`
   - **Implementation** — Choose `standard` or `no_gap`
   - **Prefix/Suffix** — Static text, or use `%(token)s` placeholders
   - **Padding** — Zero-pad the sequence number to N digits
   - **Next Number** — Seed value (continues from here on first draw)

### API Endpoints

```
POST   /api/v1/sequences              # Create sequence
GET    /api/v1/sequences              # List all (filterable by code, company_id)
GET    /api/v1/sequences/{id}         # Get one with preview
PATCH  /api/v1/sequences/{id}         # Update (edit)
DELETE /api/v1/sequences/{id}         # Delete

GET    /api/v1/sequences/{id}/next    # Draw next number by ID (mutates)
GET    /api/v1/sequences/next?code={code}  # Draw next number by code (mutates, scoped to current company)
```

## Backend: Using Sequences in Code

### Simple Case: Draw by Code (Most Common)

For any document type with a configured sequence code (po, so, bill, invoice, etc.):

```python
from api.v1.sequences import services as sequences_services
from fastapi import HTTPException

def confirm_purchase_order(db: Session, company_id: UUID, order: PurchaseOrder):
    # Draw next PO number using the configured "po" sequence
    draw = sequences_services.next_by_code(db, company_id, "po", draw_date=order.date_order)
    
    if draw is None:
        # No sequence configured for this code
        raise HTTPException(status_code=422, detail="No sequence configured for code 'po'")
    
    order.name = draw.formatted  # e.g., "PO/2026/00042"
    db.add(order)
    db.flush()  # Don't commit yet; let caller control transaction
    return order
```

**Parameters:**
- `db` — SQLAlchemy session
- `company_id` — UUID of the current company (sequences are company-scoped)
- `code` — String code (e.g., `"po"`, `"so"`, `"bill"`, `"invoice"`, `"pay"`, `"stm"`, `"misc"`, `"rinv"`, `"rbill"`)
- `draw_date` (optional) — Date context for templating (defaults to `datetime.now()`)

**Returns:**
- `SequenceDrawResponse` — `{number: int, formatted: str}`
- `None` — If no sequence row exists for this code+company (use `next_by_code` only, not `next_by_id`)

### Advanced Case: Draw by Sequence ID

For entities that own a sequence (stock picking types, inventory count settings, sop_tracker document types):

```python
def create_stock_count(db: Session, company_id: UUID, location_id: UUID):
    settings = get_or_create_settings(db, company_id)
    
    # Draw using the inventory_settings' owned sequence
    draw = sequences_services.next_by_id(db, settings.sequence_id)
    
    count = StockCount(
        company_id=company_id,
        location_id=location_id,
        name=draw.formatted,  # e.g., "CNT/000001"
        state=StockCountState.draft,
    )
    db.add(count)
    db.flush()
    return count
```

**Parameters:**
- `db` — SQLAlchemy session
- `sequence_id` — UUID of the `Sequence` row (not optional; raises if not found)
- `draw_date` (optional) — Date context for templating

**Returns:**
- `SequenceDrawResponse` — `{number: int, formatted: str}`
- Raises `HTTPException(404)` if sequence not found

### Drawing Raw Numbers (Not Formatted)

Some callers need the raw integer, not the formatted string:

```python
def create_sop_document(db: Session, type_row: DocumentType, ...):
    draw = sequences_services.next_by_id(db, type_row.sequence_id)
    
    doc.type_count = draw.number  # Raw int; formatting is caller's responsibility
    # Then caller assembles: f"{code_prefix}:{doc.type_count:03d}:{rev_number:02d}"
    db.add(doc)
    db.flush()
```

### Bulk Counter Overwrite (Admin Only)

To reset or resequence a large batch of documents:

```python
def recompute_all_document_codes(db: Session, type_row: DocumentType):
    docs = db.query(Document).filter_by(type_id=type_row.id).all()
    
    # Reset the sequence counter to len(docs) + 1
    sequences_services.set_number_next(db, type_row.sequence_id, len(docs) + 1)
    
    db.flush()
```

## Backend: Database Schema

### `sequences` Table

```sql
CREATE TABLE sequences (
    id UUID PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    name VARCHAR(200) NOT NULL,              -- Display name
    code VARCHAR(50),                        -- Machine code (po, so, bill, invoice, etc.)
    implementation VARCHAR(20) NOT NULL,    -- 'standard' or 'no_gap'
    active BOOLEAN NOT NULL DEFAULT true,
    prefix VARCHAR(100) NOT NULL DEFAULT '', -- Static prefix or %(token)s template
    suffix VARCHAR(100) NOT NULL DEFAULT '', -- Static suffix or %(token)s template
    number_next INTEGER NOT NULL DEFAULT 1, -- Next value to draw (no_gap only)
    number_increment INTEGER NOT NULL DEFAULT 1,
    padding INTEGER NOT NULL DEFAULT 0,     -- Zero-pad to N digits
    company_id UUID,                        -- NULL = global (fallback)
    use_date_range BOOLEAN NOT NULL DEFAULT false,
    db_sequence_name VARCHAR(63),           -- Internal: native DB sequence name (standard only)
    
    UNIQUE(company_id, code),
    CHECK(number_increment != 0),
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE CASCADE,
    INDEX(code),
    INDEX(company_id),
    INDEX(code, company_id)
);
```

### `sequence_date_ranges` Table

Child sequences for date-scoped numbering (auto-created when `use_date_range=true`):

```sql
CREATE TABLE sequence_date_ranges (
    id UUID PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    sequence_id UUID NOT NULL,              -- Parent sequence
    date_from DATE NOT NULL,                -- Range start (Jan 1 of year)
    date_to DATE NOT NULL,                  -- Range end (Dec 31 of year)
    number_next INTEGER NOT NULL DEFAULT 1, -- Next value (no_gap)
    db_sequence_name VARCHAR(63),           -- Internal: native DB sequence name (standard)
    
    PRIMARY KEY(id),
    UNIQUE(sequence_id, date_from, date_to),
    CHECK(date_from <= date_to),
    FOREIGN KEY(sequence_id) REFERENCES sequences(id) ON DELETE CASCADE,
    INDEX(sequence_id)
);
```

## Template Placeholders

Use in `prefix` and `suffix` fields:

### Date-Based (13 base names)

All support `%(name)s` syntax and variants:

| Placeholder | Example | Description |
|---|---|---|
| `%(year)s` | 2026 | 4-digit year |
| `%(month)s` | 09 | 2-digit month |
| `%(day)s` | 07 | 2-digit day of month |
| `%(y)s` | 26 | 2-digit year |
| `%(doy)s` | 254 | Day of year (001–366) |
| `%(woy)s` | 37 | Week of year (01–53) |
| `%(weekday)s` | 1 | Day of week (1=Mon, 7=Sun) |
| `%(h24)s` | 14 | Hour 24h (00–23) |
| `%(h12)s` | 02 | Hour 12h (01–12) |
| `%(min)s` | 45 | Minute (00–59) |
| `%(sec)s` | 30 | Second (00–59) |
| `%(isoyear)s` | 2026 | ISO 8601 year |
| `%(isoy)s` | 26 | ISO 8601 2-digit year |
| `%(isoweek)s` | 37 | ISO 8601 week (01–53) |

### Range-Scoped Variants

When `use_date_range=true`, also available:

- `%(range_year)s`, `%(range_month)s`, etc. — Same as above but uses the *date range start* instead of draw date

### Current-Time Variants

- `%(current_year)s`, `%(current_month)s`, etc. — Uses real `now()` at draw time (ignores `draw_date`)

### Examples

```python
# PO numbers: PO/2026/00042
"prefix": "PO/",
"suffix": "",
"padding": 5,
# Result: "PO/" + "00042" = "PO/00042"

# Invoices with day-of-year: 2026254-00001 (254th day, 1st doc)
"prefix": "%(range_year)s%(doy)s-",
"suffix": "",
"padding": 5,
"use_date_range": true,
# Result on Sep 7, 2026: "2026254" + "-" + "00001" = "2026254-00001"

# Bills with month: BILL/09/0001
"prefix": "BILL/%(month)s/",
"suffix": "",
"padding": 4,
# Result: "BILL/09/" + "0001" = "BILL/09/0001"

# Global counter: CUST000999
"prefix": "CUST",
"suffix": "",
"padding": 6,
"implementation": "no_gap",
# Result: "CUST" + "000999" = "CUST000999"
```

## Pre-Configured Sequences

On first database initialization (or run `make migrate`), the following sequences are auto-created per company:

| Code | Name | Default Prefix | Type | Use Date Range |
|---|---|---|---|---|
| `po` | Purchase Orders | `PO` | `no_gap` | ✗ |
| `so` | Sales Orders | `SO` | `no_gap` | ✗ |
| `bill` | Bills | `BILL` | `no_gap` | ✗ |
| `rinv` | Customer Credit Notes | `RINV` | `no_gap` | ✗ |
| `rbill` | Vendor Credit Notes | `RBILL` | `no_gap` | ✗ |
| `pay` | Payments | `PAY` | `no_gap` | ✗ |
| `stm` | Bank Statements | `STM` | `no_gap` | ✗ |
| `misc` | Miscellaneous Entries | `MISC` | `no_gap` | ✗ |
| `invoice` | Invoices | `%(range_year)s%(doy)s-` | `no_gap` | ✓ |

All seed `number_next` from existing document counts to ensure numbering continues without restart.

## Adding a New Custom Sequence

### Via Frontend (Admin)

1. Go to Settings → Sequence Numbers
2. Click "New Sequence"
3. Fill in:
   - **Name:** "Custom Order Numbers"
   - **Code:** `"cust_order"` (used for `next_by_code(db, company_id, "cust_order")`)
   - **Implementation:** `no_gap` (recommended for business documents)
   - **Prefix:** `"ORD-"`
   - **Padding:** `5`
4. Click "Create"

### Via Backend Code

```python
from api.v1.sequences import services as sequences_services
from api.v1.sequences.schemas import SequenceCreate

def setup_custom_sequences(db: Session, company_id: UUID):
    """Initialize custom sequences for a new company."""
    sequences_services.create_sequence(
        db,
        SequenceCreate(
            name="Custom Order Numbers",
            code="cust_order",
            implementation="no_gap",
            prefix="ORD-",
            padding=5,
            number_next=1,
            company_id=company_id,
        )
    )
    db.flush()
```

## Permissions

The `sequences` module includes RBAC gates:

```python
require_permission("sequences", ["read"])    # Read sequences
require_permission("sequences", ["create"])  # Create sequences
require_permission("sequences", ["update"])  # Update sequences
require_permission("sequences", ["delete"])  # Delete sequences
```

By default, sequence creation/deletion/updates are **admin-only** to prevent accidental misconfiguration.

## Migration & Upgrade Path

### From Old System (pre-refactor)

The backfill migration (`002_backfill_legacy_sequences.py`) automatically:

1. Creates one `Sequence` row per company per legacy code (po, so, bill, etc.)
2. Seeds `number_next` from existing document counts (via `COUNT(*)` or direct table reads)
3. Preserves prefix/suffix/padding from old `SequenceConfig` rows if present

**No manual data migration needed** — just run `make migrate` and the system continues numbering from where it left off.

### Testing Concurrency

To verify `no_gap` locking works:

```bash
# Terminal 1
curl -X GET "http://localhost:8000/api/v1/sequences/next?code=po" \
  -H "Authorization: Bearer <token>"

# Terminal 2 (simultaneous)
curl -X GET "http://localhost:8000/api/v1/sequences/next?code=po" \
  -H "Authorization: Bearer <token>"
```

With `no_gap` implementation, one request will block until the other completes. If both try at exact same instant, one gets a clean number and the other either waits or gets HTTP 409 Conflict (lock timeout).

## Key Differences from Old System

| Aspect | Old | New |
|---|---|---|
| **Database** | Per-module counters (PurchaseSequence, etc.) | Unified `sequences` table |
| **Concurrency** | Purchase: locked; Sales/Accounting: race-prone; Inventory: column-locked | Unified `no_gap` w/ `FOR UPDATE NOWAIT` |
| **Templating** | Simple `prefix`+`separator`+`padding` | 13+ date tokens + range/current variants |
| **Date Ranges** | Annual reset logic scattered, broken | Automatic child sequences per year |
| **Admin** | Settings → Sequence Config (old UI) | Settings → Sequence Numbers (new UI) |
| **Extensibility** | Add new model = schema change | Add new code = one API call, no migration |

## Troubleshooting

### "No sequence configured for this code"

**Cause:** No `Sequence` row exists for `code='po'` + `company_id=<current>`.

**Fix:**
1. Go to Settings → Sequence Numbers
2. Check if the sequence is listed
3. If not, click "New Sequence" and create it with the code you're trying to use

### Lock timeout (HTTP 409)

**Cause:** Another request already holds the row lock (for `no_gap` sequences).

**Fix:** This is expected under high concurrency. The client should retry with backoff. The operation is safe; no numbers are lost.

### Incorrect preview number

**Cause:** Sequence `number_next` was manually edited; preview is computed but real draw hasn't happened yet.

**Fix:** Edit the sequence again or use `set_number_next()` to force a specific value.

---

For questions or contributions, refer to the plan and spec in `skillmd/ir-sequence-fastapi-nestjs-prompt.md`.
