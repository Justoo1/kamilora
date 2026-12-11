"use client";

import {
  Fragment,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
} from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ArrowRight,
  MoreHorizontal,
  Paperclip,
  X,
  Loader2,
  CheckCircle2,
  Lock,
  LockOpen,
  RefreshCw,
  PackageCheck,
  Pencil,
  Plus,
  Trash2,
  Truck,
  Undo2,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { ShortfallTable } from "@/components/shared/ShortfallTable";
import { PartnerCombobox } from "@/components/shared/PartnerCombobox";
import { resolveUploadUrl } from "@/lib/uploads";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { Breadcrumbs, ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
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
  addTransferLine,
  addTransferMove,
  cancelTransfer,
  checkDeliveryAvailability,
  confirmDelivery,
  fetchStockLocations,
  fetchStockQuants,
  deleteTransferLine,
  deleteTransferMove,
  fetchTransfer,
  attachOriginDocument,
  receiveTransfer,
  announceStockAlerts,
  removeOriginDocument,
  returnTransfer,
  sendTransfer,
  undoReceiveTransfer,
  undoSendTransfer,
  unreserveDelivery,
  updateMoveLine,
  updateTransfer,
  updateTransferMove,
  validateTransfer,
  type BackorderShortfall,
  type StockLocation,
  type StockMove,
  type ReservationShortfall,
  type StockPicking,
  type TransferKind,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/** A return runs the other way, so it lives on the opposite board. */
const OPPOSITE_BOARD: Record<TransferKind, TransferKind> = {
  receipts: "deliveries",
  deliveries: "receipts",
  "internal-transfers": "internal-transfers",
};

/** What returning this transfer does, said as where the goods go — with the
 *  real vendor, customer or shelf whenever the document knows it. */
function returnAction(kind: TransferKind, picking: StockPicking): string {
  if (kind === "receipts") {
    return `Send back to ${picking.partner_name ?? (picking.return_of_id ? "where it came from" : "the vendor")}`;
  }
  if (kind === "deliveries") {
    // A customer took it; a study or a room consumed it off a shelf.
    return picking.partner_name
      ? `Take back from ${picking.partner_name}`
      : `Bring back to ${picking.location_name ?? "stock"}`;
  }
  return `Move back to ${picking.location_name ?? "where it came from"}`;
}

/** What this transfer does with its goods, as the imperative ("Issue") and the
 *  done-state column ("Issued").
 *
 *  A delivery is rarely shipped anywhere: most go to a study or a facility room
 *  that uses them up, and a return goes back to whoever sent it. So the word
 *  follows where the goods are going, which the document already knows — the
 *  study or room is on its lines, and a return points at its original. Other
 *  boards keep their one word. */
function transferWords(
  kind: TransferKind,
  picking: StockPicking,
  copy: { doneVerb: string; doneQtyColumn: string },
): { verb: string; done: string } {
  if (kind !== "deliveries") return { verb: copy.doneVerb, done: copy.doneQtyColumn };
  if (picking.return_of_id) return { verb: "Send back", done: "Sent Back" };
  if (picking.moves.some((m) => m.study_id || m.room_id) || picking.issued_for) {
    return { verb: "Issue", done: "Issued" };
  }
  return { verb: "Deliver", done: "Delivered" };
}

/** "Send back" → "Send Back", for a column header. */
function titleCase(words: string): string {
  return words.replace(/\b\w/g, (c) => c.toUpperCase());
}

/** The return banner, either side of the original's linked reference. */
function returnBannerLead(kind: TransferKind): string {
  if (kind === "deliveries") return "This sends";
  if (kind === "receipts") return "This brings";
  return "This moves";
}

function returnBannerTail(kind: TransferKind, picking: StockPicking): string {
  if (kind === "deliveries") {
    return `back to ${picking.partner_name ?? picking.location_dest_name ?? "where it came from"}.`;
  }
  return `back to ${picking.location_dest_name ?? "where it came from"}.`;
}

/** The entry a validation posted, opened in Accounting's journal-entry panel. */
function JournalEntryLink({ picking, canOpen }: { picking: StockPicking; canOpen: boolean }) {
  if (!canOpen || !picking.account_move_id) return <>{picking.account_move_name}</>;
  return (
    <Link
      href={`/accounting/journal-entries?entry=${picking.account_move_id}`}
      className="text-primary underline-offset-2 hover:underline"
      title="Open the journal entry"
    >
      {picking.account_move_name}
    </Link>
  );
}

/** The wording and the one structural difference between the two directions. */
const COPY: Record<
  TransferKind,
  {
    heading: string;
    backHref: string;
    doneQtyColumn: string;
    /** The action in the imperative — for buttons that name their consequence
     *  rather than their mechanism. */
    doneVerb: string;
    locationColumn: string;
    validatedBanner: string;
    /** Deliveries pick FROM our shelf; receipts land ON it. */
    editsSource: boolean;
    /** Who the transfer is with: a vendor in, a customer out (NAP-138). */
    partnerLabel: string;
    partnerEmpty: string;
    /** Header labels for the two ends. Named per direction for the same reason
     *  Odoo names them per direction: "Destination" means a shelf on a receipt
     *  and the customer's doorstep on a delivery. */
    srcLabel: string;
    destLabel: string;
    /** Which ends are the operator's to set. The other is the operation type's
     *  virtual counterparty — Vendors or Customers — and not ours to move. */
    editableEnds: { src: boolean; dest: boolean };
    /** Whether this board has a counterparty at all. An internal transfer
     *  moves between two of our own shelves, so there is nobody to receive
     *  from or deliver to and the picker answers a question it never asks. */
    hasPartner: boolean;
    /** Whether the batch is the operator's to type. Anything that takes goods
     *  off our own shelves picks its own batch by expiry when the document is
     *  actioned; a receipt cannot, because the goods are not here yet. */
    lotIsAutomatic: boolean;
    /** Whether a line shows both of its ends. Only an internal transfer moves
     *  between two shelves that are both ours, so it is the only board where a
     *  line has two real locations to name. Everywhere else the other end is
     *  the counterparty and repeating it on every row says nothing. */
    lineShowsBothEnds: boolean;
    /** Does a LINE get to name its own shelf, or does the header answer for
     *  every one of them?
     *
     *  A receipt's header already says where the goods are going, and the
     *  backend falls back to it for any line that does not override. Asking
     *  again on every row was the same question twice, and it was taking the
     *  width that the batch number and its date actually need. */
    lineShowsLocation: boolean;
  }
> = {
  receipts: {
    heading: "Receipts",
    backHref: "/inventory/receipts",
    doneQtyColumn: "Received",
    doneVerb: "Receive",
    locationColumn: "Destination",
    validatedBanner: "Validated. Stock is now on hand.",
    editsSource: false,
    partnerLabel: "Vendor",
    partnerEmpty: "No vendor",
    srcLabel: "Receive From",
    destLabel: "Destination Shelf",
    editableEnds: { src: false, dest: true },
    hasPartner: true,
    lotIsAutomatic: false,
    lineShowsBothEnds: false,
    // The header's Destination answers for every line. See the flag.
    lineShowsLocation: false,
  },
  deliveries: {
    heading: "Deliveries",
    backHref: "/inventory/deliveries",
    doneQtyColumn: "Delivered",
    doneVerb: "Deliver",
    locationColumn: "Picked From",
    validatedBanner: "Validated. Stock has left the warehouse.",
    editsSource: true,
    partnerLabel: "Customer",
    partnerEmpty: "No customer",
    srcLabel: "Pick From",
    destLabel: "Destination",
    editableEnds: { src: true, dest: false },
    hasPartner: true,
    lotIsAutomatic: true,
    lineShowsBothEnds: false,
    lineShowsLocation: true,
  },
  "internal-transfers": {
    heading: "Internal Transfers",
    backHref: "/inventory/internal-transfers",
    doneQtyColumn: "Moved",
    doneVerb: "Move",
    // Both ends are ours, so which one a LINE edits is a real choice rather than
    // the only option. It's the destination: the goods all come off the shelf
    // named on the header, and the per-line decision is where each one lands —
    // put-away. Changing where it came from is a header-level correction.
    locationColumn: "Destination",
    validatedBanner: "Validated. Stock has moved to its new shelf.",
    editsSource: false,
    partnerLabel: "Contact",
    partnerEmpty: "No contact",
    srcLabel: "Source Shelf",
    destLabel: "Destination Shelf",
    editableEnds: { src: true, dest: true },
    hasPartner: false,
    lotIsAutomatic: true,
    lineShowsBothEnds: true,
    lineShowsLocation: true,
  },
};

const inputCls =
  "w-full rounded-lg border border-border bg-card px-2 py-1 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

type TabId = "operations" | "extra";

function formatQty(value: string): string {
  const n = Number(value);
  return Number.isFinite(n) ? String(Number(n.toFixed(6))) : value;
}

/** One end of a line, as a cell. Pulled out because an internal transfer draws
 *  two of these side by side and every other board draws one, and having the
 *  same markup in both places is what keeps the columns aligned. */
/** The shelves worth offering as a SOURCE for one product.
 *
 *  Where it is, not everywhere it could be (NAP-214). Offering a shelf holding
 *  none of this product produces a line that can never be reserved and fails
 *  at validate — a long way from where the mistake was made.
 *
 *  Two deliberate softenings. A product we know nothing about (the lookup
 *  failed, or it has never been stocked) keeps the full list, because an
 *  operator who can choose nothing is worse off than one offered too much. And
 *  whatever the line already points at stays in the list even if it now holds
 *  none, so an existing document never renders a picker that cannot show its
 *  own value — the jsdom trap made real, where a select falls back to
 *  displaying its first option. */
function sourceLocations(
  all: StockLocation[],
  stockedAt: Record<string, Set<string>>,
  productId: string,
  current: string,
): StockLocation[] {
  const held = stockedAt[productId];
  if (!held || held.size === 0) return all;
  return all.filter((loc) => held.has(loc.id) || loc.id === current);
}

function LocationCell({
  label,
  product,
  name,
  value,
  readOnly,
  locations,
  onPick,
}: {
  label: string;
  product: string;
  name: string | null;
  value: string;
  readOnly: boolean;
  locations: StockLocation[];
  onPick: (id: string) => void;
}) {
  return (
    <Td className="py-3">
      {readOnly ? (
        <span className="text-muted-foreground">{name}</span>
      ) : (
        <select
          aria-label={`${label} shelf for ${product}`}
          value={value}
          onChange={(e) => onPick(e.target.value)}
          className={cn(inputCls, "max-w-xs")}
        >
          {locations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.complete_name ?? loc.name}
            </option>
          ))}
        </select>
      )}
    </Td>
  );
}

