import { consultantPhotoSrc } from "@/lib/consultant-management";
import { cn } from "@/lib/utils";

const PALETTE = [
  "bg-orange-100 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300",
  "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  "bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300",
  "bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300",
  "bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300",
];

function hashName(name: string): number {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return h % PALETTE.length;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

const SIZE_CLASSES = {
  sm: "size-8 text-xs",
  md: "size-10 text-sm",
  xl: "size-24 text-3xl",
};

export function ConsultantAvatar({
  name,
  photo,
  size = "md",
  className,
}: {
  name: string;
  /** The consultant's photo (linked user/employee or uploaded); initials when absent. */
  photo?: string | null;
  size?: keyof typeof SIZE_CLASSES;
  className?: string;
}) {
  if (photo) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- API-served upload, not a static asset
      <img
        src={consultantPhotoSrc(photo)}
        alt=""
        aria-hidden
        className={cn("rounded-full object-cover shrink-0", SIZE_CLASSES[size], className)}
      />
    );
  }
  return (
    <div
      className={cn(
        "flex items-center justify-center rounded-full font-semibold shrink-0 select-none",
        PALETTE[hashName(name)],
        SIZE_CLASSES[size],
        className,
      )}
      aria-hidden
    >
      {initials(name)}
    </div>
  );
}
