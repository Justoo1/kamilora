import { Skeleton } from "@/components/ui/skeleton";

export function AppLauncherSkeleton() {
  return (
    <div className="mx-auto flex max-w-310 flex-col gap-9 px-4 pt-8 pb-20 sm:px-8 sm:pt-12">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="flex flex-col gap-2.5">
          <Skeleton className="h-3 w-28 rounded" />
          <Skeleton className="h-9 w-72 rounded-lg" />
          <Skeleton className="h-4 w-80 max-w-full rounded" />
        </div>
        <div className="flex items-center gap-2.5">
          <Skeleton className="h-10 w-20 rounded-xl" />
          <Skeleton className="h-10 w-75 max-w-full rounded-xl" />
        </div>
      </div>

      {/* Jump back in */}
      <div className="flex flex-wrap gap-2.5">
        {Array.from({ length: 5 }).map((_, i) => (
          <Skeleton key={i} className="h-11 w-36 rounded-full" />
        ))}
      </div>

      {/* Category tabs */}
      <div className="flex flex-wrap gap-1 border-b border-border pb-3">
        {Array.from({ length: 5 }).map((_, i) => (
          <Skeleton key={i} className="h-9 w-32 rounded-[10px]" />
        ))}
      </div>

      {/* Tiles */}
      {Array.from({ length: 2 }).map((_, s) => (
        <div key={s} className="flex flex-col gap-4">
          <Skeleton className="h-4 w-40 rounded" />
          <div className="grid grid-cols-[repeat(auto-fill,5.125rem)] gap-3 sm:grid-cols-[repeat(auto-fill,6rem)]">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="size-20.5 rounded-2xl sm:size-24" />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
