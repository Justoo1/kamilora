"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { FileText, Receipt, CreditCard } from "lucide-react";
import { cn } from "@/lib/utils";
import { getInvoices, getBills, getPayments } from "@/lib/accounting";

interface Props {
  partnerId: string;
  isCustomer: boolean;
  isVendor: boolean;
}

interface StatTile {
  label: string;
  icon: React.ElementType;
  count: number | null;
  href: string;
}

export function PartnerStatButtons({ partnerId, isCustomer, isVendor }: Props) {
  const router = useRouter();
  const [tiles, setTiles] = useState<StatTile[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetches: Promise<void>[] = [];
    const result: StatTile[] = [];

    if (isCustomer) {
      const invoiceTile: StatTile = { label: "Invoices", icon: FileText, count: null, href: "/accounting/invoices" };
      result.push(invoiceTile);
      fetches.push(
        getInvoices({ partner_id: partnerId, size: 1 }).then((p) => {
          invoiceTile.count = p.total;
        }).catch(() => {}),
      );
    }

    if (isVendor) {
      const billTile: StatTile = { label: "Bills", icon: Receipt, count: null, href: "/accounting/bills" };
      result.push(billTile);
      fetches.push(
        getBills({ partner_id: partnerId, size: 1 }).then((p) => {
          billTile.count = p.total;
        }).catch(() => {}),
      );
    }

    if (isCustomer || isVendor) {
      const paymentTile: StatTile = { label: "Payments", icon: CreditCard, count: null, href: "/accounting/payments" };
      result.push(paymentTile);
      fetches.push(
        getPayments({ partner_id: partnerId, size: 1 }).then((p) => {
          paymentTile.count = p.total;
        }).catch(() => {}),
      );
    }

    Promise.all(fetches).finally(() => {
      setTiles([...result]);
      setLoading(false);
    });
  }, [partnerId, isCustomer, isVendor]);

  if (!isCustomer && !isVendor) return null;

  return (
    <div className="flex items-center justify-center gap-2 flex-wrap">
      {loading
        ? Array.from({ length: isCustomer && isVendor ? 3 : 2 }).map((_, i) => (
            <div
              key={i}
              className="flex flex-col items-center gap-1 px-6 py-3 rounded-xl border border-border bg-card w-28 animate-pulse"
            >
              <div className="h-6 w-8 rounded bg-muted" />
              <div className="h-3 w-14 rounded bg-muted" />
            </div>
          ))
        : tiles.map((tile) => {
            const Icon = tile.icon;
            return (
              <button
                key={tile.label}
                onClick={() => router.push(tile.href)}
                className={cn(
                  "flex flex-col items-center gap-1 px-6 py-3 rounded-xl border border-border bg-card",
                  "hover:bg-muted/40 transition-colors cursor-pointer",
                )}
              >
                <Icon className="size-4 text-muted-foreground mb-0.5" />
                <span className="text-xl font-semibold text-primary leading-none">
                  {tile.count ?? "—"}
                </span>
                <span className="text-xs text-muted-foreground">{tile.label}</span>
              </button>
            );
          })}
    </div>
  );
}
