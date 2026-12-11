"use client";

import Link from "next/link";
import { Lock } from "lucide-react";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import type { AppModule } from "@/lib/apps-registry";

import { cn } from "@/lib/utils";

type AppCardProps = {
  app: AppModule;
  isActive?: boolean;
  isDisabled?: boolean;
  delayMs?: number;
  onLaunch: (app: AppModule, e: React.MouseEvent<HTMLElement>) => void;
};

export function AppCard({
  app,
  isActive = false,
  isDisabled = false,
  delayMs = 0,
  onLaunch,
}: AppCardProps) {
  const Icon = app.icon;

  const className = cn(
    "group relative flex size-20.5 flex-col items-center justify-center gap-1.5 rounded-2xl px-1.5 py-2 sm:size-24",
    "border bg-card text-center text-foreground shadow-xs outline-none animate-launcher-rise",
    "transition-[translate,box-shadow,border-color] duration-350 ease-[cubic-bezier(.2,.8,.2,1)]",
    "focus-visible:ring-2 focus-visible:ring-primary/50",
    isActive ? "border-primary/40" : "border-border",
    isDisabled
      ? "cursor-not-allowed opacity-45"
      : [
          "motion-safe:hover:-translate-y-1 hover:border-primary/35",
          "hover:shadow-[0_12px_24px_-12px_color-mix(in_oklch,var(--primary)_50%,transparent)]",
        ],
  );

  const body = (
    <>
      {isDisabled && (
        <Lock className="absolute top-2 right-2 size-3 text-muted-foreground" aria-hidden />
      )}
      <span
        className={cn(
          "flex size-10 shrink-0 items-center justify-center rounded-xl",
          "transition-all duration-400 ease-[cubic-bezier(.2,.8,.2,1)]",
          isActive
            ? "bg-primary text-primary-foreground"
            : "bg-primary/12 text-primary",
          !isDisabled && [
            "group-hover:bg-primary group-hover:text-primary-foreground",
            "motion-safe:group-hover:scale-108 motion-safe:group-hover:-rotate-4",
          ],
        )}
      >
        <Icon className="size-5" strokeWidth={1.75} aria-hidden />
      </span>
      <span className="line-clamp-2 w-full text-[10px] font-semibold leading-tight text-balance wrap-break-word hyphens-auto">
        {app.name}
      </span>
    </>
  );

  const card = isDisabled ? (
    <div aria-disabled className={className} style={{ animationDelay: `${delayMs}ms` }}>
      {body}
    </div>
  ) : (
    <Link
      href={app.href}
      aria-label={`Open ${app.name}`}
      onClick={(e) => onLaunch(app, e)}
      className={className}
      style={{ animationDelay: `${delayMs}ms` }}
    >
      {body}
    </Link>
  );

  return (
    <Tooltip>
      <TooltipTrigger asChild>{card}</TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-48 text-center text-xs">
        {app.description}
      </TooltipContent>
    </Tooltip>
  );
}