/** The attached source document, as something you can open.
 *
 *  `resolveUploadUrl` because local storage answers with a path relative to the
 *  API: dropped straight into `href` the browser would resolve it against the
 *  frontend and 404. `download` carries the name it was uploaded under — the
 *  stored one is a UUID, and the server serves every upload as an attachment
 *  anyway. */
function OriginDocumentLink({ picking }: { picking: StockPicking }) {
  const href = resolveUploadUrl(picking.origin_document);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      download={picking.origin_document_name ?? undefined}
      className="flex min-w-0 items-center gap-1.5 text-primary underline-offset-2 hover:underline"
    >
      <Paperclip className="size-3.5 shrink-0" />
      <span className="truncate">
        {picking.origin_document_name ?? "Source document"}
      </span>
    </a>
  );
}

/** Same shape the board uses, so a transfer reads the same on both screens. */
function formatDate(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString();
}

/** `<input type="date">` wants YYYY-MM-DD; the API sends a full timestamp. */
function toDateInput(value: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 10);
}

/** One label-over-value cell. The read side of every header field, so a
 *  read-only transfer lays out identically to an editable one. */
function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <div className="text-sm text-foreground">{children}</div>
    </div>
  );
}

/** A value that isn't set. Muted, so "nothing here" doesn't read as data. */
function Empty({ children }: { children: React.ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}

/** "Receive it", "Issue it" — and "Send it back", not "Send back it": a
 *  two-word verb takes the "it" between its words. */
export function verbIt(verb: string): string {
  const space = verb.indexOf(" ");
  return space < 0 ? `${verb} it` : `${verb.slice(0, space)} it${verb.slice(space)}`;
}

/** A button that is disabled for a reason says it on hover or focus. A
 *  disabled button fires no pointer events, so the tooltip hangs on a span
 *  around it. With no reason, the button is left as it is. */
function ExplainedWhenDisabled({
  reason,
  children,
}: {
  reason: string | null;
  children: React.ReactNode;
}) {
  if (!reason) return <>{children}</>;
  return (
    <TooltipProvider delayDuration={200}>
      <Tooltip>
        <TooltipTrigger asChild>
          <span tabIndex={0} aria-label={reason} className="inline-flex">
            {children}
          </span>
        </TooltipTrigger>
        <TooltipContent side="bottom">{reason}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function BackorderModal({
  open,
  shortfall,
  submitting,
  doneLabel,
  doneVerb,
  onClose,
  onChoose,
}: {
  open: boolean;
  shortfall: BackorderShortfall[];
  submitting: boolean;
  /** The grid's done-quantity column: "To Receive", "To Issue", … */
  doneLabel: string;
  /** "Receive", "Issue", "Deliver", "Send back" or "Move". */
  doneVerb: string;
  onClose: () => void;
  onChoose: (createBackorder: boolean) => void;
}) {
  /** The single shortfall row, when there is exactly one — the only case where
   *  the buttons can carry real figures rather than "the rest". */
  const only = shortfall.length === 1 ? shortfall[0] : null;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`${doneVerb} less than ordered?`}
    >
      <div className="space-y-4">
        {/* The question this asks is not "do you want a backorder" — it is
            "are you finishing this with less than was ordered", and the
            backorder is only what happens to the difference. Titling it the
            other way round asked about the footnote and buried the decision. */}
        <p className="text-sm text-muted-foreground">
          This will {doneVerb.toLowerCase()} what is on the document and close
          it. Less was handled than was ordered, so choose what happens to the
          difference.
        </p>
        <ShortfallTable
          labels={["Product", "Ordered", doneLabel, "Missing"]}
          rows={shortfall.map((s) => ({
            key: s.product_id,
            cells: [s.product_name, formatQty(s.demand), formatQty(s.done), formatQty(s.missing)],
          }))}
        />
        {/* Three choices, and the way out is one of them.
            
            Both buttons here used to validate — an irreversible act with no
            visible way to back out of it, since only Escape closed the prompt
            and nothing said so. Worse, the one labelled "No Backorder" read as
            "no, do not do this" and meant "ship it and write the rest off",
            which made the most likely misclick the destructive one.

            Each now names its consequence instead of its mechanism, and the
            outcome that loses the outstanding quantity says so. */}
        {/* Numbers where there is one product to put a number on.
            
            "Issue it and backorder the rest" says the shape of each outcome but
            leaves the operator to hold the figures in their head from the table
            above. "Issue 40, backorder 20" is the same sentence with the answer
            in it. Several products have no single pair of numbers, so those
            fall back to the wording.
            
            "cancel" and "backorder" rather than "drop" and "keep for later":
            they are the words on the paperwork and in the supplier
            conversation, so the button says what the operator will call it
            afterwards. */}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          {/* Not "Cancel": the page behind this already has one, and it
              cancels the *transfer* — the opposite of backing out of a prompt.
              Two buttons reading Cancel and meaning opposite things is the
              trap this modal was already setting once. */}
          {/* Outlined, not ghost. A borderless button beside two bordered
              ones reads as a caption, and the way out of an irreversible
              prompt is the one control that must never look like text. */}
          <Button
            variant="outline"
            size="sm"
            onClick={onClose}
            disabled={submitting}
          >
            Don&apos;t {doneVerb.toLowerCase()} yet
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => onChoose(false)}
            disabled={submitting}
            title="Nothing is left to chase — the outstanding quantity is written off"
          >
            {only
              ? `${doneVerb} ${formatQty(only.done)}, cancel ${formatQty(only.missing)}`
              : `${verbIt(doneVerb)} and cancel the rest`}
          </Button>
          <Button size="sm" onClick={() => onChoose(true)} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {only
              ? `${doneVerb} ${formatQty(only.done)}, backorder ${formatQty(only.missing)}`
              : `${verbIt(doneVerb)} and backorder the rest`}
          </Button>
        </div>
        <p className="text-[11px] text-muted-foreground">
          Backing out changes nothing — the transfer stays open exactly as it
          is.
        </p>
      </div>
    </Modal>
  );
}

