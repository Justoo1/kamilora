import { cn } from "@/lib/utils";

// 8 palette entries derived from the warm-orange brand
const PALETTE = [
  "bg-orange-100 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300",
  "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  "bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300",
  "bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300",
  "bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300",
  "bg-teal-100 text-teal-700 dark:bg-teal-900/40 dark:text-teal-300",
  "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
];

function hashName(name: string): number {
  let h = 0;
  for (let i = 0; i < name.length; i++) {
    h = (h * 31 + name.charCodeAt(i)) >>> 0;
  }
  return h % PALETTE.length;
}

function initials(name: string, type: "company" | "individual"): string {
  const parts = name.trim().split(/\s+/);
  if (type === "individual") {
    return parts.length >= 2
      ? (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
      : (parts[0][0] ?? "?").toUpperCase();
  }
  return parts.length >= 2
    ? (parts[0][0] + parts[1][0]).toUpperCase()
    : (parts[0].slice(0, 2)).toUpperCase();
}

const SIZE_CLASSES = {
  sm:  "size-8 text-xs",
  md:  "size-10 text-sm",
  lg:  "size-16 text-xl",
  xl:  "size-24 text-3xl",
};

interface PartnerAvatarProps {
  name: string;
  partnerType: "company" | "individual";
  size?: keyof typeof SIZE_CLASSES;
  className?: string;
}

export function PartnerAvatar({ name, partnerType, size = "md", className }: PartnerAvatarProps) {
  const colorClass = PALETTE[hashName(name)];
  const text = initials(name, partnerType);

  return (
    <div
      className={cn(
        "flex items-center justify-center rounded-full font-semibold shrink-0 select-none",
        colorClass,
        SIZE_CLASSES[size],
        className,
      )}
      aria-hidden
    >
      {text}
    </div>
  );
}
