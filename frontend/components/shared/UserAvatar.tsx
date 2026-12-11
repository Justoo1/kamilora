import { resolveUploadUrl } from "@/lib/uploads";
import { cn } from "@/lib/utils";

type AvatarUser = {
  full_name?: string | null;
  email?: string | null;
  picture?: string | null;
};

const SIZES = {
  sm: "size-7 text-[11px]",
  md: "size-9 text-xs",
  lg: "size-11 text-sm",
} as const;

function initials(user: AvatarUser): string {
  const source = (user.full_name || user.email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

const DOT_SIZES = {
  sm: "size-2",
  md: "size-2.5",
  lg: "size-3",
} as const;

/**
 * Renders a user's profile picture, falling back to their initials on a tinted
 * disc. Shared by Synapse (messaging) and the Chatter widget.
 *
 * `online` is optional and additive: omit it (the default) to render exactly
 * as before, with no dot at all — pass `true`/`false` to overlay a presence
 * indicator (used by Synapse's DM list, conversation header, and member/
 * directory pickers).
 */
export function UserAvatar({
  user,
  size = "md",
  className,
  online,
}: {
  user: AvatarUser | null | undefined;
  size?: keyof typeof SIZES;
  className?: string;
  online?: boolean;
}) {
  const safe = user ?? { full_name: null, email: null, picture: null };
  /* A profile picture stored on local disk comes back as a path relative to
     the API, so it has to be resolved before it can load — see
     `resolveUploadUrl`. Without this every avatar in the app fell back to
     initials on any deployment without R2. */
  const pictureUrl = resolveUploadUrl(safe.picture);

  return (
    <div className={cn("relative inline-flex shrink-0", className)}>
      {pictureUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={pictureUrl}
          alt={safe.full_name || safe.email || "User"}
          className={cn("rounded-full object-cover bg-muted", SIZES[size])}
        />
      ) : (
        <div
          className={cn(
            "rounded-full flex items-center justify-center font-semibold",
            "bg-primary/10 text-primary",
            SIZES[size],
          )}
          aria-hidden
        >
          {initials(safe)}
        </div>
      )}
      {online !== undefined && (
        <span
          className={cn(
            "absolute bottom-0 right-0 block rounded-full ring-2 ring-card",
            DOT_SIZES[size],
            online ? "bg-emerald-500" : "bg-muted-foreground/40",
          )}
          aria-hidden
        />
      )}
    </div>
  );
}
