"use client";

import Link from "next/link";
import { Building2 } from "lucide-react";

import { ALL_APPS } from "@/lib/apps-registry";

/**
 * What an app's page shows to a user outside the office network when the app
 * isn't one of their apps available from home (lib/remote-access.ts) — the
 * server would refuse every request it makes.
 */
export function OfficeNetworkOnly({ remoteApps }: { remoteApps: string[] }) {
  const available = ALL_APPS.filter((app) => remoteApps.includes(app.id));
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-4 py-24 text-center">
      <Building2 className="size-12 text-primary/20" aria-hidden="true" />
      <p className="text-sm font-semibold text-foreground">
        This app is available on the office network only.
      </p>
      {available.length > 0 && (
        <p className="max-w-md text-xs text-muted-foreground">
          From here you can use{" "}
          {available.map((app, i) => (
            <span key={app.id}>
              {i > 0 && (i === available.length - 1 ? " and " : ", ")}
              <Link href={app.href} className="font-medium text-primary hover:underline">
                {app.name}
              </Link>
            </span>
          ))}
          .
        </p>
      )}
      <Link href="/apps" className="text-xs font-medium text-primary hover:underline">
        Back to apps
      </Link>
    </div>
  );
}
