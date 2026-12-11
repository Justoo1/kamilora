# Chatter — record discussion threads + automatic field tracking

Chatter is **infrastructure** (modeled on Odoo's `mail`), not an end-user app. Any
business record — a partner, an invoice, an employee — can opt into a Chatter thread
and get:

- **Comments & log notes** — a timeline of messages on that specific record.
- **Followers** — users subscribed to the record, notified of new activity.
- **Automatic field tracking** — when a tracked column changes, a system message is
  auto-posted (e.g. *"Status: active → on_leave"*), authored by the user who made the change.

Notifications (mentions + followed-record activity) surface in the **Synapse inbox** —
the single join point between Chatter (record-attached) and Synapse (chat) messaging.

---

## Quick start — make a model Chatter-enabled (2 lines + 1 registration)

```python
from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class Invoice(Chattered, BaseModel):
    __tablename__ = "invoices"

    # 1. res_model key — used in every /chatter/<res_model>/<id>/... URL and stored
    #    on each message. Keep it stable; changing it orphans existing threads.
    __chatter_model__ = "invoices"

    # 2. tracked columns: {column_name: "Human Label"}. Empty/omitted = thread + followers
    #    only, no automatic tracking.
    __chatter_track__ = {
        "state": "Status",
        "amount_total": "Total",
        "partner_id": "Customer",
    }

    # ... your columns ...


# 3. register once, after the class. app_name is the permission app whose RBAC the
#    chatter endpoints inherit (a user who can read an invoice can read its thread;
#    one who can update it can post). title_field is metadata for the UI.
register_chatter_model(Invoice, app_name="accounting", title_field="name")
```

**To track a new field:** add one line to `__chatter_track__`. **To stop:** remove it.
No migration, no service code — the dict *is* the configuration.

> The live reference implementation is `Employee` in
> [`api/v1/hr/models.py`](../hr/models.py) (`__chatter_model__ = "employees"`,
> `app_name="hr_employees"`).

That's the entire backend opt-in. The four Chatter tables already exist and are shared
by every record type; you do **not** add per-model tables or endpoints.

---

## How automatic tracking works (you don't write any of this)

Two global SQLAlchemy `Session` listeners in [`tracking.py`](tracking.py), registered
once at startup:

1. **`before_flush`** (read-only) — for each dirty object that declares
   `__chatter_track__`, reads each tracked column's attribute history; if the value
   changed it captures `(field, label, old, new)` onto `session.info`.
2. **`after_flush`** — turns each captured change-set into one `tracking` `Message` +
   a `MessageTrackingValue` per field, and notifies the record's followers.

**Who is credited as the author:** the acting user is carried in the
`current_actor_id` ContextVar ([`core/context.py`](../../../core/context.py)), set by
`ActorContextMiddleware` ([`core/middlewares.py`](../../../core/middlewares.py)) which
decodes the bearer token *before* `call_next`. With no actor (background job, seed
script) the message is system-authored (`author_id = None`).

### Gotchas — when tracking does **not** fire

- **ORM only.** Tracking observes `setattr(obj, field, value)` followed by a
  commit (what the normal update services do). A bulk
  `db.query(Model).update({...})` bypasses the unit of work and is **not** tracked.
- **Updates only**, not creates — a brand-new record produces no tracking message.
- **Listed fields only** — a change to a column not in `__chatter_track__` is ignored.
- **Best-effort** — any error inside the listener is swallowed and logged; a tracking
  failure can never break the user's own save.

### Value formatting

Tracked values are stringified for display (`_format()` in `tracking.py`): enums →
their `.value` (`active`, not `EmployeeStatus.active`), booleans → `Yes`/`No`. FK
columns like `partner_id` currently log the raw UUID — extend `_format()` if you want
to resolve them to names.

---

## HTTP API

All endpoints live under `/api/v1/chatter` and **inherit the parent record's RBAC**:
the `res_model` is resolved to its registered `app_name` and the matching
`require_permission(app_name, ["read"])` runs before the handler. An unregistered
`res_model` returns **404**.

| Method | Path | Purpose |
|---|---|---|
| `GET`    | `/chatter/{res_model}/{res_id}/messages` | List the thread (paginated: `?limit=`, `?before=`) |
| `POST`   | `/chatter/{res_model}/{res_id}/messages` | Post a comment/note (`body`, `is_internal`, `mentioned_user_ids`) |
| `DELETE` | `/chatter/messages/{message_id}` | Delete a message (author or admin; tracking messages can't be deleted) |
| `GET`    | `/chatter/{res_model}/{res_id}/followers` | List followers |
| `POST`   | `/chatter/{res_model}/{res_id}/followers` | Add a follower (`user_id`) |
| `DELETE` | `/chatter/{res_model}/{res_id}/followers/{user_id}` | Remove a follower |

Posting a comment auto-subscribes the author as a follower (Odoo behaviour). Mentioned
users and followers each get a `MessageNotification`, which appears in their Synapse
inbox (`GET /synapse/inbox` → `notifications[]`) and is pushed live over the existing
Synapse SSE channel (`notification` event).

---

## Frontend — drop-in widget

Embed the thread on any record detail page:

```tsx
import { Chatter } from "@/components/shared/Chatter/Chatter";

<Chatter resModel="invoices" resId={invoice.id} title="Activity" />
```

That's all — the widget ([`components/shared/Chatter/`](../../../../../frontend/components/shared/Chatter))
handles loading the thread + followers, the composer (comment / internal note toggle),
the follow/unfollow button, and rendering `tracking` entries as *"Field: old → new"*.
The typed API client is [`frontend/lib/chatter.ts`](../../../../../frontend/lib/chatter.ts)
(`getThread`, `postMessage`, `getFollowers`, `addFollower`, `removeFollower`).

Live example: the **Activity** card on the Employee detail page
(`frontend/app/(dashboard)/hr/employees/[id]/page.tsx`).

---

## Data model (shared by all record types)

| Table | Role |
|---|---|
| `chatter_messages` | One thread entry. Polymorphic `(res_model, res_id)` with **no FK** to the parent — a thread survives the record being deleted (audit). `message_type` ∈ `comment` \| `note` \| `tracking`. |
| `chatter_tracking_values` | Per-field `old → new` rows of a `tracking` message (CASCADE-deleted with it). |
| `chatter_followers` | `(res_model, res_id, user_id)`, unique. Drives notifications. |
| `chatter_notifications` | One row per recipient of a message; powers the Synapse inbox. |

---

## Checklist for adding Chatter to a new module

1. Add `Chattered` to the model's bases; set `__chatter_model__` and (optionally)
   `__chatter_track__`.
2. Call `register_chatter_model(Model, app_name="<your_app>", title_field="<field>")`
   after the class.
3. Make sure your update path uses ORM attribute assignment (not a bulk `.update()`),
   so tracking fires.
4. Embed `<Chatter resModel="<your_model>" resId={id} />` on the detail page.
5. Add a `test_<module>_tracking` test: update a tracked field, assert a `tracking`
   message authored by the acting user with the right `old → new` value
   (see `tests/api/v1/chatter/test_chatter_tracking.py`).
