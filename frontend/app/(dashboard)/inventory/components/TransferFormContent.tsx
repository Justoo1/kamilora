"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, Loader2, Paperclip, Trash2, X } from "lucide-react";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import {
  ErpInput,
  ErpSelect,
  Field,
  FormSection,
  GhostButton,
  ListTable,
  PageHeader,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  listAllUsers,
  userListErrorMessage,
  type UserSummary,
} from "@/lib/sop-tracker";
import { responsibleOptions } from "./responsible";
import {
  attachOriginDocument,
  createTransfer,
  fetchIssuableRooms,
  fetchBatchSizes,
  fetchIssuableStudies,
  fetchLots,
  fetchPickingTypes,
  fetchStockLocations,
  formatQty,
  type IssuableRoom,
  type IssuableStudy,
  type Lot,
  type PickingTypeCode,
  type StockLocation,
  type StockPickingType,
  type TransferKind,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/** Everything the three directions disagree about, in one place — same shape as
 *  the board and the detail view use.
 *
 *  Odoo switches this field's label per direction — "Receive From" inbound,
 *  "Delivery Address" outbound. We do not (NAP-214): it is the same field
 *  holding the same kind of record, and three names for it meant three things
 *  to learn. "Partner" on both, and "Contact" on an internal transfer, where
 *  nobody is on the other end of the goods and the name is a person to ask
 *  rather than a party to it. */
const COPY: Record<
  TransferKind,
  {
    heading: string;
    /** The board this document belongs to — the breadcrumb's one ancestor. */
    crumb: string;
    backHref: string;
    partnerLabel: string;
    /** Which end of the transfer this direction lets the operator set. */
    editableEnds: { src: boolean; dest: boolean };
    srcLabel: string;
    destLabel: string;
    qtyColumn: string;
    submitLabel: string;
    code: PickingTypeCode;
  }
> = {
  receipts: {
    heading: "New Receipt",
    crumb: "Receipts",
    backHref: "/inventory/receipts",
    partnerLabel: "Partner",
    editableEnds: { src: false, dest: true },
    srcLabel: "From",
    destLabel: "Destination",
    qtyColumn: "Demand",
    submitLabel: "Create Receipt",
    code: "incoming",
  },
  deliveries: {
    heading: "New Delivery",
    crumb: "Deliveries",
    backHref: "/inventory/deliveries",
    partnerLabel: "Partner",
    editableEnds: { src: true, dest: false },
    srcLabel: "Pick From",
    destLabel: "To",
    qtyColumn: "Demand",
    submitLabel: "Create Delivery",
    code: "outgoing",
  },
  "internal-transfers": {
    heading: "New Internal Transfer",
    crumb: "Internal Transfers",
    backHref: "/inventory/internal-transfers",
    partnerLabel: "Contact",
    // The only direction with both ends on our own shelves, so the only one
    // where the operator sets both.
    editableEnds: { src: true, dest: true },
    srcLabel: "Source Shelf",
    destLabel: "Destination Shelf",
    qtyColumn: "Demand",
    submitLabel: "Create Transfer",
    code: "internal",
  },
};

type TabId = "operations" | "extra";

/** Who or what receives a delivery (NAP-213).
 *
 *  Not a data model — the server stores `study_id` and `room_id` on the move
 *  and nothing else. This is only the question the form asks, so that the
 *  common case needs one answer rather than three empty fields. Picking a
 *  study still offers the room, because "reagent for NAP-8841, in Room 204" is
 *  two facts and a report may want either. */
type IssuedFor = "customer" | "study" | "room";

/** Nothing here exists server-side until Create. One row per product — which
 *  also makes `productId` a stable React key without inventing one. */
interface DraftLine {
  productId: string;
  productName: string;
  qty: string;
  /** What `qty` above is counted in (NAP-211). Only ever "batches" for a
   *  product that has a batch size — the server multiplies, this side never
   *  does the arithmetic. */
  qtyUnit: "units" | "batches";
  /** Empty means "let the system choose" — the common case now that reservation
   *  picks by earliest expiry (NAP-194). Set only to override it. */
  lotId: string;
}

export function TransferFormContent({ kind }: { kind: TransferKind }) {
  const router = useRouter();
  /* The operation type the operator was already looking at (NAP-214). The
     board passes it through on New, because Operation Type is read-only here
     — it is the thing they clicked to get this far, not a question to ask
     them again. Absent when the form is reached directly, and then the
     direction's first type is used. */
  const searchParams = useSearchParams();
  const requestedTypeId = searchParams.get("picking_type_id");
  const perms = useAppPermissions("inventory");
  const { state } = useAuth();
  const copy = COPY[kind];

  const currentUser = state.status === "authenticated" ? state.user : null;

  const [locations, setLocations] = useState<StockLocation[]>([]);
  const [pickingTypes, setPickingTypes] = useState<StockPickingType[]>([]);
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [userListError, setUserListError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("operations");

  const [partner, setPartner] = useState<PartnerRef | null>(null);
  /* What this delivery is for (NAP-213). A customer buys it, a study consumes
     it, a room consumes it — the first is a sale and the other two are not,
     which is why they take different fields and post differently downstream.

     Deliveries only. A receipt has nothing to consume yet and an internal
     transfer never leaves our own shelves.

     Starts on a study, and lists study and room before customer: stock that
     has been received is rarely sold on — it goes to a study or a facility
     room. The order puts the common answer first. */
  const [issuedFor, setIssuedFor] = useState<IssuedFor>("study");
  const [studyId, setStudyId] = useState("");
  const [roomId, setRoomId] = useState("");
  const [studies, setStudies] = useState<IssuableStudy[]>([]);
  const [rooms, setRooms] = useState<IssuableRoom[]>([]);
  const [origin, setOrigin] = useState("");
  /* Held until the transfer exists. There is nothing to attach a file to until
     the server has given the document an id, so the upload is a second call
     made straight after create rather than part of it. */
  const [originFile, setOriginFile] = useState<File | null>(null);
  const [scheduledDate, setScheduledDate] = useState("");
  const [pickingTypeId, setPickingTypeId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [locationDestId, setLocationDestId] = useState("");
  // Odoo defaults Responsible to the current user
  // (`user_id … default=lambda self: self.env.user`), so we open on the same
  // answer rather than an empty field the operator has to fill in every time.
  const [responsibleId, setResponsibleId] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([]);

  /* Batches available on the shelf being picked from, keyed by product.
   *
   *  Only for boards that take stock off our own shelves — a receipt creates
   *  batches rather than choosing between them, and that still happens on the
   *  document itself where a new name can be typed.
   *
   *  Reservation picks by earliest expiry on its own now (NAP-194), so this is
   *  an override and not a required field. It exists because "ship that batch,
   *  not the one the rule would pick" is a real request, and before this the
   *  creation form gave no way to say it — you had to save, reopen the draft,
   *  and edit each line. */
  const [lotsByProduct, setLotsByProduct] = useState<Record<string, Lot[]>>({});
  /* Units in one batch, per product, for the products on this document.
     Absent means the product does not come in batches and gets no toggle. */
  const [batchSizes, setBatchSizes] = useState<Record<string, string>>({});
  const picksFromStock = copy.editableEnds.src;
  /** Only a delivery can consume stock (NAP-213). A receipt has nothing to
   *  consume yet, and an internal transfer never leaves our own shelves. */
  const canIssue = kind === "deliveries";

  useEffect(() => {
    if (currentUser) setResponsibleId((current) => current || currentUser.id);
  }, [currentUser]);

  /* Only fetched for the one board that can issue stock, so a receipt never
     pays for a list it cannot use. A failed lookup leaves the picker empty and
     says so rather than taking the form down — the delivery itself is still
     perfectly creatable without an attribution. */
  useEffect(() => {
    /* Asked for every product on the document, so the toggle below only ever
       appears where batches are a real unit for that product. A failed lookup
       leaves the map empty and the toggle simply does not appear — the
       transfer is still perfectly creatable in units. */
    const ids = lines.map((l) => l.productId);
    if (ids.length === 0) return;
    let cancelled = false;
    void (async () => {
      try {
        const sizes = await fetchBatchSizes(ids);
        if (!cancelled) setBatchSizes((current) => ({ ...current, ...sizes }));
      } catch {
        // no toggle, no harm
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [lines]);

  useEffect(() => {
    if (!canIssue) return;
    let cancelled = false;
    void (async () => {
      const [s, r] = await Promise.all([
        fetchIssuableStudies().catch(() => []),
        fetchIssuableRooms().catch(() => []),
      ]);
      if (cancelled) return;
      setStudies(s);
      setRooms(r);
    })();
    return () => {
      cancelled = true;
    };
  }, [canIssue]);

  useEffect(() => {
    if (!picksFromStock || !locationId || lines.length === 0) return;
    let cancelled = false;
    const wanted = lines.map((l) => l.productId);

    void (async () => {
      const found: Record<string, Lot[]> = {};
      for (const productId of wanted) {
        try {
          const page = await fetchLots({
            productId,
            locationId,
            inStockOnly: true,
            size: 100,
          });
          found[productId] = page.items;
        } catch {
          // A product with no batches is the ordinary case, and a failed
          // lookup should not stop the form being filled in. The server still
          // decides at confirm.
          found[productId] = [];
        }
      }
      if (!cancelled) setLotsByProduct(found);
    })();

    return () => {
      cancelled = true;
    };
  }, [picksFromStock, locationId, lines, lines.length]);

  // Only worth a column when something on the document actually has batches.
  const showLotColumn =
    picksFromStock &&
    lines.some((l) => (lotsByProduct[l.productId] ?? []).length > 0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [locs, types] = await Promise.all([
        fetchStockLocations({ usage: "internal", includeShared: false }),
        fetchPickingTypes(),
      ]);
      setLocations(locs);

      const forThisKind = types.filter((t) => t.code === copy.code);
      setPickingTypes(forThisKind);
      /* The requested type wins, but only if it is real and of this direction
         — a stale or hand-edited URL must not raise a delivery against a
         receipt type. Otherwise the direction's first. */
      const requested = forThisKind.find((t) => t.id === requestedTypeId);
      setPickingTypeId(
        (current) => current || requested?.id || forThisKind[0]?.id || "",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load shelves.");
    } finally {
      setLoading(false);
    }
  }, [copy.code, requestedTypeId]);

  useEffect(() => {
    void load();
  }, [load]);

  /** Prefill the ends from the chosen operation type, and reset them when it
   *  changes — Odoo's own onchange on `picking_type_id`, and for the same reason:
   *  the type is what owns the defaults, so leaving a previous type's shelf
   *  behind would show one thing and mean another.
   *
   *  Leaving a field blank would make the server fall back to exactly these
   *  values anyway; showing the shelf it would pick is the honest version. */
  useEffect(() => {
    const chosen = pickingTypes.find((t) => t.id === pickingTypeId);
    if (!chosen) return;

    const src = copy.editableEnds.src
      ? chosen.default_location_src_id || locations[0]?.id || ""
      : "";
    if (copy.editableEnds.src) setLocationId(src);

    if (copy.editableEnds.dest) {
      setLocationDestId(
        chosen.default_location_dest_id ||
          // Never open with both ends on one shelf: that transfer moves nothing,
          // so the form would greet the operator with its own warning.
          locations.find((l) => l.id !== src)?.id ||
          locations[0]?.id ||
          "",
      );
    }
  }, [
    pickingTypeId,
    pickingTypes,
    locations,
    copy.editableEnds.src,
    copy.editableEnds.dest,
  ]);

  /** Listing people needs read on the `users` app, which is a separate grant
   *  from `inventory` — so this failing is ordinary, not broken. The field falls
   *  back to showing the current user, who is the answer nearly always. */
  useEffect(() => {
    let cancelled = false;
    listAllUsers()
      // /users/directory is not paginated — NAP-202 made listAllUsers return
      // the array directly, so there is no `.items` to unwrap.
      .then((rows) => {
        if (!cancelled) setUsers(rows);
      })
      .catch((err) => {
        if (!cancelled) setUserListError(userListErrorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /** Chosen "Study" or "Room", so this is an issue rather than a sale. */
  const issuesToConsumption = canIssue && issuedFor !== "customer";
  /* Read off the chosen mode rather than the raw state, so switching between
     modes cannot leave a stale id on the payload. Blank means absent — the
     field is simply not sent.

     One or the other, never both (NAP-214). A delivery goes to a customer, a
     study, or a room; recording a room alongside a study was a second question
     nobody was asking, and an optional field that is usually blank is a field
     that is usually noise. */
  const consumedStudyId = issuedFor === "study" ? studyId : "";
  const consumedRoomId = issuedFor === "room" ? roomId : "";

  /** An internal transfer moving stock onto the shelf it came from is a no-op,
   *  and the operator almost certainly meant something else. */
  const sameLocation =
    copy.editableEnds.src &&
    copy.editableEnds.dest &&
    Boolean(locationId) &&
    locationId === locationDestId;

  const peopleOptions = useMemo(() => responsibleOptions(users), [users]);

  const responsibleName = useMemo(() => {
    const match = users.find((u) => u.id === responsibleId);
    if (match) return match.full_name || match.email;
    if (currentUser && responsibleId === currentUser.id) {
      return currentUser.full_name || currentUser.email;
    }
    return null;
  }, [users, responsibleId, currentUser]);

  function addLine(productId: string, productName: string) {
    setLines((current) => {
      // Same product twice is a data-entry slip, not two demands — bump the
      // existing row instead of creating a duplicate the operator must merge.
      const existing = current.find((l) => l.productId === productId);
      if (existing) {
        return current.map((l) =>
          l.productId === productId
            ? { ...l, qty: String((Number(l.qty) || 0) + 1) }
            : l,
        );
      }
      return [
        ...current,
        { productId, productName, qty: "1", qtyUnit: "units" as const, lotId: "" },
      ];
    });
  }

  async function submit() {
    if (lines.length === 0) {
      setError("Add at least one product before creating this transfer.");
      setTab("operations");
      return;
    }
    if (sameLocation) {
      setError("Pick two different shelves — this transfer would not move anything.");
      return;
    }
    /* A half-answered issue would create a delivery to nobody: the goods leave
       the shelf and nothing records why. Caught here rather than by the server
       so the operator is told on the screen they are already looking at. */
    if (canIssue && issuedFor === "study" && !studyId) {
      setError("Pick the study this stock is for, or change who it is for.");
      return;
    }
    if (canIssue && issuedFor === "room" && !roomId) {
      setError("Pick the room this stock is for, or change who it is for.");
      return;
    }
    /* A receipt or a customer delivery with nobody on the other side showed
       as a dash on every board, with nothing to fill it in from later. The
       server refuses it too; asking here keeps the operator on this screen. */
    if (kind === "receipts" && !partner) {
      setError("Pick the vendor this receipt is from.");
      return;
    }
    if (kind === "deliveries" && !issuesToConsumption && !partner) {
      setError("Pick the customer this delivery is for, or issue it to a study or a room.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const created = await createTransfer(kind, {
        origin: origin.trim() || null,
        /* An issue has no counterparty: nobody is receiving these goods and no
           invoice is coming. Sending the partner anyway would put a name on a
           document that answers a different question. */
        partner_id: issuesToConsumption ? null : (partner?.id ?? null),
        user_id: responsibleId || null,
        scheduled_date: scheduledDate || null,
        picking_type_id: pickingTypeId || null,
        // Only the ends this direction owns are sent; the others are the
        // operation type's virtual counterparties and not ours to set.
        ...(copy.editableEnds.src ? { location_id: locationId || null } : {}),
        ...(copy.editableEnds.dest
          ? { location_dest_id: locationDestId || null }
          : {}),
        /* The attribution is asked once on the header and stamped on every
           line, because that is where the server keeps it — a backorder copies
           the move and the reason rides along, which it could not do from a
           document-level field. */
        moves: lines.map((l) => ({
          product_id: l.productId,
          product_uom_qty: l.qty || "0",
          // Only sent when it is actually batches — "units" is the server's
          // default and saying it explicitly would be noise on every line.
          ...(l.qtyUnit === "batches" ? { qty_unit: "batches" as const } : {}),
          ...(l.lotId ? { lot_id: l.lotId } : {}),
          ...(consumedStudyId ? { study_id: consumedStudyId } : {}),
          ...(consumedRoomId ? { room_id: consumedRoomId } : {}),
        })),
      });

      if (originFile) {
        /* Separately caught: the transfer is already saved by this point, so a
           rejected file must not read as "the transfer failed". Say what
           actually happened and let them retry the attachment on the document
           itself, where it can be replaced without redoing any of this. */
        try {
          await attachOriginDocument(kind, created.id, originFile);
        } catch (err) {
          setError(
            `${created.name} was created, but the source document was not attached: ${
              err instanceof Error ? err.message : "upload failed"
            }. You can attach it on the transfer.`,
          );
          setSaving(false);
          return;
        }
      }

      router.push(`/inventory/${kind}/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create the transfer.");
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  if (!perms.canCreate) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 py-24 text-center">
        <AlertCircle className="size-8 text-muted-foreground" />
        <p className="text-sm text-foreground">
          You don&apos;t have permission to create transfers.
        </p>
      </div>
    );
  }

  function locationSelect(
    id: string,
    label: string,
    value: string,
    onChange: (next: string) => void,
  ) {
    return (
      <Field label={label} htmlFor={id} required>
        <ErpSelect
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        >
          {locations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.complete_name ?? loc.name}
            </option>
          ))}
        </ErpSelect>
      </Field>
    );
  }

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        crumbs={[INVENTORY_CRUMB, { label: copy.crumb, href: copy.backHref }]}
        title={copy.heading}
        status={<StatusPill tone="warn">Not Saved</StatusPill>}
        actions={
          <>
            <GhostButton
              onClick={() => router.push(copy.backHref)}
              disabled={saving}
            >
              Cancel
            </GhostButton>
            <PrimaryButton onClick={() => void submit()} disabled={saving}>
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              {copy.submitLabel}
            </PrimaryButton>
          </>
        }
      />

      <div className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Odoo's header block: the counterparty and the ends on the left, the
            dates and the source document on the right. */}
        <FormSection columns={3} gutter={false}>
          {/* No counterparty on an internal transfer.
              
              Both ends are our own shelves, so there is nobody to receive from
              or deliver to — the field offered a vendor-or-customer picker on a
              document that has neither, and anything chosen there answered a
              question the transfer does not ask. Odoo leaves it off the internal
              form for the same reason. */}
          {/* What a delivery is for (NAP-213). Asked before the counterparty
              because it decides whether there IS one: a customer buys the
              goods, a study or a room consumes them. The lab's own framing —
              deliveries are mostly issues, and a customer sale is the
              exception. */}
          {canIssue && (
            <Field label="Deliver To" htmlFor="transfer-issued-for">
              <ErpSelect
                id="transfer-issued-for"
                value={issuedFor}
                onChange={(e) => {
                  const next = e.target.value as IssuedFor;
                  setIssuedFor(next);
                  /* Clear what the new mode cannot express, so a half-answered
                     switch cannot leave a stale id behind. */
                  if (next !== "study") setStudyId("");
                  if (next === "customer") setRoomId("");
                  if (next !== "customer") setPartner(null);
                }}
              >
                <option value="study">A study</option>
                <option value="room">A facility room</option>
                <option value="customer">A customer</option>
              </ErpSelect>
            </Field>
          )}

          {kind !== "internal-transfers" && !issuesToConsumption && (
            <Field label={copy.partnerLabel} htmlFor="transfer-partner" required>
              <PartnerCombobox
                inputId="transfer-partner"
                isVendor={kind === "receipts"}
                value={partner}
                onChange={setPartner}
              />
            </Field>
          )}

          {canIssue && issuedFor === "study" && (
            <Field label="Study" htmlFor="transfer-study" required>
              <ErpSelect
                id="transfer-study"
                value={studyId}
                onChange={(e) => setStudyId(e.target.value)}
                disabled={studies.length === 0}
              >
                {studies.length === 0 ? (
                  <option value="">No studies yet</option>
                ) : (
                  <>
                    <option value="">Select a study</option>
                    {studies.map((st) => (
                      <option key={st.id} value={st.id}>
                        {/* A study has no number until it is won, so the title
                            carries the line until then. */}
                        {st.study_number
                          ? `${st.study_number} — ${st.title}`
                          : st.title}
                      </option>
                    ))}
                  </>
                )}
              </ErpSelect>
            </Field>
          )}

          {canIssue && issuedFor === "room" && (
            <Field label="Facility room" htmlFor="transfer-room" required>
              <ErpSelect
                id="transfer-room"
                value={roomId}
                onChange={(e) => setRoomId(e.target.value)}
                disabled={rooms.length === 0}
              >
                {rooms.length === 0 ? (
                  <option value="">No rooms yet</option>
                ) : (
                  <>
                    <option value="">Select a room</option>
                    {rooms.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                  </>
                )}
              </ErpSelect>
            </Field>
          )}

          {/* Shown, not asked (NAP-214). The operator reached this form from a
              board that is already one operation type, so offering the choice
              again invited them to contradict the thing they just clicked.
              Still displayed, because which type a document runs through
              decides its reference series and its default shelves. */}
          <Field label="Operation Type">
            {pickingTypes.length === 0 ? (
              <span className="text-sm text-muted-foreground">
                No operation type for this direction
              </span>
            ) : (
              <span className="text-sm text-foreground">
                {(() => {
                  const t = pickingTypes.find((x) => x.id === pickingTypeId);
                  if (!t) return (
                    <span className="text-sm text-muted-foreground">Not set</span>
                  );
                  return t.warehouse_name
                    ? `${t.warehouse_name}: ${t.name}`
                    : t.name;
                })()}
              </span>
            )}
          </Field>

          {copy.editableEnds.src &&
            locationSelect(
              "transfer-location",
              copy.srcLabel,
              locationId,
              setLocationId,
            )}
          {copy.editableEnds.dest &&
            locationSelect(
              "transfer-location-dest",
              copy.destLabel,
              locationDestId,
              setLocationDestId,
            )}

          <Field label="Scheduled Date" htmlFor="transfer-date">
            <ErpInput
              id="transfer-date"
              type="date"
              value={scheduledDate}
              onChange={(e) => setScheduledDate(e.target.value)}
            />
          </Field>

          {/* A reference, the document itself, or both.
              
              Typing a number only works when the vendor quotes one. Plenty
              email a PDF instead, and the operator was left typing something
              approximate here and filing the real thing somewhere else, where
              the two drift apart. */}
          <Field
            label="Source Document"
            htmlFor="transfer-origin"
            help="Their order or delivery note reference, the document itself, or both."
          >
            <div className="space-y-2">
              {/* Not a purchase order's number: goods ordered on one are
                  received from the order, and the server refuses a hand-made
                  receipt naming it — it would never count as received. */}
              <ErpInput
                id="transfer-origin"
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
                placeholder="Delivery note"
                maxLength={128}
              />
              {originFile ? (
                <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/30 px-2.5 py-1.5 text-xs">
                  <Paperclip className="size-3.5 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate">
                    {originFile.name}
                  </span>
                  <button
                    type="button"
                    onClick={() => setOriginFile(null)}
                    aria-label="Remove the attached document"
                    className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-destructive"
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              ) : (
                <label className="flex w-fit cursor-pointer items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
                  <Paperclip className="size-3.5" />
                  Attach a file
                  <input
                    type="file"
                    className="sr-only"
                    /* A hint to the file picker, not a check. The server reads
                       the bytes with libmagic, so what is claimed here decides
                       nothing. */
                    accept="application/pdf,image/jpeg,image/png"
                    onChange={(e) =>
                      setOriginFile(e.target.files?.[0] ?? null)
                    }
                  />
                </label>
              )}
              <p className="text-[11px] text-muted-foreground">
                PDF or an image, up to 5 MB. Attached once the transfer is
                saved.
              </p>
            </div>
          </Field>
        </FormSection>

        {sameLocation && (
          <div className="flex items-center gap-2 border-b border-amber-500/30 bg-amber-500/5 px-6 py-2.5 text-[13px] text-amber-700 dark:text-amber-300">
            <AlertCircle className="size-3.5 shrink-0" />
            Source and destination are the same shelf, so nothing would move.
          </div>
        )}

        {/* Odoo's notebook. Operations is the work; Additional Info is the
            paperwork nobody needs open while counting boxes. */}
        <div
          role="tablist"
          aria-label="Transfer details"
          className="flex shrink-0 gap-5 border-b border-border bg-card px-6"
        >
          {(
            [
              ["operations", "Operations"],
              ["extra", "Additional Info"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              role="tab"
              id={`tab-${id}`}
              aria-selected={tab === id}
              aria-controls={`panel-${id}`}
              onClick={() => setTab(id)}
              className={cn(
                "-mb-px shrink-0 border-b-2 py-2.5 text-sm transition-colors",
                tab === id
                  ? "border-foreground font-medium text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "operations" ? (
          <div
            role="tabpanel"
            id="panel-operations"
            aria-labelledby="tab-operations"
            // Flush left, like the sections above and the saved transfer's
            // own page — no FormSection gutter here either.
            className="px-6 py-8"
          >
            <h2 className="mb-5 text-sm font-semibold text-foreground">Items</h2>

            {/* The search sits above the grid: adding is the first thing done
                on an empty document, and it was under the table where an empty
                state pointed at it from three lines away. */}
            <div className="mb-3 w-full max-w-sm">
              <ProductCombobox
                variantsOnly
                placeholder="Add a product…"
                onSelect={(result) => {
                  if (result.variant_id) {
                    addLine(result.variant_id, result.display_name);
                  }
                }}
              />
            </div>

            {/* Boxed and on the same grid as the product list, so a row reads
                the same here as it does everywhere else (item 12). */}
            <div className="overflow-x-auto rounded-md border border-border">
              <ListTable
                head={
                  <>
                    <Th className="w-12">No.</Th>
                    <Th>
                      Product
                      <span className="ml-0.5 text-destructive">*</span>
                    </Th>
                    <Th align="right" className="w-40">
                      {copy.qtyColumn}
                    </Th>
                    {showLotColumn && <Th className="w-56">Batch / Serial</Th>}
                    <Th className="w-12" />
                  </>
                }
              >
                  {lines.length === 0 ? (
                    <tr>
                      <td
                        colSpan={showLotColumn ? 5 : 4}
                        className="px-3 py-10 text-center text-[13px] text-muted-foreground"
                      >
                        No products yet. Add the first one with the search above.
                      </td>
                    </tr>
                  ) : (
                    lines.map((line, index) => (
                      <Tr key={line.productId}>
                        <Td className="text-[13px] tabular-nums text-muted-foreground">
                          {index + 1}
                        </Td>
                        <Td className="text-foreground">
                          {line.productName}
                        </Td>
                        <Td align="right">
                          <div className="flex items-center justify-end gap-1.5">
                            <ErpInput
                              type="number"
                              step="any"
                              min="0"
                              aria-label={`${copy.qtyColumn} quantity for ${line.productName}`}
                              value={line.qty}
                              onChange={(e) =>
                                setLines((current) =>
                                  current.map((l) =>
                                    l.productId === line.productId
                                      ? { ...l, qty: e.target.value }
                                      : l,
                                  ),
                                )
                              }
                              className="h-8 w-24 text-right"
                            />
                            {/* Units or batches (NAP-211). Only rendered for a
                                product that HAS a batch size — a toggle on one
                                that does not is a choice that does not exist,
                                and offering it only to 422 afterwards is the
                                mistake this endpoint was added to avoid. */}
                            {batchSizes[line.productId] && (
                              <ErpSelect
                                aria-label={`Quantity unit for ${line.productName}`}
                                value={line.qtyUnit}
                                onChange={(e) =>
                                  setLines((current) =>
                                    current.map((l) =>
                                      l.productId === line.productId
                                        ? {
                                            ...l,
                                            qtyUnit: e.target.value as
                                              | "units"
                                              | "batches",
                                          }
                                        : l,
                                    ),
                                  )
                                }
                                className="h-8 w-28"
                              >
                                <option value="units">units</option>
                                <option value="batches">batches</option>
                              </ErpSelect>
                            )}
                          </div>
                          {/* What the server will actually store. Shown while
                              typing, because "5 batches → 2500 units" is the
                              confirmation that stops a wrong order of
                              magnitude reaching the shelf. */}
                          {line.qtyUnit === "batches" &&
                            batchSizes[line.productId] &&
                            Number(line.qty) > 0 && (
                              <span className="mt-1 block text-[11px] text-muted-foreground">
                                {Number(line.qty) *
                                  Number(batchSizes[line.productId])}{" "}
                                units
                              </span>
                            )}
                        </Td>
                        {showLotColumn && (
                          <Td>
                            {(lotsByProduct[line.productId] ?? []).length === 0 ? (
                              <span className="text-xs text-muted-foreground">—</span>
                            ) : (
                              <ErpSelect
                                aria-label={`Batch or serial for ${line.productName}`}
                                value={line.lotId}
                                onChange={(e) =>
                                  setLines((current) =>
                                    current.map((l) =>
                                      l.productId === line.productId
                                        ? { ...l, lotId: e.target.value }
                                        : l,
                                    ),
                                  )
                                }
                                className="h-8"
                              >
                                {/* The default, and the honest description of
                                    what happens when nothing is chosen. */}
                                <option value="">Auto — earliest expiry</option>
                                {(lotsByProduct[line.productId] ?? []).map((lot) => (
                                  <option key={lot.id} value={lot.id}>
                                    {lot.name}
                                    {lot.expiration_date
                                      ? ` · exp ${lot.expiration_date}`
                                      : ""}
                                    {` · ${formatQty(lot.on_hand)} on hand`}
                                  </option>
                                ))}
                              </ErpSelect>
                            )}
                          </Td>
                        )}
                        <Td align="right">
                          <button
                            onClick={() =>
                              setLines((current) =>
                                current.filter((l) => l.productId !== line.productId),
                              )
                            }
                            aria-label={`Remove ${line.productName}`}
                            className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </Td>
                      </Tr>
                    ))
                  )}
              </ListTable>
            </div>

            {lines.length > 0 && (
              <p className="mt-3 text-[13px] tabular-nums text-muted-foreground">
                {lines.length} line{lines.length === 1 ? "" : "s"}
              </p>
            )}
          </div>
        ) : (
          <div
            role="tabpanel"
            id="panel-extra"
            aria-labelledby="tab-extra"
          >
            <FormSection gutter={false}>
              <Field
                label="Responsible"
                htmlFor="transfer-responsible"
                help={
                  userListError
                    ? `Defaulted to you. ${userListError}`
                    : "Who is answerable for getting this transfer done. Defaults to you."
                }
              >
                {users.length > 0 ? (
                  <ErpSelect
                    id="transfer-responsible"
                    value={responsibleId}
                    onChange={(e) => setResponsibleId(e.target.value)}
                  >
                    <option value="">— Nobody —</option>
                    {peopleOptions.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </ErpSelect>
                ) : (
                  // No list to pick from, but the current user is still the
                  // answer — show it as text rather than an empty control that
                  // reads as "there is nobody".
                  <ErpInput
                    id="transfer-responsible"
                    value={responsibleName ?? ""}
                    readOnly
                  />
                )}
              </Field>
            </FormSection>
          </div>
        )}
      </div>
    </div>
  );
}
