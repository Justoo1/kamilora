"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2, Pencil, Plus, Search, Tags, Trash2 } from "lucide-react";

import {
  TAG_COLORS,
  TAG_NAME_MAX,
  createTag,
  createTagCategory,
  deleteTag,
  deleteTagCategory,
  tagColorClass,
  updateTag,
  updateTagCategory,
  type Tag,
  type TagCategory,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { EmptyState, ErpInput, Field, FilterInput, GhostButton, ListPage, PrimaryButton } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

import { cn } from "@/lib/utils";

import { useTagCategories } from "./library-ui";

type Editing =
  | { kind: "category"; category: TagCategory | null }
  | { kind: "tag"; category: TagCategory; tag: Tag | null }
  | null;

type Deleting = { kind: "category"; item: TagCategory } | { kind: "tag"; item: Tag } | null;

export function TagsContent() {
  const perms = useAppPermissions("document_library");
  const canConfigure = perms.has("configure");
  const qc = useQueryClient();
  const { data: categories = [], isLoading, error } = useTagCategories();
  const { filters, setFilters } = useUrlFilters({ q: "" });
  const [editing, setEditing] = useState<Editing>(null);
  const [deleting, setDeleting] = useState<Deleting>(null);

  const removeMutation = useMutation({
    mutationFn: (target: NonNullable<Deleting>) =>
      target.kind === "category" ? deleteTagCategory(target.item.id) : deleteTag(target.item.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.tags() });
      toast("Deleted");
      setDeleting(null);
    },
  });

  const needle = filters.q.trim().toLowerCase();
  const shown = categories
    .map((c) => ({
      ...c,
      tags: needle && !c.name.toLowerCase().includes(needle)
        ? c.tags.filter((t) => t.name.toLowerCase().includes(needle))
        : c.tags,
    }))
    .filter((c) => !needle || c.name.toLowerCase().includes(needle) || c.tags.length > 0);

  if (!isLoading && !canConfigure) {
    return (
      <EmptyState
        icon={<Tags className="size-12 text-primary/20" />}
        title="Tags are set up by Document Managers"
        hint="Ask a Document Manager to add the tags you need."
      />
    );
  }

  return (
    <>
      <ListPage
        title="Tags"
        crumbs={[{ label: "Document Library", href: "/document-library" }]}
        actions={
          <PrimaryButton onClick={() => setEditing({ kind: "category", category: null })}>
            <Plus className="size-3.5" /> New category
          </PrimaryButton>
        }
        filters={
          <div className="relative w-full sm:w-64">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
            />
            <FilterInput
              type="search"
              aria-label="Search tags"
              placeholder="Search tags…"
              value={filters.q}
              maxLength={TAG_NAME_MAX}
              onChange={(e) => setFilters({ q: e.target.value })}
              className="pl-8 sm:w-64"
            />
          </div>
        }
      >
        {error && (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(error, "Couldn't load the tags.")}
          </div>
        )}
        {isLoading ? (
          <p className="p-6 text-sm text-muted-foreground">Loading…</p>
        ) : shown.length === 0 ? (
          <EmptyState
            icon={<Tags className="size-12 text-primary/20" />}
            title={needle ? "No tags match" : "No tags yet"}
            hint={needle ? "Try a different search." : "Create a category (e.g. Document type), then its tags."}
          />
        ) : (
          <div className="divide-y divide-border">
            {shown.map((category) => (
              <section key={category.id} className="px-6 py-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-foreground" title={category.name}>
                    {category.name}
                  </h2>
                  <button
                    type="button"
                    aria-label={`Rename ${category.name}`}
                    title={`Rename ${category.name}`}
                    onClick={() => setEditing({ kind: "category", category })}
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Pencil className="size-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete ${category.name}`}
                    title={category.tags.length ? "Delete its tags first" : `Delete ${category.name}`}
                    disabled={category.tags.length > 0}
                    onClick={() => setDeleting({ kind: "category", item: category })}
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                  <GhostButton onClick={() => setEditing({ kind: "tag", category, tag: null })}>
                    <Plus className="size-3.5" /> Tag
                  </GhostButton>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {category.tags.length === 0 && <span className="text-[13px] text-muted-foreground">No tags yet.</span>}
                  {category.tags.map((tag) => (
                    <span
                      key={tag.id}
                      className={cn("inline-flex items-center gap-1 rounded-full py-0.5 pl-2.5 pr-1 text-xs font-medium", tagColorClass(tag.color))}
                    >
                      <span className="max-w-[12rem] truncate" title={tag.name}>
                        {tag.name}
                      </span>
                      <button
                        type="button"
                        aria-label={`Edit ${tag.name}`}
                        title={`Edit ${tag.name}`}
                        onClick={() => setEditing({ kind: "tag", category, tag })}
                        className="rounded-full p-0.5 opacity-70 hover:opacity-100"
                      >
                        <Pencil className="size-3" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${tag.name}`}
                        title={`Delete ${tag.name}`}
                        onClick={() => setDeleting({ kind: "tag", item: tag })}
                        className="rounded-full p-0.5 opacity-70 hover:opacity-100"
                      >
                        <Trash2 className="size-3" />
                      </button>
                    </span>
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
      </ListPage>

      {editing && <EditDialog key={JSON.stringify(editing)} editing={editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        title={`Delete ${deleting?.item.name ?? ""}?`}
        message={
          deleting?.kind === "tag"
            ? "A tag still used by a document can't be deleted; remove it from them first."
            : "The empty category is removed."
        }
        pending={removeMutation.isPending}
        error={removeMutation.error ? formErrorFrom(removeMutation.error) : null}
        onConfirm={() => deleting && removeMutation.mutate(deleting)}
        onCancel={() => {
          setDeleting(null);
          removeMutation.reset();
        }}
      />
    </>
  );
}

function EditDialog({ editing, onClose }: { editing: NonNullable<Editing>; onClose: () => void }) {
  const qc = useQueryClient();
  const isTag = editing.kind === "tag";
  const existing = editing.kind === "tag" ? editing.tag : editing.category;
  const [name, setName] = useState(existing?.name ?? "");
  const [color, setColor] = useState<number>(editing.kind === "tag" ? editing.tag?.color ?? 0 : 0);
  const [errors, setErrors] = useState<FieldErrors>({});

  const mutation = useMutation({
    mutationFn: async () => {
      const clean = name.trim();
      if (editing.kind === "category") {
        return editing.category
          ? updateTagCategory(editing.category.id, { name: clean })
          : createTagCategory({ name: clean });
      }
      return editing.tag
        ? updateTag(editing.tag.id, { name: clean, color })
        : createTag({ category_id: editing.category.id, name: clean, color });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.tags() });
      toast("Saved");
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const title = isTag
    ? existing
      ? `Edit ${existing.name}`
      : `New tag in ${editing.category.name}`
    : existing
      ? `Rename ${existing.name}`
      : "New tag category";

  return (
    <Modal open onClose={onClose} title={title} maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) setErrors({ name: "Name is required." });
          else mutation.mutate();
        }}
      >
        <Field label="Name" required>
          <ErpInput
            autoFocus
            value={name}
            maxLength={TAG_NAME_MAX}
            onChange={(e) => {
              setName(e.target.value);
              setErrors((prev) => clearField(prev, "name"));
            }}
          />
          {errors.name && <p className="text-[13px] text-destructive">{errors.name}</p>}
        </Field>
        {isTag && (
          <Field label="Colour">
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Colour">
              {TAG_COLORS.map((c, index) => (
                <button
                  key={c.label}
                  type="button"
                  role="radio"
                  aria-checked={color === index}
                  aria-label={c.label}
                  title={c.label}
                  onClick={() => setColor(index)}
                  className={cn(
                    "rounded-full px-2 py-0.5 text-[11px] font-medium ring-offset-1",
                    c.className,
                    color === index && "ring-2 ring-foreground/50",
                  )}
                >
                  {name.trim() || c.label}
                </button>
              ))}
            </div>
          </Field>
        )}
        {formErrorFrom(mutation.error) && (
          <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </Button>
        </div>
      </form>
    </Modal>
  );
}
