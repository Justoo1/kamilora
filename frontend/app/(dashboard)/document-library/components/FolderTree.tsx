"use client";

import { useMemo, useState } from "react";

import { ChevronDown, ChevronRight, Folder, FolderOpen, FolderLock } from "lucide-react";

import type { FolderNode } from "@/lib/document-library";

import { cn } from "@/lib/utils";

/**
 * The folder tree. A folder shown with no level is only the path to one the
 * user can open below it: it expands, but can't be selected.
 */
export function FolderTree({
  folders,
  selectedId,
  onSelect,
  loading,
}: {
  folders: FolderNode[];
  selectedId: string;
  onSelect: (id: string) => void;
  loading?: boolean;
}) {
  const { roots, children, byId } = useMemo(() => {
    const ids = new Set(folders.map((f) => f.id));
    const kids = new Map<string, FolderNode[]>();
    const top: FolderNode[] = [];
    for (const folder of folders) {
      if (folder.parent_id && ids.has(folder.parent_id)) {
        const list = kids.get(folder.parent_id) ?? [];
        list.push(folder);
        kids.set(folder.parent_id, list);
      } else {
        top.push(folder);
      }
    }
    return { roots: top, children: kids, byId: new Map(folders.map((f) => [f.id, f])) };
  }, [folders]);

  // A folder is open when the user opened it, or — until they close it — when
  // it is on the way down to the selected folder (a shared link, a move).
  const [toggled, setToggled] = useState<Map<string, boolean>>(() => new Map());
  const ancestors = useMemo(() => {
    const result = new Set<string>();
    let current = byId.get(selectedId);
    while (current?.parent_id && !result.has(current.parent_id)) {
      result.add(current.parent_id);
      current = byId.get(current.parent_id);
    }
    return result;
  }, [selectedId, byId]);
  const isOpen = (id: string) => toggled.get(id) ?? ancestors.has(id);

  const toggle = (id: string) =>
    setToggled((prev) => new Map(prev).set(id, !(prev.get(id) ?? ancestors.has(id))));

  if (loading) {
    return (
      <div className="space-y-2 p-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="h-3 animate-pulse rounded bg-muted" style={{ width: `${60 + (i % 3) * 12}%` }} />
        ))}
      </div>
    );
  }

  if (folders.length === 0) {
    return (
      <p className="p-4 text-[13px] text-muted-foreground">
        No folders yet. A Document Manager creates the top-level folders and gives groups access.
      </p>
    );
  }

  const renderNode = (folder: FolderNode, depth: number): React.ReactNode => {
    const kids = children.get(folder.id) ?? [];
    const open = isOpen(folder.id);
    const selected = folder.id === selectedId;
    const Icon = !folder.level ? FolderLock : open || selected ? FolderOpen : Folder;
    return (
      <li key={folder.id}>
        <div
          className={cn(
            "group flex items-center gap-1 rounded-md pr-2 text-sm",
            selected ? "bg-primary/10 text-foreground" : "hover:bg-muted/60",
          )}
          style={{ paddingLeft: `${depth * 14 + 4}px` }}
        >
          <button
            type="button"
            aria-label={open ? `Collapse ${folder.name}` : `Expand ${folder.name}`}
            title={open ? "Collapse" : "Expand"}
            onClick={() => toggle(folder.id)}
            className={cn(
              "flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:text-foreground",
              kids.length === 0 && "invisible",
            )}
          >
            {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
          </button>
          <button
            type="button"
            onClick={() => (folder.level ? onSelect(folder.id) : toggle(folder.id))}
            title={folder.level ? folder.name : `${folder.name} — you can open only some folders inside it`}
            aria-current={selected ? "true" : undefined}
            className={cn(
              "flex min-w-0 flex-1 items-center gap-1.5 py-1.5 text-left",
              !folder.level && "text-muted-foreground",
            )}
          >
            <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className={cn("truncate", selected && "font-medium")}>{folder.name}</span>
          </button>
        </div>
        {open && kids.length > 0 && <ul>{kids.map((kid) => renderNode(kid, depth + 1))}</ul>}
      </li>
    );
  };

  return (
    <nav aria-label="Folders" className="p-2">
      <ul>{roots.map((root) => renderNode(root, 0))}</ul>
    </nav>
  );
}
