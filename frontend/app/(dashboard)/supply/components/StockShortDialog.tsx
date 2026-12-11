"use client";

/**
 * Approving when the shelf is short (Nii, 2026-10-20): the approver chooses
 * whether the rest is bought. "Issue 3, create RFQ for 7" issues what is
 * there and puts the rest on a draft RFQ; "Issue 3 only" issues what is there
 * and buys nothing. The server refuses an approval short of stock until one is
 * chosen (code "stock_short"), so this only opens when that refusal comes
 * back — for one request, or for every short one in an Approve (n).
 *
 * Laid out like the backorder prompt on a transfer (Nii, 2026-10-21: "we have
 * existing modals which you can use"): what approving does, the figures, and
 * two buttons that say what they do, each with a tooltip naming the vendor the
 * RFQ goes to (Nii, 2026-10-21: the explanation "must be a tooltip", the
 * button "short and concise"). The tooltips open below the buttons, so the
 * figures they explain stay in view. No Cancel — the X backs out, and the
 * footnote says that changes nothing.
 */

import { Loader2 } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { ShortfallTable } from "@/components/shared/ShortfallTable";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api-client";
import { formatQuantity, type ApproveRest, type StockShort } from "@/lib/supply-ordering";

/** The figures from a "stock_short" refusal, or null for any other error. */
export function stockShortFrom(err: unknown): StockShort | null {
  if (!(err instanceof ApiError) || err.code !== "stock_short") return null;
  const d = (err.details ?? {}) as Partial<StockShort>;
  if (!d.name || d.held === undefined || d.quantity === undefined) return null;
  return {
    name: d.name,
    held: String(d.held),
    quantity: String(d.quantity),
    can_order: d.can_order !== false,
    product_name: d.product_name ?? null,
    vendor_name: d.vendor_name ?? null,
  };
}

const short = (i: StockShort) => Math.max(Number(i.quantity) - Number(i.held), 0);

export function StockShortDialog({
  items,
  canOrder,
  pending,
  error,
  onChoose,
  onCancel,
}: {
  items: StockShort[];
  canOrder: boolean;
  pending: ApproveRest | null;
  error?: string | null;
  onChoose: (rest: ApproveRest) => void;
  onCancel: () => void;
}) {
  const one = items.length === 1 ? items[0] : null;
  const anyHeld = items.some((i) => Number(i.held) > 0);
  const busy = pending !== null;

  const title = one
    ? Number(one.held) > 0
      ? `Only ${formatQuantity(one.held)} of ${formatQuantity(one.quantity)} in stock`
      : `None of ${formatQuantity(one.quantity)} in stock`
    : `${items.length} requests are short of stock`;

  // Each choice: the button's words, and its tooltip on what it will do.
  let orderLabel: string;
  let orderTip: string;
  let onlyLabel = "";
  let onlyTip = "";
  if (one) {
    const held = formatQuantity(one.held);
    const rest = formatQuantity(short(one));
    const vendor = one.vendor_name || "the vendor";
    if (Number(one.held) > 0) {
      orderLabel = `Issue ${held}, create RFQ for ${rest}`;
      orderTip = `Holds ${held} for ${one.name} and puts the other ${rest} on a draft RFQ to ${vendor}.`;
    } else {
      orderLabel = `Create RFQ for ${rest}`;
      orderTip = `Approves ${one.name} and puts ${rest} on a draft RFQ to ${vendor}.`;
    }
    onlyLabel = `Issue ${held} only`;
    onlyTip = `Holds ${held} and buys nothing. ${one.name} is done once they are handed over.`;
  } else if (anyHeld) {
    orderLabel = "Issue stock, create RFQs for the rest";
    orderTip = "Holds what each shelf has and puts the rest on a draft RFQ to each request's vendor.";
    onlyLabel = "Issue stock only";
    onlyTip = "Holds what each shelf has and buys nothing. A request with nothing on the shelf stays as it is.";
  } else {
    // Nothing on the shelf for any of them: "issue stock" would promise
    // something that is not there.
    orderLabel = "Create RFQs for all";
    orderTip = "Approves each request and puts it on a draft RFQ to its vendor.";
  }

  const intro = one
    ? Number(one.held) > 0
      ? `Approving ${one.name} holds what is on the shelf for it. The shelf can't cover all of it, so choose what happens to the rest.`
      : `Nothing is on the shelf for ${one.name}, so all of it has to be bought.`
    : anyHeld
      ? "Approving holds what is on the shelf for each request. The shelf can't cover these, so choose what happens to the rest."
      : "Nothing is on the shelf for any of these, so all of it has to be bought.";

  return (
    // Wider for several: the Request column joins the table.
    <Modal open={items.length > 0} onClose={onCancel} title={title} maxWidth={one ? "max-w-lg" : "max-w-2xl"}>
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">{intro}</p>
        <ShortfallTable
          labels={one ? ["Product", "Asked for", "On the shelf", "Short"] : ["Request", "Product", "Asked for", "On the shelf", "Short"]}
          textColumns={one ? 1 : 2}
          rows={items.map((i) => ({
            key: i.name,
            cells: [
              ...(one ? [] : [<span key="name" className="font-mono">{i.name}</span>]),
              i.product_name || "—",
              formatQuantity(i.quantity),
              formatQuantity(i.held),
              formatQuantity(short(i)),
            ],
          }))}
        />
        {!canOrder && (
          <p className="text-sm text-muted-foreground">
            Only an approver who places orders can buy {one && Number(one.held) <= 0 ? "it" : "the rest"}.
          </p>
        )}
        {error && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
            {error}
          </p>
        )}
        {(anyHeld || canOrder) && (
          <TooltipProvider delayDuration={200}>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              {anyHeld && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button variant="outline" size="sm" onClick={() => onChoose("stock_only")} disabled={busy}>
                      {pending === "stock_only" && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
                      {onlyLabel}
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">{onlyTip}</TooltipContent>
                </Tooltip>
              )}
              {canOrder && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button size="sm" onClick={() => onChoose("order")} disabled={busy}>
                      {pending === "order" && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
                      {orderLabel}
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">{orderTip}</TooltipContent>
                </Tooltip>
              )}
            </div>
          </TooltipProvider>
        )}
        <p className="text-[11px] text-muted-foreground">
          Closing this changes nothing — {one ? `${one.name} stays` : "the requests stay"} as{" "}
          {one ? "it is" : "they are"}.
        </p>
      </div>
    </Modal>
  );
}
