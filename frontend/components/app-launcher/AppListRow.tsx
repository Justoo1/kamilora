"use client";

import Link from "next/link";
import { ArrowRight, Lock } from "lucide-react";

import type { AppModule } from "@/lib/apps-registry";

import { cn } from "@/lib/utils";

type AppListRowProps = {
  app: AppModule;
  isActive?: boolean;
  isDisabled?: boolean;
  delayMs?: number;
  onLaunch: (app: AppModule, e: React.MouseEvent<HTMLElement>) => void;
};

export function AppListRow({
  app,
  isActive = false,
  isDisabled = false,
  delayMs = 0,
  onLaunch,
}: AppListRowProps) {
  const Icon = app.icon;

  const className = cn(
    "group flex items-center gap-3.5 rounded-2xl border bg-card py-3 pr-4 pl-3 text-left text-foreground",
    "shadow-xs outline-none animate-launcher-rise transition-all duration-300 ease-[cubic-bezier(.2,.8,.2,1)]",
    "focus-visible:ring-2 focus-visible:ring-primary/50",
    isActive ? "border-primary/40" : "border-border",
    isDisabled
      ? "cursor-not-allowed opacity-45"
      : [
          "motion-safe:hover:translate-x-0.75 hover:border-primary/35",
          "hover:shadow-[0_18px_36px_-16px_color-mix(in_oklch,var(--primary)_50%,transparent)]",
        ],
  );

  const body = (
    <>
      <span
        className={cn(
          "flex size-11 shrink-0 items-center justify-center rounded-xl transition-all duration-350",
          isActive ? "bg-primary text-primary-foreground" : "bg-primary/12 text-primary",
          !isDisabled && "group-hover:bg-primary group-hover:text-primary-foreground",
        )}
      >
        <Icon className="size-5.5" strokeWidth={1.75} aria-hidden />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate text-[14.5px] font-semibold">{app.name}</span>
        <span className="truncate text-[13px] text-muted-foreground">{app.description}</span>
      </span>
      {isDisabled ? (
        <Lock className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      ) : (
        <ArrowRight
          className="size-4.5 shrink-0 text-muted-foreground/50 transition-all duration-300 group-hover:translate-x-0.75 group-hover:text-primary"
          aria-hidden
        />
      )}
    </>
  );

  if (isDisabled) {
    return (
      <div aria-disabled className={className} style={{ animationDelay: `${delayMs}ms` }}>
        {body}
      </div>
    );
  }

  return (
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
}
