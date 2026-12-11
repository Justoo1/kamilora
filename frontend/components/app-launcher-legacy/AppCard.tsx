"use client";

import Link from "next/link";
import { Lock } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { CATEGORIES, type AppModule } from "@/lib/apps-registry";

type AppCardProps = {
  app: AppModule;
  isActive?: boolean;
  isDisabled?: boolean;
  index?: number;
  onClick?: () => void;
};

export function AppCard({
  app,
  isActive = false,
  isDisabled = false,
  index = 0,
  onClick,
}: AppCardProps) {
  const Icon = app.icon;

  const inner = (
    <div
      role="button"
      tabIndex={isDisabled ? -1 : 0}
      aria-label={`Open ${app.name}`}
      aria-disabled={isDisabled}
      onClick={!isDisabled ? onClick : undefined}
      onKeyDown={
        !isDisabled
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick?.();
              }
            }
          : undefined
      }
      className={cn(
        // base
        "relative flex flex-col items-center justify-center gap-1.5 rounded-xl px-1.5 py-2",
        "h-20.5 w-20.5 sm:h-24 sm:w-24 select-none cursor-pointer transition-all duration-200 animate-fade-up",
        // border
        "border",
        // active state — filled orange
        isActive
          ? [
              "bg-primary border-primary",
              "shadow-[0_0_32px_rgba(239,84,37,0.45)]",
            ]
          : [
              // inactive — card surface with orange-tinted hover
              "bg-card border-border",
              "hover:border-primary/40 hover:shadow-[0_0_20px_rgba(239,84,37,0.18)]",
              "hover:bg-primary/5 dark:hover:bg-primary/8",
            ],
        isDisabled && "opacity-40 cursor-not-allowed pointer-events-none"
      )}
      style={{ animationDelay: `${index * 30}ms` }}
    >
      {/* Lock overlay for disabled */}
      {isDisabled && (
        <Lock
          className="absolute top-2.5 right-2.5 size-3 text-muted-foreground"
          aria-hidden
        />
      )}

      {/* Icon container */}
      <div
        className={cn(
          "flex items-center justify-center size-10 shrink-0 rounded-xl",
          isActive
            ? "bg-white/20"
            : "bg-primary/10 dark:bg-primary/8"
        )}
      >
        <Icon
          className={cn(
            "size-5",
            isActive ? "text-white" : "text-primary"
          )}
          aria-hidden
        />
      </div>

      {/* App name */}
      <div className="flex w-full min-w-0 flex-col items-center gap-0.5 text-center">
        <span
          className={cn(
            // wrap onto at most two balanced lines instead of hugging the border
            "w-full text-[10px] font-semibold leading-tight",
            "line-clamp-2 text-balance wrap-break-word hyphens-auto",
            isActive ? "text-white" : "text-foreground"
          )}
        >
          {app.name}
        </span>
        {/* <span
          className={cn(
            "text-[11px] leading-tight",
            isActive ? "text-white/70" : "text-primary/60"
          )}
        >
          {CATEGORIES[app.category].label.split(" ")[0]}
        </span> */}
      </div>
    </div>
  );

  const wrapped = isDisabled ? (
    inner
  ) : (
    <Link href={app.href} onClick={onClick} tabIndex={-1} className="outline-none block">
      {inner}
    </Link>
  );

  return (
    <Tooltip>
      <TooltipTrigger asChild>{wrapped}</TooltipTrigger>
      <TooltipContent side="bottom" className="text-xs max-w-40 text-center">
        <p>{app.description}</p>
        <p className={cn("mt-0.5", CATEGORIES[app.category].color)}>
          {CATEGORIES[app.category].label}
        </p>
      </TooltipContent>
    </Tooltip>
  );
}
