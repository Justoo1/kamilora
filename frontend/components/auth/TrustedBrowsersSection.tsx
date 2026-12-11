"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Laptop, Loader2, MonitorSmartphone, Trash2 } from "lucide-react";

import {
  getTrustedDevices,
  removeAllTrustedDevices,
  removeTrustedDevice,
  type TrustedDevice,
} from "@/lib/trusted-devices";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

/** Profile → Security: the browsers that skip the emailed sign-in code, with
 *  Remove / Remove all. Your own profile only — the page never renders it while
 *  an admin views someone else. */
export function TrustedBrowsersSection() {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  // `null` = closed, "all" = remove every browser, otherwise one device.
  const [target, setTarget] = useState<TrustedDevice | "all" | null>(null);

  const { data: devices = [], isLoading } = useQuery({
    queryKey: queryKeys.profile.trustedDevices(),
    queryFn: getTrustedDevices,
    staleTime: 0,
  });

  const remove = useMutation({
    mutationFn: (t: TrustedDevice | "all") =>
      t === "all" ? removeAllTrustedDevices() : removeTrustedDevice(t.id),
    onSuccess: () => {
      setTarget(null);
      qc.invalidateQueries({ queryKey: queryKeys.profile.trustedDevices() });
    },
  });

  function close() {
    setTarget(null);
    remove.reset();
  }

  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20">
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
          <MonitorSmartphone className="size-4 text-primary" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-foreground">Trusted browsers</p>
          <p className="text-xs text-muted-foreground">
            These browsers skip the emailed sign-in code for 30 days
          </p>
        </div>
        {devices.length > 1 && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => setTarget("all")}
            className="h-8 text-xs shrink-0"
          >
            Remove all
          </Button>
        )}
      </div>

      <div className="p-5">
        {isLoading ? (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" /> Loading…
          </div>
        ) : devices.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No trusted browsers. Tick &ldquo;Trust this browser&rdquo; when you enter a
            sign-in code to skip it next time.
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {devices.map((d) => (
              <li key={d.id} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
                <Laptop className="size-4 text-muted-foreground shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="flex items-center gap-2 text-sm font-medium text-foreground">
                    <span className="truncate">{d.label ?? "Browser"}</span>
                    {d.current && (
                      <span className="shrink-0 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-600 dark:text-emerald-400">
                        This browser
                      </span>
                    )}
                  </p>
                  <p className="text-[11px] text-muted-foreground truncate">
                    {d.last_used_at
                      ? `Last used ${formatDateTime(d.last_used_at)}`
                      : `Trusted ${d.created_at ? formatDateTime(d.created_at) : ""}`}
                    {" · "}Expires {formatDateTime(d.expires_at)}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setTarget(d)}
                  className="h-8 gap-1.5 text-xs text-muted-foreground hover:text-destructive"
                  aria-label={`Remove ${d.label ?? "browser"}`}
                >
                  <Trash2 className="size-3.5" />
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={target !== null}
        title={target === "all" ? "Remove all trusted browsers?" : "Remove trusted browser?"}
        message={
          target === "all"
            ? "Every browser, including this one, will ask for an emailed code at the next sign-in."
            : `${target?.label ?? "This browser"} will ask for an emailed code at the next sign-in.`
        }
        confirmLabel={target === "all" ? "Remove all" : "Remove"}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => target && remove.mutate(target)}
        onCancel={close}
      />
    </div>
  );
}
