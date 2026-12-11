"use client";

import type { AppModule } from "@/lib/apps-registry";

export type LaunchState = {
  app: AppModule;
  x: string;
  y: string;
};

// Full-screen brand burst shown while the clicked app's route loads. It does not
// hold navigation back: the tile's <Link> navigates as usual and this unmounts
// with the launcher page once the next route renders.
export function LaunchOverlay({ launch }: { launch: LaunchState }) {
  const Icon = launch.app.icon;

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-5.5 bg-primary text-primary-foreground animate-launcher-burst"
      style={{ "--x": launch.x, "--y": launch.y } as React.CSSProperties}
    >
      <div className="flex size-24 items-center justify-center rounded-[28px] border border-white/30 bg-white/15 animate-launcher-pop">
        <Icon className="size-11" strokeWidth={1.5} aria-hidden />
      </div>
      <div
        className="flex flex-col items-center gap-1.5 animate-launcher-rise"
        style={{ animationDelay: "500ms", animationDuration: "500ms" }}
      >
        <p className="text-[26px] font-semibold tracking-tight">{launch.app.name}</p>
        <p className="font-mono text-xs tracking-widest uppercase opacity-85">Opening…</p>
      </div>
      <div
        className="h-0.75 w-40 overflow-hidden rounded-full bg-white/20 animate-launcher-fade"
        style={{ animationDelay: "550ms", animationDuration: "300ms" }}
      >
        <div className="h-full bg-primary-foreground animate-launcher-bar" />
      </div>
    </div>
  );
}