export function TransferDetailContent({
  transferId,
  kind,
}: {
  transferId: string;
  kind: TransferKind;
}) {
  const router = useRouter();
  const perms = useAppPermissions("inventory");
  /* The posted entry lives in Accounting. Linked only for people who can open
     it there — anyone else would follow it straight to an access-denied page. */
  const canOpenEntry = useAppPermissions("accounting").canRead;
  const { state: authState } = useAuth();
  const copy = COPY[kind];

  const currentUser =
    authState.status === "authenticated" ? authState.user : null;

  const [picking, setPicking] = useState<StockPicking | null>(null);
  const [locations, setLocations] = useState<StockLocation[]>([]);
  /* Where each product on this document actually is, keyed by product id
     (NAP-214).

     The source picker used to offer every internal shelf in the warehouse,
     including the ones holding none of this product — picking one produced a
     line that could never be reserved and failed at validate, which is a long
     way from where the mistake was made.

     Only loaded for boards that take stock off our own shelves. A receipt is
     putting goods somewhere, and anywhere is legitimate. */
  const [stockedAt, setStockedAt] = useState<Record<string, Set<string>>>({});
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [userListError, setUserListError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [shortfall, setShortfall] = useState<BackorderShortfall[] | null>(null);
  // Separate from the backorder shortfall above, deliberately: that one is a
  // question the user must answer before anything commits, this one is a
  // statement of what could not be held after the reservation already ran
  // (NAP-189). Rendering them the same way would suggest a decision that is
  // not being asked for.
  const [held, setHeld] = useState<ReservationShortfall[] | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [attaching, setAttaching] = useState(false);
  /* What is in the Source Document box before it is saved on leaving it.
     Validate reads it, so a reference typed and Validate pressed straight
     away goes through in one click. Null until something is typed. */
  const [originDraft, setOriginDraft] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("operations");
  /* A saved transfer opens as a record to read, not a form to fill in — editing
   *  a Ready document moves reservations, so it stays a deliberate act.
   *
   *  A draft is the exception, and opens editable. It is an unfinished form by
   *  definition: nothing has been promised, nothing has moved, and the next
   *  thing anyone does with it is fill it in. Requiring a click to reach fields
   *  that only exist to be filled reads as the fields being broken — the batch
   *  and quantity on a draft receipt look like inputs and refuse to take input.
   *  Odoo opens drafts editable for the same reason. */
  const [editing, setEditing] = useState(false);
  /* Applied once per document, not on every render: pressing "Done Editing" on
   *  a draft must stick, and a reload after any save would otherwise flip the
   *  form straight back open under the operator. */
  const editModeSetFor = useRef<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, locs] = await Promise.all([
        fetchTransfer(kind, transferId),
        fetchStockLocations({ usage: "internal", includeShared: false }),
      ]);
      setPicking(p);
      setLocations(locs);

      if (COPY[kind].editableEnds.src) {
        /* One call per product on the document. A failed lookup leaves that
           product unrestricted rather than emptying its picker — an operator
           who cannot choose anything is worse off than one offered too much. */
        const byProduct: Record<string, Set<string>> = {};
        await Promise.all(
          Array.from(new Set(p.moves.map((m) => m.product_id))).map(
            async (productId) => {
              try {
                const quants = await fetchStockQuants({ productId });
                byProduct[productId] = new Set(
                  quants
                    .filter((q) => Number(q.quantity) > 0)
                    .map((q) => q.location_id),
                );
              } catch {
                // left absent on purpose — see above
              }
            },
          ),
        );
        setStockedAt(byProduct);
      }

    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load transfer.");
    } finally {
      setLoading(false);
    }
  }, [transferId, kind]);

  useEffect(() => {
    void load();
  }, [load]);

  /** Listing people needs read on the `users` app, a separate grant from
   *  `inventory` — so this failing is ordinary, not broken. The Responsible
   *  field falls back to naming whoever is stored on the transfer. */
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

  /** Whether this transfer *could* be edited at all. A validated or cancelled
   *  one never can — its stock has already moved. */
  const canEdit = Boolean(
    picking &&
      picking.state !== "done" &&
      picking.state !== "cancel" &&
      perms.canUpdate,
  );

  // Two separate gates: what the record allows, and what the user has asked
  // for. Read-only is the default even on a draft anyone may change.
  const readOnly = !canEdit || !editing;

  /* What this transfer's stock was consumed for (NAP-213), read off the moves
     rather than the header — that is where the server keeps it, so a backorder
     carries it too.
     
     Taken from the first move that has one. Every line on a document raised
     through the form shares the attribution, and a document assembled through
     the API with several is rare enough that naming the first is better than a
     list nobody can act on. */
  const issuedFor = (() => {
    const tagged = picking?.moves?.find((m) => m.study_label || m.room_label);
    // Untagged, the server still says when the goods are used up: an item
    // request with no study is issued for "Internal use".
    if (!tagged) return picking?.issued_for ?? null;
    // "NAP-8841 · Room 204" when both, either one alone otherwise.
    return [tagged.study_label, tagged.room_label].filter(Boolean).join(" · ");
  })();

  // A transfer that stops being editable (validated in another tab, say) must
  // not leave the page sitting in edit mode with live inputs.
  useEffect(() => {
    if (!canEdit) setEditing(false);
  }, [canEdit]);

  // Open a draft ready to fill in. Guarded by the id so it happens once per
  // document rather than on every refetch.
  useEffect(() => {
    if (!picking || !canEdit) return;
    if (editModeSetFor.current === picking.id) return;
    editModeSetFor.current = picking.id;
    if (picking.state === "draft") setEditing(true);
  }, [picking, canEdit]);

  const peopleOptions = useMemo(() => responsibleOptions(users), [users]);

  const responsibleName = useMemo(() => {
    if (!picking) return null;
    if (picking.user_name) return picking.user_name;
    const match = users.find((u) => u.id === picking.user_id);
    if (match) return match.full_name || match.email;
    if (currentUser && picking.user_id === currentUser.id) {
      return currentUser.full_name || currentUser.email;
    }
    return null;
  }, [picking, users, currentUser]);

  async function patchLine(
    lineId: string,
    changes: {
      qty_done?: string;
      unit_cost?: string;
      // Null clears the batch; a name sets it, creating it if new (NAP-186).
      lot_name?: string | null;
      // The date on the carton, for the batch on this line (NAP-209). Sent on
      // its own: the number goes on at the loading bay and the date is read a
      // minute later, so the two are separate edits to the same row.
      lot_expiration_date?: string | null;
      location_id?: string;
      location_dest_id?: string;
    },
  ) {
    if (!picking) return;
    setError(null);
    await track(
      (async () => {
        try {
          setPicking(await updateMoveLine(kind, picking.id, lineId, changes));
        } catch (err) {
          setError(
            err instanceof Error ? err.message : "Failed to save the line.",
          );
          // Re-read so the inputs can't drift from what the server holds.
          void load();
        }
      })(),
    );
  }

  /** Change what the document asks for.
   *
   *  Demand belongs to the move rather than its lines, so this is a different
   *  call from `patchLine` even though the two sit in adjacent columns. The
   *  server drags an untouched done figure along with the correction and leaves
   *  a deliberate one alone.
   */
  /* Line edits save on blur, and blur is what clicking a button causes.
   *
   *  So typing a batch number and pressing Validate started the save and ran
   *  the validation immediately after — the server was still holding the old
   *  line, and refused with "every line needs a lot" about a lot that had just
   *  been typed in front of it. The same race sits under Confirm and Send.
   *
   *  Every action that reads the document server-side waits for the edits
   *  already in flight. Tracked rather than counted: a rejected save has to
   *  clear the queue too, or the next action waits for something that will
   *  never finish. */
  const pendingSaves = useRef<Promise<unknown>[]>([]);

  function track<T>(work: Promise<T>): Promise<T> {
    pendingSaves.current = [...pendingSaves.current, work];
    void work.catch(() => {}).finally(() => {
      pendingSaves.current = pendingSaves.current.filter((p) => p !== work);
    });
    return work;
  }

  /** Settle everything in flight. Loops because a save can start while the
   *  previous batch is being awaited — an operator tabbing between fields
   *  produces exactly that. */
  async function flushSaves() {
    while (pendingSaves.current.length > 0) {
      await Promise.allSettled([...pendingSaves.current]);
    }
  }

  async function patchMove(moveId: string, product_uom_qty: string) {
    if (!picking) return;
    setError(null);
    await track(
      (async () => {
        try {
          setPicking(
            await updateTransferMove(kind, picking.id, moveId, {
              product_uom_qty,
            }),
          );
        } catch (err) {
          setError(
            err instanceof Error ? err.message : "Failed to save the demand.",
          );
          void load();
        }
      })(),
    );
  }

  /** Put a product on the document. */
  async function addProduct(variantId: string) {
    if (!picking) return;
    setError(null);
    try {
      setPicking(
        await addTransferMove(kind, picking.id, {
          product_id: variantId,
          // One, because the operator is about to say how many. Zero would
          // read as a decision rather than a starting point.
          product_uom_qty: "1",
        }),
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to add the product.",
      );
    }
  }

  async function removeProduct(moveId: string, productName: string) {
    if (!picking) return;
    setError(null);
    try {
      setPicking(await deleteTransferMove(kind, picking.id, moveId));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : `Failed to remove ${productName}.`,
      );
    }
  }

  /* The batch being added under a product: one delivery of one product that
     came as two or more batches, each with its own date. Held here until Add,
     because the server refuses a line without a quantity and a half-typed row
     should not exist anywhere but on screen. */
  const [newBatch, setNewBatch] = useState<{
    moveId: string;
    qty: string;
    lot: string;
    expires: string;
  } | null>(null);
  const [addingBatch, setAddingBatch] = useState(false);

  function startNewBatch(move: StockMove) {
    setError(null);
    const done = move.move_lines.reduce((sum, l) => sum + Number(l.qty_done), 0);
    const left = Number(move.product_uom_qty) - done;
    setNewBatch({
      moveId: move.id,
      // A serial is one item. Otherwise offer what is still missing, and leave
      // it blank when the line already holds everything: the server takes the
      // new batch out of it, and only the operator knows how much that is.
      qty: move.tracking === "serial" ? "1" : left > 0 ? formatQty(String(left)) : "",
      lot: "",
      expires: "",
    });
  }

  async function saveNewBatch(move: StockMove) {
    if (!picking || !newBatch || addingBatch) return;
    // A figure typed into the first line a moment ago decides how much of the
    // new batch has to come out of it.
    await flushSaves();
    setAddingBatch(true);
    setError(null);
    try {
      setPicking(
        await addTransferLine(kind, picking.id, move.id, {
          qtyDone: newBatch.qty,
          lotName: newBatch.lot.trim(),
          lotExpirationDate: newBatch.expires || undefined,
          splitFromLineId: move.move_lines[0]?.id,
        }),
      );
      setNewBatch(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to add the batch.",
      );
    } finally {
      setAddingBatch(false);
    }
  }

  async function removeBatch(lineId: string) {
    if (!picking) return;
    setError(null);
    try {
      setPicking(await deleteTransferLine(kind, picking.id, lineId));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to remove the batch.",
      );
    }
  }

  /** Save one header field. The pickers only offer eligible values, but the
   *  server is the rule — a 422 here surfaces as the error banner rather than
   *  being swallowed.
   *
   *  No reload on failure: the save failed, so `picking` still holds the stored
   *  value and the control already shows it. Re-reading would only clear the
   *  message explaining why the change was refused. */
  async function saveHeader(
    changes: Parameters<typeof updateTransfer>[2],
    what: string,
  ) {
    if (!picking) return;
    setError(null);
    try {
      setPicking(await updateTransfer(kind, picking.id, changes));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : `Failed to save the ${what}.`,
      );
    }
  }

  async function runValidate(createBackorder?: boolean) {
    if (!picking) return;
    // A batch typed a moment ago is still on its way to the server.
    await flushSaves();
    setValidating(true);
    setError(null);
    try {
      const result = await validateTransfer(kind, picking.id, createBackorder);
      if (result.status === "backorder_required") {
        // Nothing was committed — raise the prompt and wait for an answer.
        setShortfall(result.shortfall);
        return;
      }
      setShortfall(null);
      // The document is closed: nothing is held any more, so a leftover
      // "not everything could be held" would describe a transfer that is gone.
      setHeld(null);
      if (result.picking) setPicking(result.picking);
      setBanner(
        result.backorder
          ? `Validated. Backorder ${result.backorder.name} created for the shortfall.`
          : copy.validatedBanner,
      );
      // Stock left a shelf: say if anything is now running low (2026-10-20).
      if (kind !== "receipts") void announceStockAlerts(picking.moves.map((m) => m.product_id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to validate.");
    } finally {
      setValidating(false);
    }
  }

  async function runCancel() {
    if (!picking) return;
    setValidating(true);
    setError(null);
    try {
      setPicking(await cancelTransfer(kind, picking.id));
      setHeld(null);
      setBanner("Cancelled. Nothing was moved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel.");
    } finally {
      setValidating(false);
    }
  }

  /** Confirm and Check availability both run the same reservation pass and
   *  differ only in what they say, so they share a handler (NAP-189). */
  async function runReserve(
    action: (id: string) => Promise<{
      picking: StockPicking;
      shortfall: ReservationShortfall[];
      fully_reserved: boolean;
    }>,
    said: string,
  ) {
    if (!picking) return;
    await flushSaves();
    setValidating(true);
    setError(null);
    try {
      const result = await action(picking.id);
      setPicking(result.picking);
      // Kept even when empty is wrong — an empty list means everything is held,
      // and leaving a stale shortfall on screen would say the opposite.
      setHeld(result.fully_reserved ? null : result.shortfall);
      setBanner(
        result.fully_reserved
          ? said
          : "Held what was available. The rest is short — see below.",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    } finally {
      setValidating(false);
    }
  }

  async function runUnreserve() {
    if (!picking) return;
    setValidating(true);
    setError(null);
    try {
      setPicking(await unreserveDelivery(picking.id));
      setHeld(null);
      setBanner("Stock released. The delivery is back to draft.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to release.");
    } finally {
      setValidating(false);
    }
  }

  /** One handler for all four transit actions — they differ only in which
   *  call they make and what they say afterwards (NAP-188). */
  async function runTransit(
    action: (id: string) => Promise<typeof picking>,
    said: string,
  ) {
    if (!picking) return;
    await flushSaves();
    setValidating(true);
    setError(null);
    /* The last action's success line is not about this one. Leaving it up put
       "Sent. Stock is in transit." above the error from a failed Undo send,
       which reads as the undo having sent the goods again. */
    setBanner(null);
    try {
      setPicking(await action(picking.id));
      setBanner(said);
      // Sending takes the goods off their shelf.
      if (action === sendTransfer) void announceStockAlerts(picking.moves.map((m) => m.product_id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    } finally {
      setValidating(false);
    }
  }

  /** Attach or replace the source document. */
  async function attachDocument(file: File) {
    if (!picking) return;
    setAttaching(true);
    setError(null);
    setBanner(null);
    try {
      setPicking(await attachOriginDocument(kind, picking.id, file));
      setBanner(`Attached ${file.name}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That file was not accepted.");
    } finally {
      setAttaching(false);
    }
  }

  async function detachDocument() {
    if (!picking) return;
    setAttaching(true);
    setError(null);
    setBanner(null);
    try {
      setPicking(await removeOriginDocument(kind, picking.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove it.");
    } finally {
      setAttaching(false);
    }
  }

  async function runReturn() {
    if (!picking) return;
    setValidating(true);
    setError(null);
    try {
      const created = await returnTransfer(kind, picking.id);
      // The return runs in the opposite direction, so its board is decided by
      // what came back — not by the board we are standing on.
      const board =
        created.picking_type_code === "incoming"
          ? "receipts"
          : created.picking_type_code === "outgoing"
            ? "deliveries"
            : "internal-transfers";
      router.push(`/inventory/${board}/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open a return.");
      setValidating(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  if (!picking) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 py-24 text-center">
        <AlertCircle className="size-8 text-destructive" />
        <p className="text-sm text-foreground">{error ?? "Transfer not found."}</p>
      </div>
    );
  }

  // Show the batch column only when something on this transfer is tracked.
  // A warehouse that never uses lots should not carry an empty column on
  // every transfer (NAP-186).
  const hasTrackedLines = picking.moves.some(
    (m) => (m.tracking ?? "none") !== "none",
  );

  const isDone = picking.state === "done";
  // A return runs the other way from its kind: a receipt that returns a
  // delivery comes back from a customer, and a delivery that returns a receipt
  // goes back to a vendor. Labelling a customer "Vendor" misreads the document.
  const isReturn = Boolean(picking.return_of_id);
  /* An issue to a study or a room (NAP-213) has nobody on the other side: the
     goods are used up, not sold. So there is no customer to name, and the far
     end reads as the study or room rather than the shared Customers endpoint
     the header still points at — which only ever meant "not ours". A return of
     an issue is the same thing the other way round, so its Receive From end
     names the study or room too. */
  const consumedBy = kind === "internal-transfers" ? null : issuedFor;
  // The purchase order a receipt (or its backorder) was raised from.
  const fromOrder = picking.purchase_order_id ? (
    <Link
      href={`/purchase/orders/${picking.purchase_order_id}`}
      className="font-mono text-primary hover:underline"
    >
      {picking.purchase_order_name ?? picking.origin ?? "Purchase order"}
    </Link>
  ) : null;
  /* A receipt names where its goods came from before it is validated (Nii,
     2026-10-22): a reference or the file. Not when it is created — the
     paperwork may still be on its way. One raised from a purchase order
     carries the order's number, a backorder its original's, a customer
     return the delivery's. */
  const needsSource =
    kind === "receipts" &&
    !(originDraft ?? picking.origin ?? "").trim() &&
    !picking.origin_document;
  const srcName =
    consumedBy && kind === "receipts" ? consumedBy : picking.location_name;
  const destName =
    consumedBy && kind === "deliveries" ? consumedBy : picking.location_dest_name;
  const partnerLabel =
    isReturn && kind === "receipts"
      ? "Customer"
      : isReturn && kind === "deliveries"
        ? "Vendor"
        : copy.partnerLabel;
  const partnerIsVendor = kind === "receipts" ? !isReturn : kind === "deliveries" && isReturn;
  /* The done-quantity column, in the tense the document is actually in.
   *
   *  It read "Shipped" from the moment a delivery was created, so a Ready
   *  delivery holding 100 announced 100 shipped — of goods still on the shelf.
   *  The figure is what *will* move until validation writes it, and only after
   *  that is the past tense true.
   *
   *  Not "Quantity": the operator is answering how much goes out, and a column
   *  that says so is worth more than one that avoids the question. The verb
   *  itself follows where a delivery's goods go — see `transferWords`. */
  const words = transferWords(kind, picking, copy);
  const doneColumn = isDone ? words.done : `To ${titleCase(words.verb)}`;
  const isCancelled = picking.state === "cancel";
  // A delivery is the only thing that holds stock (NAP-189): an internal
  // transfer already parks its stock somewhere visible while it travels, and a
  // receipt has nothing to hold yet.
  const reserves = kind === "deliveries" && !isDone && !isCancelled;
  const isConfirmed = picking.state === "confirmed";
  const isTwoStep = picking.two_step === true;
  const inTransit = picking.state === "in_transit";

  /* Where the goods park on the way. Taken off the send leg rather than
     hardcoded, because it is a seeded location and could be renamed. */
  const transitName =
    picking.moves.find((m) => m.transit_leg === "send")?.move_lines[0]
      ?.location_dest_name ?? "In transit";

  /* Which stop the goods have reached: 0 still on the source shelf, 1 parked
     in transit, 2 arrived. Drives the strip above the table. */
  const journeyAt = isDone ? 2 : inTransit ? 1 : 0;

  /** The rows worth showing on a two-step transfer.
   *
   *  A two-step transfer holds a `send` move and a `receive` move per product,
   *  and every undo adds a reversal move plus a fresh draft leg beside them.
   *  Rendering `picking.moves` whole therefore listed the same product two,
   *  three or four times — one row per leg — with nothing saying which was
   *  which or which one the next button would act on.
   *
   *  Only one leg is ever actionable, so only one leg is shown, and it is the
   *  same set the server acts on: the draft moves of the current leg. Once
   *  done, the receive legs that actually landed the goods. The full journey
   *  lives in the strip above the table and in Product Moves; it does not need
   *  to be spelled out as duplicate rows. */
  const visibleMoves = (() => {
    if (!isTwoStep) return picking.moves;
    const leg = journeyAt === 0 ? "send" : "receive";
    const onLeg = picking.moves.filter((m) => m.transit_leg === leg);
    const actionable = onLeg.filter((m) =>
      isDone ? m.state === "done" : m.state === "draft",
    );
    /* A cancelled transfer has neither, and an empty table reads as a
       transfer with no products on it at all. */
    if (actionable.length > 0) return actionable;
    return onLeg.length > 0 ? onLeg : picking.moves;
  })();

  /** One end of the transfer. Editable only when this direction owns that end —
   *  the other is a virtual counterparty (Vendors, Customers) that isn't a shelf
   *  anyone can pick, and `locations` deliberately doesn't contain it. */
  function headerLocation(
    id: string,
    label: string,
    editable: boolean,
    value: string,
    name: string | null,
    onChange: (next: string) => void,
  ) {
    if (readOnly || !editable) {
      return <Field label={label}>{name ?? <Empty>Not set</Empty>}</Field>;
    }
    return (
      <div className="grid gap-1.5">
        <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
          {label}
        </label>
        <select
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={cn(inputCls, "h-9")}
        >
          {locations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.complete_name ?? loc.name}
            </option>
          ))}
        </select>
      </div>
    );
  }

  /* Which products a batch can be added under, and the row that takes it.
     Receipts only: everything else picks its batches by expiry, and splits a
     line itself when one batch runs short. */
  const canSplit = (move: StockMove) =>
    !readOnly && !copy.lotIsAutomatic && (move.tracking ?? "none") !== "none";
  const batchUnit = (move: StockMove) =>
    move.tracking === "serial" ? "serial" : "batch";

  /** The batch being typed under a product, laid out on the same grid as the
   *  lines above it so the quantity sits under the done column and the
   *  number under Batch. */
  function newBatchRow(move: StockMove) {
    const draft = canSplit(move) && newBatch?.moveId === move.id ? newBatch : null;
    if (!draft) return null;
    const unit = batchUnit(move);
    return (
      <Tr key={`new-${move.id}`} className="bg-primary/5 hover:bg-primary/5">
        <Td className="py-3 text-xs text-muted-foreground">
          New {unit}
        </Td>
        <Td />
        <Td align="right" className="py-3">
          <Input
            type="number"
            step="any"
            min="0"
            aria-label={`Quantity in the new ${unit} of ${move.product_name}`}
            value={draft.qty}
            disabled={unit === "serial"}
            onChange={(e) =>
              setNewBatch({ ...draft, qty: e.target.value })
            }
            className="h-7 w-24 ml-auto text-right text-xs"
          />
        </Td>
        {kind === "receipts" && <Td />}
        {reserves && <Td />}
        <Td className="py-3">
          <div className="flex items-center gap-2 whitespace-nowrap">
            <Input
              autoFocus
              aria-label={`Number of the new ${unit} of ${move.product_name}`}
              placeholder={unit === "serial" ? "Serial number" : "Batch number"}
              value={draft.lot}
              onChange={(e) =>
                setNewBatch({ ...draft, lot: e.target.value })
              }
              onKeyDown={(e) => {
                if (e.key === "Enter") void saveNewBatch(move);
                if (e.key === "Escape") setNewBatch(null);
              }}
              className="h-7 w-32 text-xs"
            />
            <label className="flex items-center gap-1.5">
              <span className="text-[11px] text-muted-foreground">
                Expires
              </span>
              <Input
                type="date"
                aria-label={`Expiry date of the new ${unit} of ${move.product_name}`}
                value={draft.expires}
                onChange={(e) =>
                  setNewBatch({ ...draft, expires: e.target.value })
                }
                className="h-7 w-32 text-xs"
              />
            </label>
          </div>
          {/* Under the fields rather than beside them, where the
              row has no room left for them without scrolling. */}
          <div className="mt-2 flex items-center gap-2">
            <Button
              size="sm"
              className="h-7 text-xs"
              disabled={
                addingBatch ||
                !draft.lot.trim() ||
                !(Number(draft.qty) > 0)
              }
              onClick={() => void saveNewBatch(move)}
            >
              {addingBatch && (
                <Loader2 className="size-3 animate-spin" />
              )}
              Add {unit}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-7 text-xs"
              onClick={() => setNewBatch(null)}
            >
              Cancel
            </Button>
          </div>
        </Td>
        {copy.lineShowsBothEnds ? (
          <>
            <Td />
            <Td />
          </>
        ) : (
          copy.lineShowsLocation && <Td />
        )}
        <Td />
      </Tr>
    );
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <div className="flex min-w-0 items-center gap-1.5 text-sm">
            <Breadcrumbs
              trail={[INVENTORY_CRUMB, { label: copy.heading, href: copy.backHref }]}
              current={
                <h1 aria-current="page" className="truncate font-semibold text-foreground">
                  {picking.name}
                </h1>
              }
            />
            <StatusPill
              tone={
                picking.state === "done"
                  ? "good"
                  : picking.state === "cancel"
                    ? "neutral"
                    : picking.state === "draft"
                      ? "warn"
                      : "info"
              }
            >
              {picking.state === "done"
                ? "Validated"
                : picking.state === "cancel"
                  ? "Cancelled"
                  : picking.state === "draft"
                    ? "Draft"
                    : picking.state === "in_transit"
                      ? "In transit"
                      : "Ready"}
            </StatusPill>
          </div>
          <p className="truncate text-[13px] text-muted-foreground">
            {srcName} → {destName}
            {picking.backorder_name &&
              ` · backorder of ${picking.backorder_name}`}
            {/* The audit trail, in the direction an operator needs it
                (NAP-140): from the document to the money it moved. */}
            {picking.account_move_name && (
              <>
                {" "}
                · posted as <JournalEntryLink picking={picking} canOpen={canOpenEntry} />
              </>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {canEdit && (
            <Button
              variant={editing ? "default" : "outline"}
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => setEditing((on) => !on)}
            >
              {editing ? (
                <CheckCircle2 className="size-3.5" />
              ) : (
                <Pencil className="size-3.5" />
              )}
              {editing ? "Done Editing" : "Edit"}
            </Button>
          )}
          {/* A two-step transfer travels in legs, so Validate is replaced by
              Send and Receive — offering both would imply a choice that does
              not exist (NAP-188). */}
          {isTwoStep && perms.canUpdate && !isCancelled && (
            <>
              {inTransit ? (
                <>
                  <Button
                    size="sm"
                    className="h-8 gap-1.5 text-xs"
                    onClick={() =>
                      void runTransit(receiveTransfer, "Received. Stock is on the destination shelf.")
                    }
                    disabled={validating}
                  >
                    <PackageCheck className="size-3.5" />
                    Receive
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-8 gap-1.5 text-xs"
                    onClick={() =>
                      void runTransit(undoSendTransfer, "Send undone. Stock is back where it started.")
                    }
                    disabled={validating}
                  >
                    <Undo2 className="size-3.5" />
                    Undo send
                  </Button>
                </>
              ) : isDone ? (
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8 gap-1.5 text-xs"
                  onClick={() =>
                    void runTransit(undoReceiveTransfer, "Receipt undone. Stock is back in transit.")
                  }
                  disabled={validating}
                >
                  <Undo2 className="size-3.5" />
                  Undo receive
                </Button>
              ) : (
                <Button
                  size="sm"
                  className="h-8 gap-1.5 text-xs"
                  onClick={() =>
                    void runTransit(sendTransfer, "Sent. Stock is in transit.")
                  }
                  disabled={validating}
                >
                  <Truck className="size-3.5" />
                  Send
                </Button>
              )}
            </>
          )}
          {/* Confirm is what holds the stock, and it is what makes `confirmed`
              reachable at all — the state existed from the start with nothing
              able to set it, exactly as `cancel` was before NAP-183. */}
          {reserves && perms.canUpdate && !isConfirmed && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 gap-1.5 text-xs"
              onClick={() =>
                void runReserve(confirmDelivery, "Confirmed. The stock is held.")
              }
              disabled={validating}
            >
              <Lock className="size-3.5" />
              Confirm
            </Button>
          )}
          {reserves && perms.canUpdate && isConfirmed && (
            <>
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                onClick={() =>
                  void runReserve(
                    checkDeliveryAvailability,
                    "Everything is held.",
                  )
                }
                disabled={validating}
              >
                <RefreshCw className="size-3.5" />
                Check availability
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                onClick={() => void runUnreserve()}
                disabled={validating}
              >
                <LockOpen className="size-3.5" />
                Release
              </Button>
            </>
          )}
          {/* `!isCancelled` matters now that cancel is reachable (NAP-183).
              The server has always refused to validate a cancelled transfer;
              until this state could be set, the button could never appear on
              one. */}
          {!isTwoStep && !isDone && !isCancelled && perms.canUpdate && (
            <ExplainedWhenDisabled
              reason={needsSource ? "Add the source document first: its reference or the file." : null}
            >
              <Button
                size="sm"
                className="h-8 gap-1.5 text-xs"
                onClick={() => void runValidate()}
                disabled={validating || needsSource}
              >
                {validating ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <PackageCheck className="size-3.5" />
                )}
                Validate
              </Button>
            </ExplainedWhenDisabled>
          )}
          {/* Cancel is for a transfer where nothing has happened yet; Return is
              for one where everything has. They are never both offered, because
              the state that makes one right makes the other wrong. */}
          {!isDone && !isCancelled && perms.canUpdate && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 gap-1.5 text-xs"
              onClick={() => void runCancel()}
              disabled={validating}
            >
              <XCircle className="size-3.5" />
              Cancel
            </Button>
          )}
          {/* Behind ⋯ rather than a "Return" button, which read as "go back
              to the previous page". The item says where the goods go, and
              greys out with the reason when nothing is left to send back. */}
          {isDone && perms.canCreate && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8 w-8 p-0"
                  aria-label="More actions"
                  title="More actions"
                  disabled={validating}
                >
                  <MoreHorizontal className="size-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-72">
                <DropdownMenuItem
                  className="items-start"
                  disabled={!picking.returnable}
                  onSelect={() => void runReturn()}
                >
                  <Undo2 className="mt-0.5" />
                  <span className="flex flex-col gap-0.5">
                    <span className="text-[13px] font-medium text-foreground">
                      {returnAction(kind, picking)}
                    </span>
                    <span className="text-[11px] leading-snug text-muted-foreground">
                      {picking.returnable
                        ? "Opens a draft for these items. Nothing moves until you validate it."
                        : picking.pending_return_name
                          ? `Everything here is already on return ${picking.pending_return_name}, still a draft.`
                          : "Everything here has already been returned."}
                    </span>
                  </span>
                </DropdownMenuItem>
                {!picking.returnable && picking.pending_return_id && (
                  <DropdownMenuItem
                    onSelect={() =>
                      router.push(
                        `/inventory/${OPPOSITE_BOARD[kind]}/${picking.pending_return_id}`,
                      )
                    }
                  >
                    <ArrowRight />
                    Open {picking.pending_return_name}
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          {isDone && (
            <span className="flex items-center gap-1.5 rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
              <CheckCircle2 className="size-3.5" />
              Done
            </span>
          )}
          {inTransit && (
            <span className="flex items-center gap-1.5 rounded-full bg-indigo-100 px-2.5 py-1 text-xs font-medium text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300">
              <Truck className="size-3.5" />
              {formatQty(picking.qty_in_transit)} in transit
            </span>
          )}
          {isCancelled && (
            <span className="flex items-center gap-1.5 rounded-full bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground">
              <XCircle className="size-3.5" />
              Cancelled
            </span>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {/* Said on the return itself, while it can still change: what it
            sends back and that a partial return is a matter of editing the
            quantities before validating. */}
        {picking.return_of_id && !isDone && !isCancelled && (
          <div className="mb-5 flex items-start gap-2 rounded-lg border border-blue-500/30 bg-blue-500/5 px-4 py-3 text-sm text-blue-700 dark:text-blue-300">
            <Undo2 className="mt-0.5 size-4 shrink-0" />
            <span>
              {returnBannerLead(kind)}{" "}
              <Link
                href={`/inventory/${OPPOSITE_BOARD[kind]}/${picking.return_of_id}`}
                className="font-medium underline underline-offset-2"
              >
                {picking.return_of_name}
              </Link>{" "}
              {returnBannerTail(kind, picking)} Change the quantities if only part is
              going back, then Validate.
            </span>
          </div>
        )}
        {banner && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 mb-5 text-sm text-emerald-700 dark:text-emerald-300">
            <CheckCircle2 className="size-4 shrink-0" />
            {banner}
          </div>
        )}
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {held && held.length > 0 && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 mb-5 text-xs text-amber-700 dark:text-amber-300">
            <div className="flex items-center gap-2 font-medium">
              <AlertCircle className="size-3.5 shrink-0" />
              Not everything could be held
            </div>
            <ul className="mt-2 space-y-1 pl-5 list-disc">
              {held.map((row) => (
                <li key={`${row.product_id}-${row.location_name ?? ""}`}>
                  {/* Through the same formatter the table uses. These are
                      counts of things — vials, boxes — and printing them as
                      40.000000 makes a shortage look like a rounding error. */}
                  {row.product_name} — held {formatQty(row.reserved)} of{" "}
                  {formatQty(row.wanted)}, short {formatQty(row.short_by)}
                  {row.location_name ? ` at ${row.location_name}` : ""}
                </li>
              ))}
            </ul>
            <p className="mt-2">
              The delivery is confirmed for what is here. Press Check
              availability once more stock arrives.
            </p>
          </div>
        )}

        {editing && (
          <div className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-2.5 mb-5 text-xs text-amber-700 dark:text-amber-300">
            <Pencil className="size-3.5 shrink-0" />
            Editing. Each change is saved as you make it — press Done Editing to
            go back to reading.
          </div>
        )}

        {/* The whole record, not just the counterparty: Odoo's header block,
            with the ends and the dates an operator needs to answer "what is
            this transfer, and when was it meant to happen". */}
        <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 max-w-4xl">
          <Field label="Reference">
            <span className="font-medium">{picking.name}</span>
          </Field>

          {/* What the stock was consumed for (NAP-213), read off the lines.
              Shown only when there is one — a column or a permanently blank
              field would be noise on the ordinary delivery, which is for a
              customer and has neither.

              Read-only here on purpose: the attribution is stamped on every
              move at creation, so changing it on the document would have to
              rewrite each line, and a half-rewritten one is worse than an
              unchangeable one. Cancel and re-raise instead. */}
          {/* On an issue the study or room is the destination itself (below),
              so it is not named twice. */}
          {issuedFor && !consumedBy && (
            <Field label="Issued for">
              <span className="font-medium">{issuedFor}</span>
            </Field>
          )}

          {/* Hidden outright on an internal transfer, the same as on its form
              (and the same as Odoo): both ends are our own shelves, so a
              vendor-or-customer picker there answers nothing. */}
          {/* Nor on an issue: nobody buys what a study or a room uses up. */}
          {/* A receipt from a purchase order keeps the order's vendor. */}
          {!copy.hasPartner || consumedBy ? null : readOnly || fromOrder ? (
            <Field label={partnerLabel}>
              {picking.partner_name ?? <Empty>{copy.partnerEmpty}</Empty>}
            </Field>
          ) : (
            <div className="grid gap-1.5">
              <label
                htmlFor="transfer-partner"
                className="text-xs font-medium text-muted-foreground"
              >
                {partnerLabel}
              </label>
              <PartnerCombobox
                inputId="transfer-partner"
                isVendor={partnerIsVendor}
                value={
                  picking.partner_id
                    ? { id: picking.partner_id, name: picking.partner_name ?? "" }
                    : null
                }
                onChange={(partner) =>
                  void saveHeader(
                    { partner_id: partner?.id ?? null },
                    partnerLabel.toLowerCase(),
                  )
                }
              />
            </div>
          )}

          {headerLocation(
            "transfer-location",
            copy.srcLabel,
            copy.editableEnds.src,
            picking.location_id,
            srcName,
            (id) => void saveHeader({ location_id: id }, copy.srcLabel.toLowerCase()),
          )}
          {headerLocation(
            "transfer-location-dest",
            copy.destLabel,
            copy.editableEnds.dest,
            picking.location_dest_id,
            destName,
            (id) =>
              void saveHeader({ location_dest_id: id }, copy.destLabel.toLowerCase()),
          )}

          {readOnly ? (
            <Field label="Scheduled Date">
              {picking.scheduled_date ? (
                formatDate(picking.scheduled_date)
              ) : (
                <Empty>Not scheduled</Empty>
              )}
            </Field>
          ) : (
            <div className="grid gap-1.5">
              <label
                htmlFor="transfer-date"
                className="text-xs font-medium text-muted-foreground"
              >
                Scheduled Date
              </label>
              <Input
                id="transfer-date"
                type="date"
                defaultValue={toDateInput(picking.scheduled_date)}
                onBlur={(e) =>
                  void saveHeader(
                    { scheduled_date: e.target.value || null },
                    "scheduled date",
                  )
                }
                className="h-9 text-sm"
              />
            </div>
          )}

          {/* Always read-only: the server stamps this when Validate runs, so an
              editable field here would promise a choice nobody has. */}
          <Field label="Effective Date">
            {picking.date_done ? (
              formatDate(picking.date_done)
            ) : (
              <Empty>Not yet validated</Empty>
            )}
          </Field>

          {/* A reference, the document itself, or both — the same pair the
              create form offers, so a transfer reads the way it was entered.
              The file stays available on a validated transfer: read-only means
              the goods are settled, not that the paperwork behind them stops
              being worth opening. */}
          {/* A receipt raised from a purchase order names it as a link, and
              the number cannot be typed over: Purchase counts this receipt
              against that order whatever the text says. */}
          {readOnly ? (
            <Field label="Source Document">
              {fromOrder || picking.origin || picking.origin_document ? (
                <div className="space-y-1.5">
                  {fromOrder ?? (picking.origin && <div>{picking.origin}</div>)}
                  {picking.origin_document && <OriginDocumentLink picking={picking} />}
                </div>
              ) : (
                <Empty>None</Empty>
              )}
            </Field>
          ) : (
            <div className="grid gap-1.5">
              <label
                htmlFor="transfer-origin"
                className="text-xs font-medium text-muted-foreground"
              >
                Source Document
              </label>
              {fromOrder ? (
                <div id="transfer-origin" className="flex h-9 items-center text-sm">
                  {fromOrder}
                </div>
              ) : (
                <Input
                  id="transfer-origin"
                  defaultValue={picking.origin ?? ""}
                  placeholder="Delivery note"
                  maxLength={128}
                  onChange={(e) => setOriginDraft(e.target.value)}
                  /* Tracked, so a Validate pressed while this saves waits
                     for it rather than reading the receipt without it. */
                  onBlur={(e) =>
                    void track(
                      saveHeader(
                        { origin: e.target.value.trim() || null },
                        "source document",
                      ),
                    ).then(() => setOriginDraft(null))
                  }
                  className="h-9 text-sm"
                />
              )}
              {picking.origin_document ? (
                <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/30 px-2.5 py-1.5 text-xs">
                  <OriginDocumentLink picking={picking} />
                  <button
                    type="button"
                    onClick={() => void detachDocument()}
                    disabled={attaching}
                    aria-label="Remove the source document"
                    className="ml-auto rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-destructive disabled:opacity-50"
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              ) : (
                <label className="flex w-fit cursor-pointer items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
                  <Paperclip className="size-3.5" />
                  {attaching ? "Attaching…" : "Attach a file"}
                  <input
                    type="file"
                    className="sr-only"
                    disabled={attaching}
                    accept="application/pdf,image/jpeg,image/png"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      // Cleared so picking the SAME file again still fires a
                      // change event — otherwise a failed upload cannot be
                      // retried without choosing something else first.
                      e.target.value = "";
                      if (file) void attachDocument(file);
                    }}
                  />
                </label>
              )}
            </div>
          )}
        </div>

        {/* Odoo's notebook. Operations is the work; Additional Info is the
            paperwork nobody needs open while counting boxes. Same two tabs as
            the create form, so the record reads the way it was entered. */}
        <div
          role="tablist"
          aria-label="Transfer details"
          className="-mx-6 mb-6 flex shrink-0 gap-5 border-b border-border bg-card px-6"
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

        {tab === "extra" ? (
          <div
            role="tabpanel"
            id="panel-extra"
            aria-labelledby="tab-extra"
            className="grid gap-4 sm:grid-cols-2 max-w-2xl"
          >
            {readOnly ? (
              <Field label="Responsible">
                {responsibleName ?? <Empty>Nobody</Empty>}
              </Field>
            ) : (
              <div className="grid gap-1.5">
                <label
                  htmlFor="transfer-responsible"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Responsible
                </label>
                {users.length > 0 ? (
                  <select
                    id="transfer-responsible"
                    value={picking.user_id ?? ""}
                    onChange={(e) =>
                      void saveHeader(
                        { user_id: e.target.value || null },
                        "responsible user",
                      )
                    }
                    className={cn(inputCls, "h-9")}
                  >
                    <option value="">— Nobody —</option>
                    {peopleOptions.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  // No list to pick from, but whoever is stored is still the
                  // answer — show it as text rather than an empty control that
                  // reads as "there is nobody".
                  <Input
                    id="transfer-responsible"
                    value={responsibleName ?? ""}
                    readOnly
                    className="h-9 text-sm"
                  />
                )}
                {userListError && (
                  <p className="text-[11px] text-muted-foreground">
                    {userListError}
                  </p>
                )}
              </div>
            )}

            {/* Always read-only, in edit mode too: this is a record of what
                happened, not a choice. Responsible above says who is answerable
                for the transfer; this says who actually completed it, and the
                two are routinely different people (NAP-180). */}
            <Field label="Validated By">
              {picking.validated_by_name ?? (
                <Empty>
                  {picking.state === "done" ? "Not recorded" : "Not yet validated"}
                </Empty>
              )}
            </Field>

            <Field label="Backorder Of">
              {picking.backorder_name ?? <Empty>Not a backorder</Empty>}
            </Field>

            {/* Both directions, so the chain reads either way (NAP-184). */}
            <Field label="Return Of">
              {picking.return_of_name ?? <Empty>Not a return</Empty>}
            </Field>

            <Field label="Returned By">
              {picking.returned_by.length > 0 ? (
                picking.returned_by.join(", ")
              ) : (
                <Empty>Nothing returned</Empty>
              )}
            </Field>

            {/* The audit trail in the direction an operator needs it (NAP-140):
                from the document to the money it moved. */}
            <Field label="Journal Entry">
              {picking.account_move_name ? (
                <JournalEntryLink picking={picking} canOpen={canOpenEntry} />
              ) : (
                <Empty>None posted</Empty>
              )}
            </Field>
          </div>
        ) : (
        <div role="tabpanel" id="panel-operations" aria-labelledby="tab-operations">
          {/* Only while the document can still change. */}
          {!readOnly && (
            <div className="mb-4 max-w-2xl space-y-2">
              <ProductCombobox
                variantsOnly
                placeholder="Add a product…"
                onSelect={(result) => {
                  if (result.variant_id) void addProduct(result.variant_id);
                }}
              />

              {/* Said once, here, rather than in the column head: the figure is
                  pre-filled because everything arriving is the common case, and
                  without that sentence it reads as a duplicate of Demand. */}
              <p className="text-xs text-muted-foreground">
                {doneColumn} starts at the demand — change it where less
                turned up. Validating writes these figures, never the demand.
              </p>
            </div>
          )}
          {/* Same grid as the product list, so a row reads the same on every
              board (item 12). */}
          {/* Why there is one row per product and not two.
              
              The transfer really does move in two hops, and the goods really do
              sit in a third place in between — that is the point of two-step.
              But only one hop is ever yours to do, so the table shows that one
              and the journey is drawn here instead. Before this, both hops were
              rows: the same product twice, once WH/Stock → In transit and once
              In transit → Bay 2, with nothing saying which was next. */}
          {isTwoStep && (
            <div className="mb-3 rounded-md border border-border bg-muted/30 px-3 py-2.5">
              <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs">
                {[
                  picking.location_name,
                  transitName,
                  picking.location_dest_name,
                ].map((stop, i) => (
                  <Fragment key={`${stop}-${i}`}>
                    {i > 0 && (
                      <span
                        className={cn(
                          journeyAt >= i
                            ? "text-foreground"
                            : "text-muted-foreground/50",
                        )}
                      >
                        →
                      </span>
                    )}
                    <span
                      className={cn(
                        "rounded px-1.5 py-0.5",
                        journeyAt === i
                          ? "bg-primary/10 font-medium text-primary"
                          : journeyAt > i
                            ? "text-muted-foreground line-through"
                            : "text-muted-foreground",
                      )}
                    >
                      {stop}
                    </span>
                  </Fragment>
                ))}
              </div>
              <p className="mt-1.5 text-xs text-muted-foreground">
                {isDone
                  ? `Both steps are done. The goods left ${picking.location_name}, sat in ${transitName}, and arrived at ${picking.location_dest_name}.`
                  : inTransit
                    ? `Step 2 of 2. The goods are parked in ${transitName}. Receive puts them on ${picking.location_dest_name}.`
                    : `Step 1 of 2. Send takes the goods off ${picking.location_name} and parks them in ${transitName}. You receive them onto ${picking.location_dest_name} after that.`}
              </p>
            </div>
          )}

          <div className="overflow-x-auto rounded-md border border-border">
            <ListTable
              head={
                <>
                  <Th>Product</Th>
                  <Th align="right">Demand</Th>
                  <Th align="right">{doneColumn}</Th>
                  {/* Only receipts price goods in (NAP-140). A delivery books
                      what the product is already worth, so an editable cost
                      there would imply a choice the operator doesn't have. */}
                  {kind === "receipts" && <Th align="right">Unit Cost</Th>}
                  {/* Only when something here is batch-tracked — a warehouse
                      that never uses lots should not carry an empty column
                      on every transfer (NAP-186). */}
                  {/* What this document is actually holding, per line.
                      `reserved_qty` has been on the response since reservations
                      shipped and was never rendered: the screen could show a
                      shortfall — what could *not* be held — but never a hold,
                      so a delivery sitting on 100 units showed nothing at all
                      (NAP-196). Deliveries only; nothing else reserves. */}
                  {reserves && <Th align="right">Reserved</Th>}
                  {hasTrackedLines && <Th>Batch / Serial</Th>}
                  {/* An internal transfer names both ends per line, because
                      both are our own shelves and either one can differ from
                      the header. */}
                  {copy.lineShowsBothEnds ? (
                    <>
                      <Th>From</Th>
                      <Th>To</Th>
                    </>
                  ) : (
                    copy.lineShowsLocation && <Th>{copy.locationColumn}</Th>
                  )}
                  {/* The remove column. It used to appear only alongside a
                      tracked lot column and had no cell under it, so the header
                      ran one ahead of every row. */}
                  {!readOnly && <Th className="w-10" />}
                </>
              }
            >
              {visibleMoves.map((move) => [
                ...move.move_lines.map((line) => {
                  /* Demand, the cost and the remove control all belong to the
                     move, so on a move split across batches they are shown once
                     — against its first line. Repeating them would read as
                     several demands, and offering Remove on each would suggest
                     it takes one batch off rather than the product. */
                  const firstOfMove = move.move_lines[0]?.id === line.id;
                  const lastOfMove = move.move_lines.at(-1)?.id === line.id;
                  const unit = batchUnit(move);
                  return (
                    <Tr key={line.id}>
                      <Td className="py-3">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-foreground">
                            {move.product_name}
                          </span>
                          {!move.is_tracked && (
                            <span
                              className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                              title="Track Inventory is off, so this product is stocked but never counted"
                            >
                              Not counted
                            </span>
                          )}
                        </div>
                        {canSplit(move) &&
                          lastOfMove &&
                          newBatch?.moveId !== move.id && (
                          <button
                            type="button"
                            onClick={() => startNewBatch(move)}
                            className="mt-1 inline-flex items-center gap-1 text-xs text-primary hover:underline"
                          >
                            <Plus className="size-3" />
                            Add another {unit}
                          </button>
                        )}
                      </Td>
                      <Td align="right" className="py-3">
                        {!firstOfMove ? null : readOnly ? (
                          <span className="tabular-nums text-muted-foreground">
                            {formatQty(move.product_uom_qty)}
                          </span>
                        ) : (
                          <Input
                            type="number"
                            step="any"
                            min="0"
                            aria-label={`Demand for ${move.product_name}`}
                            /* Keyed on the value, not just the row.
                               
                               These boxes are uncontrolled — `defaultValue` is
                               read once, when the input mounts, and React will
                               not touch the DOM value afterwards. So a figure
                               the server changed under us kept showing the old
                               number: confirming a delivery clamps a line from
                               60 to the 40 it could hold, and the box went on
                               saying 60 until something unmounted it. Switching
                               tabs and back "fixed" it, which is how this was
                               spotted. Changing the key remounts the input, so
                               the new value is read. */
                            key={`demand-${move.id}-${move.product_uom_qty}`}
                            defaultValue={formatQty(move.product_uom_qty)}
                            onBlur={(e) =>
                              void patchMove(move.id, e.target.value)
                            }
                            className="h-7 w-24 ml-auto text-right text-xs"
                          />
                        )}
                      </Td>
                      <Td align="right" className="py-3">
                        {readOnly ? (
                          <span className="tabular-nums text-foreground">
                            {formatQty(line.qty_done)}
                          </span>
                        ) : (
                          <Input
                            type="number"
                            step="any"
                            min="0"
                            aria-label={`${doneColumn} quantity for ${move.product_name}`}
                            key={`done-${line.id}-${line.qty_done}`}
                            defaultValue={formatQty(line.qty_done)}
                            onBlur={(e) =>
                              void patchLine(line.id, { qty_done: e.target.value })
                            }
                            className="h-7 w-24 ml-auto text-right text-xs"
                          />
                        )}
                        {/* What the line adds up to in batches (NAP-211).
                            Under the figure in both states, including while
                            editing — typing 2500 and watching it say "5
                            batches" is the confirmation the operator wants
                            before they validate. */}
                        {line.qty_done_packs && (
                          <span className="mt-0.5 block text-[11px] text-muted-foreground">
                            {line.qty_done_packs}
                          </span>
                        )}
                      </Td>
                      {kind === "receipts" && (
                        <Td align="right" className="py-3">
                          {!firstOfMove ? null : readOnly ? (
                            <span className="tabular-nums text-muted-foreground">
                              {move.unit_cost ? formatQty(move.unit_cost) : "—"}
                            </span>
                          ) : (
                            <Input
                              type="number"
                              step="any"
                              min="0"
                              aria-label={`Unit cost for ${move.product_name}`}
                              key={`cost-${move.id}-${move.unit_cost ?? ""}`}
                              defaultValue={
                                move.unit_cost ? formatQty(move.unit_cost) : ""
                              }
                              onBlur={(e) =>
                                void patchLine(line.id, {
                                  unit_cost: e.target.value,
                                })
                              }
                              className="h-7 w-24 ml-auto text-right text-xs"
                            />
                          )}
                        </Td>
                      )}
                      {reserves && (
                        <Td align="right" className="py-3">
                          {Number(line.reserved_qty) > 0 ? (
                            <span className="tabular-nums text-foreground">
                              {formatQty(line.reserved_qty)}
                            </span>
                          ) : (
                            /* Zero and blank are different: a confirmed line
                               holding nothing is the thing worth noticing, and
                               a dash says so where an empty cell reads as a
                               column that failed to load. */
                            <span
                              className="text-muted-foreground"
                              title={
                                isConfirmed
                                  ? "Nothing held for this line"
                                  : "Nothing is held until the delivery is confirmed"
                              }
                            >
                              —
                            </span>
                          )}
                        </Td>
                      )}
                      {hasTrackedLines && (
                        /* The batch number and its date sit side by side.
                           They used to stack, because the location column was
                           taking the width next to them — on a receipt that
                           column is gone now (the header's Destination answers
                           for every line), so the two fields that do need the
                           room get it. Kept on one line: once a product has a
                           second batch row, the table re-balances and the date
                           otherwise drops under the number. */
                        <Td className="py-3 whitespace-nowrap [&>*]:inline-flex [&>*]:align-middle [&>*+*]:ml-2">
                          {(move.tracking ?? "none") === "none" ? (
                            <span className="text-muted-foreground">—</span>
                          ) : readOnly ? (
                            <span
                              className={cn(
                                line.lot_expired
                                  ? "font-medium text-destructive"
                                  : "text-foreground",
                              )}
                            >
                              {line.lot_name ??
                                /* Red "Not set" on a transfer that has not
                                   been actioned yet was a false alarm: the
                                   batch gets chosen at send or validate, so
                                   there was nothing for the operator to do
                                   about it. It stays red once the document is
                                   Done, where a missing batch is real. */
                                (copy.lotIsAutomatic && !isDone ? (
                                  <span
                                    className="text-muted-foreground"
                                    title="Chosen by expiry date when this is actioned"
                                  >
                                    Auto
                                  </span>
                                ) : (
                                  <span className="text-destructive">
                                    Not set
                                  </span>
                                ))}
                              {line.lot_expired && (
                                <span className="ml-1.5 text-xs">expired</span>
                              )}
                              {/* The date, where the batch is. A validated
                                  receipt that shows a batch number and makes
                                  you open the register to learn its date is
                                  the trip this whole field exists to remove. */}
                              {line.lot_expiration_date && (
                                <span className="ml-1.5 text-xs text-muted-foreground">
                                  exp {line.lot_expiration_date}
                                </span>
                              )}
                            </span>
                          ) : (
                            <Input
                              aria-label={`Batch or serial for ${move.product_name}`}
                              /* Assignment picks a batch at confirm, so this
                                 one changes under the operator too. */
                              key={`lot-${line.id}-${line.lot_name ?? ""}`}
                              defaultValue={line.lot_name ?? ""}
                              /* An empty batch is only a problem where the
                                 operator is the one who has to fill it. A
                                 receipt is: the goods are not here yet, so
                                 nothing can be picked for it. Anything taking
                                 goods off our own shelves chooses by expiry
                                 when the document is actioned, so saying
                                 "Auto" beats an empty box in a red outline
                                 that reads as an error nobody can clear. */
                              placeholder={
                                copy.lotIsAutomatic ? "Auto" : "Batch number"
                              }
                              onBlur={(e) =>
                                void patchLine(line.id, {
                                  lot_name: e.target.value.trim() || null,
                                })
                              }
                              className={cn(
                                "h-7 w-32 text-xs",
                                !line.lot_name &&
                                  !copy.lotIsAutomatic &&
                                  "border-destructive/50",
                              )}
                            />
                          )}
                          {/* The expiry date, typed on the same row as the
                              number it belongs to (NAP-209).

                              This is the half of the legacy-system fix that was
                              missing. Holding expiry per batch is what stops a
                              second delivery of the same product becoming a
                              second product — but only if the date can be
                              entered here. Sending somebody to the batch
                              register afterwards to fill it in is how it ends
                              up blank, and a blank date warns nobody.

                              Receipts only. Anything taking goods off our own
                              shelves picks a batch that already has a date, so
                              an editable box there would only invite
                              overwriting it. */}
                          {!readOnly &&
                            !copy.lotIsAutomatic &&
                            (move.tracking ?? "none") !== "none" && (
                              /* Labelled, not just placeheld. A bare date box
                                 under a batch box is a date for *something* —
                                 the scheduled date, the bill date, anything —
                                 and a `type="date"` input cannot carry a
                                 placeholder to say otherwise, because the
                                 browser fills it with dd/mm/yyyy. The word is
                                 the only thing that answers it. */
                              <label className="flex items-center gap-1.5">
                                <span className="text-[11px] text-muted-foreground">
                                  Expires
                                </span>
                                <Input
                                  type="date"
                                  aria-label={`Expiry date for ${move.product_name}`}
                                  key={`exp-${line.id}-${line.lot_expiration_date ?? ""}`}
                                  defaultValue={line.lot_expiration_date ?? ""}
                                  onBlur={(e) =>
                                    void patchLine(line.id, {
                                      lot_expiration_date: e.target.value || null,
                                    })
                                  }
                                  className="h-7 w-32 text-xs"
                                />
                              </label>
                            )}
                        </Td>
                      )}
                      {copy.lineShowsBothEnds ? (
                        <>
                          <LocationCell
                            label="From"
                            product={move.product_name}
                            name={line.location_name}
                            value={line.location_id}
                            readOnly={readOnly}
                            locations={sourceLocations(
                              locations,
                              stockedAt,
                              move.product_id,
                              line.location_id,
                            )}
                            onPick={(id) =>
                              void patchLine(line.id, { location_id: id })
                            }
                          />
                          <LocationCell
                            label="To"
                            product={move.product_name}
                            name={line.location_dest_name}
                            value={line.location_dest_id}
                            readOnly={readOnly}
                            locations={locations}
                            onPick={(id) =>
                              void patchLine(line.id, { location_dest_id: id })
                            }
                          />
                        </>
                      ) : (
                        copy.lineShowsLocation && (
                        <LocationCell
                          label={copy.locationColumn}
                          product={move.product_name}
                          name={
                            copy.editsSource
                              ? line.location_name
                              : line.location_dest_name
                          }
                          value={
                            copy.editsSource
                              ? line.location_id
                              : line.location_dest_id
                          }
                          readOnly={readOnly}
                          locations={
                            copy.editsSource
                              ? sourceLocations(
                                  locations,
                                  stockedAt,
                                  move.product_id,
                                  line.location_id,
                                )
                              : locations
                          }
                          onPick={(id) =>
                            void patchLine(
                              line.id,
                              copy.editsSource
                                ? { location_id: id }
                                : { location_dest_id: id },
                            )
                          }
                        />
                        )
                      )}
                      {!readOnly && (
                        <Td align="right" className="py-3">
                          {firstOfMove ? (
                            <button
                              type="button"
                              onClick={() =>
                                void removeProduct(move.id, move.product_name)
                              }
                              aria-label={`Remove ${move.product_name}`}
                              className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive"
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          ) : (
                            /* A cross, not the bin: this takes one batch off
                               the product, and the product stays. */
                            <button
                              type="button"
                              onClick={() => void removeBatch(line.id)}
                              aria-label={`Remove ${unit} ${line.lot_name ?? ""} of ${move.product_name}`}
                              className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive"
                            >
                              <X className="size-3.5" />
                            </button>
                          )}
                        </Td>
                      )}
                    </Tr>
                  );
                }),
                newBatchRow(move),
              ])}
            </ListTable>
            {picking.moves.length === 0 && (
              <div className="py-12 text-center text-sm text-muted-foreground">
                This transfer has no products on it yet.
              </div>
            )}
          </div>
        </div>
        )}
      </div>

      {/* `doneColumn`, not the past-tense label: the prompt appears before
          anything has moved, so it takes the same tense as the grid behind it. */}
      <BackorderModal
        open={shortfall !== null}
        shortfall={shortfall ?? []}
        submitting={validating}
        doneLabel={doneColumn}
        doneVerb={words.verb}
        onClose={() => setShortfall(null)}
        onChoose={(create) => void runValidate(create)}
      />
    </div>
  );
}
