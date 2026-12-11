import { ShieldAlert } from "lucide-react";

/**
 * Inline panel shown when the current user lacks access to a section.
 * Renders in place (no redirect) so the user stays oriented on the URL.
 */
export function AccessDenied({
  title = "Access denied",
  message = "You don't have permission to view this section. Contact your administrator if you believe this is a mistake.",
}: {
  title?: string;
  message?: string;
}) {
  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <div className="flex max-w-md flex-col items-center gap-3 rounded-xl border border-border bg-card px-8 py-10 text-center">
        <div className="flex size-12 items-center justify-center rounded-full bg-destructive/10">
          <ShieldAlert className="size-6 text-destructive" />
        </div>
        <h2 className="text-base font-semibold text-foreground">{title}</h2>
        <p className="text-sm text-muted-foreground">{message}</p>
      </div>
    </div>
  );
}
