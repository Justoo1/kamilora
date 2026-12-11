"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { Lock } from "lucide-react";

import {
  ACCESS_LEVEL_HINTS,
  ACCESS_LEVEL_LABELS,
  atLeast,
  folderPaths,
  getFolderTree,
  getLimits,
  getTagCategories,
  tagColorClass,
  type AccessLevel,
  type FolderNode,
  type Tag,
  type TagCategory,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";

import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

// ── Data hooks ───────────────────────────────────────────────────────────────

/** The folder tree the caller can see, with each folder's full path. */
export function useFolderTree() {
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.tree(),
    queryFn: getFolderTree,
  });
  const folders = useMemo(() => query.data ?? [], [query.data]);
  const paths = useMemo(() => folderPaths(folders), [folders]);
  return { ...query, folders, paths };
}

export function useTagCategories() {
  return useQuery({
    queryKey: queryKeys.documentLibrary.tags(),
    queryFn: getTagCategories,
    staleTime: 5 * 60 * 1000,
  });
}

export function useLimits() {
  return useQuery({
    queryKey: queryKeys.documentLibrary.limits(),
    queryFn: getLimits,
    staleTime: 60 * 60 * 1000,
  });
}

// ── Small pieces ─────────────────────────────────────────────────────────────

export function TagChip({ tag }: { tag: Tag }) {
  return (
    <span
      title={tag.name}
      className={cn(
        "inline-block max-w-[10rem] truncate rounded-full px-2 py-0.5 text-[11px] font-medium",
        tagColorClass(tag.color),
      )}
    >
      {tag.name}
    </span>
  );
}

export function TagList({ tags }: { tags: Tag[] }) {
  if (tags.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {tags.map((t) => (
        <TagChip key={t.id} tag={t} />
      ))}
    </span>
  );
}

export function LevelBadge({ level }: { level: AccessLevel | null }) {
  if (!level) return null;
  return (
    <span
      title={ACCESS_LEVEL_HINTS[level]}
      className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
    >
      {ACCESS_LEVEL_LABELS[level]}
    </span>
  );
}

export function LockedBadge({ name }: { name: string }) {
  return (
    <span
      title={`Locked by ${name}`}
      className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300"
    >
      <Lock className="size-3" aria-hidden="true" />
      {name}
    </span>
  );
}

/**
 * Pick any number of tags: every category's tags as toggle chips. A short,
 * fixed list grouped by category reads better as chips than as a dropdown.
 */
export function TagPicker({
  categories,
  value,
  onChange,
}: {
  categories: TagCategory[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const chosen = new Set(value);
  const withTags = categories.filter((c) => c.tags.length > 0);
  if (withTags.length === 0) {
    return <p className="text-[13px] text-muted-foreground">No tags have been set up yet.</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      {withTags.map((category) => (
        <div key={category.id} className="flex flex-wrap items-center gap-1.5">
          <span className="w-28 shrink-0 truncate text-xs text-muted-foreground" title={category.name}>
            {category.name}
          </span>
          {category.tags.map((tag) => {
            const on = chosen.has(tag.id);
            return (
              <button
                key={tag.id}
                type="button"
                aria-pressed={on}
                onClick={() =>
                  onChange(on ? value.filter((id) => id !== tag.id) : [...value, tag.id])
                }
                className={cn(
                  "rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 transition-colors",
                  on
                    ? cn(tagColorClass(tag.color), "ring-foreground/40")
                    : "bg-card text-muted-foreground ring-border hover:text-foreground",
                )}
              >
                {tag.name}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}

/** Choose a folder the caller holds at least `needed` on, by its full path. */
export function FolderPicker({
  folders,
  paths,
  value,
  onChange,
  needed = "write",
  excludeId,
  id,
}: {
  folders: FolderNode[];
  paths: Map<string, string>;
  value: string;
  onChange: (id: string) => void;
  needed?: AccessLevel;
  excludeId?: string;
  id?: string;
}) {
  const options = folders
    .filter((f) => atLeast(f.level, needed) && f.id !== excludeId)
    .map((f) => ({ value: f.id, label: paths.get(f.id) ?? f.name }))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: "base" }));
  return (
    <SearchableSelect
      id={id}
      value={value}
      onChange={onChange}
      options={options}
      placeholder="Choose a folder…"
      searchPlaceholder="Search folders…"
    />
  );
}

/** "3 documents" / "1 document". */
export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/**
 * The header trail for a folder path, kept short: "Document Library / … /
 * <parent>" once the path is deeper than two folders, so the page's own
 * title is never pushed out of the header (CB-30). The "…" opens the folder
 * above the last one shown; the full path is on the page itself.
 */
export function libraryCrumbs(path: { id: string; name: string }[]): { label: string; href?: string }[] {
  const root = { label: "Document Library", href: "/document-library" };
  const link = (f: { id: string; name: string }) => ({
    label: f.name,
    href: `/document-library?folder=${f.id}`,
  });
  if (path.length <= 2) return [root, ...path.map(link)];
  const hidden = path[path.length - 2];
  return [root, { label: "…", href: `/document-library?folder=${hidden.id}` }, link(path[path.length - 1])];
}

