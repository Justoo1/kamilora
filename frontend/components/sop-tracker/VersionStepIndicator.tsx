import { cn } from "@/lib/utils";

const STEPS = [
  { n: 1, label: "Scope & Safety" },
  { n: 2, label: "Materials & Refs" },
  { n: 3, label: "Procedures" },
] as const;

export function VersionStepIndicator({ step }: { step: 1 | 2 | 3 }) {
  return (
    <div className="flex items-center gap-1.5">
      {STEPS.map((s, i) => (
        <div key={s.n} className="flex items-center gap-1.5">
          {i > 0 && <div className="w-8 h-px bg-border" />}
          <div
            className={cn(
              "flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium border transition-colors",
              step === s.n
                ? "bg-primary text-primary-foreground border-primary"
                : step > s.n
                  ? "bg-primary/10 text-primary border-primary/30"
                  : "bg-muted/40 text-muted-foreground border-border",
            )}
          >
            <span className={cn(
              "flex size-4 items-center justify-center rounded-full text-[10px] font-bold",
              step === s.n ? "bg-primary-foreground/20 text-primary-foreground" : "text-inherit",
            )}>
              {s.n}
            </span>
            {s.label}
          </div>
        </div>
      ))}
    </div>
  );
}
