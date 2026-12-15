"use client";

/**
 * Menus (`/website/navigation`): the links at the top of every page (the
 * header) and at the bottom (the footer). Each menu is edited as a whole and
 * saved in one go, its order being the order shown. The header may have one
 * level of sub-items under an item; the footer is a single list.
 *
 * Rows are reordered by dragging the handle (mouse, touch, or the keyboard:
 * Space to pick up, arrows to move, Space to drop) or with the Move up and
 * Move down buttons.
 */

import { useCallback, useEffect, useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, GripVertical, Plus, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, ErpSelect, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import {
  moveItem,
  newDraft,
  placeServerErrors,
  problemsByField,
  rowName,
  toDrafts,
  toPayload,
  validateMenu,
  type DraftItem,
  type Problem,
} from "@/components/website/navigation/nav-model";
import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";
import {
  WEB_LIMITS,
  fetchNav,
  fetchPageOptions,
  saveNav,
  type Nav,
  type NavItem,
  type NavLocation,
  type PageOption,
} from "@/lib/website";

const MENUS: Record<NavLocation, { title: string; hint: string }> = {
  header: {
    title: "Header menu",
    hint: "The links at the top of every page. An item can have sub-items, which open beneath it.",
  },
  footer: {
    title: "Footer menu",
    hint: "The links at the bottom of every page, as a single list.",
  },
};

const iconButton =
  "flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40";

function useReorderSensors() {
  return useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
}

function ItemRow({
  item,
  where,
  index,
  count,
  isChild,
  canEdit,
  pages,
  errors,
  onPatch,
  onMove,
  onRemove,
  children,
}: {
  item: DraftItem;
  /** "Item 2" or "Item 2, sub-item 1". */
  where: string;
  index: number;
  count: number;
  isChild?: boolean;
  canEdit: boolean;
  pages: PageOption[] | undefined;
  errors: FieldErrors;
  onPatch: (patch: Partial<DraftItem>, field: "label" | "target" | "other") => void;
  onMove: (to: number) => void;
  onRemove: () => void;
  /** The item's sub-items (header only). */
  children?: React.ReactNode;
}) {
  const selectId = useId();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.key,
    disabled: !canEdit,
  });
  const labelError = errors[`${item.key}.label`];
  const targetError = errors[`${item.key}.target`];
  const page = item.target === "page" ? pages?.find((p) => p.id === item.page_id) : undefined;

  const options = (pages ?? []).map((p) => ({
    value: p.id,
    label: `${p.title} (${p.path})${p.is_public ? "" : ", not public yet"}`,
  }));

  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 }}
      className={cn("rounded-lg border border-border bg-card", isChild && "bg-muted/20")}
    >
      <div className="flex flex-wrap items-start gap-2 p-3">
        {canEdit && (
          <button
            type="button"
            aria-label={`Drag to reorder ${where}`}
            title="Drag to reorder"
            className={cn(iconButton, "mt-1 cursor-grab active:cursor-grabbing")}
            {...attributes}
            {...listeners}
          >
            <GripVertical className="size-4" aria-hidden="true" />
          </button>
        )}

        <div className="min-w-[10rem] flex-1 basis-40">
          <ErpInput
            aria-label={`${where} label`}
            placeholder="Label, such as About us"
            value={item.label}
            maxLength={WEB_LIMITS.navLabel}
            disabled={!canEdit}
            aria-invalid={labelError ? true : undefined}
            onChange={(e) => onPatch({ label: e.target.value }, "label")}
          />
          {labelError && <p className="mt-1 text-xs text-destructive">{labelError}</p>}
        </div>

        <ErpSelect
          aria-label={`${where} goes to`}
          className="w-36 shrink-0"
          value={item.target}
          disabled={!canEdit}
          onChange={(e) => onPatch({ target: e.target.value === "url" ? "url" : "page" }, "target")}
        >
          <option value="page">A page</option>
          <option value="url">An address</option>
        </ErpSelect>

        <div className="min-w-[12rem] flex-[2] basis-56">
          {item.target === "page" ? (
            <>
              <label htmlFor={selectId} className="sr-only">
                {where} page
              </label>
              <SearchableSelect
                id={selectId}
                floating
                value={item.page_id}
                options={options}
                disabled={!canEdit}
                placeholder={pages ? "Choose a page…" : "Loading pages…"}
                searchPlaceholder="Search pages…"
                onChange={(value) => onPatch({ page_id: value }, "target")}
              />
            </>
          ) : (
            <ErpInput
              aria-label={`${where} address`}
              placeholder="/news or https://example.org"
              value={item.url}
              maxLength={WEB_LIMITS.url}
              disabled={!canEdit}
              aria-invalid={targetError ? true : undefined}
              onChange={(e) => onPatch({ url: e.target.value }, "target")}
            />
          )}
          {targetError && <p className="mt-1 text-xs text-destructive">{targetError}</p>}
          {page && !page.is_public && (
            <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
              Visitors won&apos;t see this item until the page is published.
            </p>
          )}
        </div>

        <label className="flex h-9 shrink-0 items-center gap-1.5 text-[13px]">
          <input
            type="checkbox"
            aria-label={`${where}: open in a new tab`}
            checked={item.open_in_new_tab}
            disabled={!canEdit}
            onChange={(e) => onPatch({ open_in_new_tab: e.target.checked }, "other")}
            className="size-3.5"
          />
          Open in a new tab
        </label>

        {canEdit && (
          <div className="flex h-9 shrink-0 items-center gap-0.5">
            <button
              type="button"
              aria-label={`Move ${where} up`}
              title={index === 0 ? "Already first" : "Move up"}
              disabled={index === 0}
              onClick={() => onMove(index - 1)}
              className={iconButton}
            >
              <ArrowUp className="size-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label={`Move ${where} down`}
              title={index === count - 1 ? "Already last" : "Move down"}
              disabled={index === count - 1}
              onClick={() => onMove(index + 1)}
              className={iconButton}
            >
              <ArrowDown className="size-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label={`Remove ${where}`}
              title="Remove"
              onClick={onRemove}
              className={cn(iconButton, "hover:text-destructive")}
            >
              <Trash2 className="size-4" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
      {children}
    </li>
  );
}

function MenuEditor({
  location,
  initial,
  pages,
  canEdit,
  onDirty,
}: {
  location: NavLocation;
  initial: NavItem[];
  pages: PageOption[] | undefined;
  canEdit: boolean;
  onDirty: (location: NavLocation, dirty: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const sensors = useReorderSensors();
  const { title, hint } = MENUS[location];
  const nested = location === "header";

  const [server, setServer] = useState(initial);
  const [items, setItems] = useState<DraftItem[]>(() => toDrafts(initial));
  const [baseline, setBaseline] = useState(() => JSON.stringify(toPayload(toDrafts(initial), location)));
  const [problems, setProblems] = useState<Problem[]>([]);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [toRemove, setToRemove] = useState<{ key: string; where: string; subItems: number } | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  const dirty = JSON.stringify(toPayload(items, location)) !== baseline;
  useEffect(() => {
    onDirty(location, dirty);
  }, [dirty, location, onDirty]);

  const clearErrors = (field?: string) => {
    setFormError(null);
    if (!field) {
      setProblems([]);
      setErrors({});
      return;
    }
    setProblems((prev) => prev.filter((p) => p.field !== field));
    setErrors((prev) => {
      if (!(field in prev)) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
  };

  const load = (rows: NavItem[]) => {
    const drafts = toDrafts(rows);
    setServer(rows);
    setItems(drafts);
    setBaseline(JSON.stringify(toPayload(drafts, location)));
    clearErrors();
  };

  const save = useMutation({
    mutationFn: () => saveNav(location, toPayload(items, location)),
    onSuccess: (nav: Nav) => {
      load(nav[location]);
      queryClient.setQueryData(queryKeys.website.nav(), nav);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
      toast("Saved");
    },
    onError: (err) => {
      const { byField, rest } = placeServerErrors(fieldErrorsFrom(err), items);
      setErrors(byField);
      setProblems([]);
      setFormError(rest.length > 0 ? rest.join(" ") : formErrorFrom(err, "Couldn't save the menu."));
    },
  });

  const submit = () => {
    const found = validateMenu(items, location, pages);
    setProblems(found);
    setErrors(problemsByField(found));
    setFormError(null);
    if (found.length > 0) return;
    save.mutate();
  };

  /** Changes one row, top-level or a sub-item, found by its key. */
  const patchItem = (key: string, patch: Partial<DraftItem>, field: "label" | "target" | "other") => {
    setItems((prev) =>
      prev.map((item) =>
        item.key === key
          ? { ...item, ...patch }
          : { ...item, children: item.children.map((child) => (child.key === key ? { ...child, ...patch } : child)) },
      ),
    );
    if (field === "other") setFormError(null);
    else clearErrors(`${key}.${field}`);
  };

  const removeItem = (key: string) => {
    setItems((prev) =>
      prev
        .filter((item) => item.key !== key)
        .map((item) => ({ ...item, children: item.children.filter((child) => child.key !== key) })),
    );
    // Rows are named by position, so what was listed no longer points at the right ones.
    clearErrors();
  };

  const moveTop = (from: number, to: number) => {
    setItems((prev) => moveItem(prev, from, to));
    clearErrors();
  };
  const moveChild = (parentKey: string, from: number, to: number) => {
    setItems((prev) =>
      prev.map((item) => (item.key === parentKey ? { ...item, children: moveItem(item.children, from, to) } : item)),
    );
    clearErrors();
  };
  const addChild = (parentKey: string) => {
    setItems((prev) =>
      prev.map((item) => (item.key === parentKey ? { ...item, children: [...item.children, newDraft()] } : item)),
    );
    clearErrors(`${parentKey}.children`);
  };

  const dragEnd = (list: DraftItem[], move: (from: number, to: number) => void) => (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const from = list.findIndex((i) => i.key === active.id);
    const to = list.findIndex((i) => i.key === over.id);
    if (from !== -1 && to !== -1) move(from, to);
  };

  const full = items.length >= WEB_LIMITS.navItems;

  return (
    <section aria-label={title} className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border px-5 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          <p className="text-[13px] text-muted-foreground">{hint}</p>
        </div>
        {canEdit && (
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              disabled={!dirty || save.isPending}
              title={!dirty ? "Nothing has changed yet" : undefined}
              onClick={() => setConfirmDiscard(true)}
            >
              Discard changes
            </GhostButton>
            <PrimaryButton
              disabled={!dirty || save.isPending}
              title={!dirty ? "Nothing has changed yet" : undefined}
              onClick={submit}
            >
              {save.isPending ? "Saving…" : `Save ${location} menu`}
            </PrimaryButton>
          </div>
        )}
      </div>

      <div className="space-y-3 p-5">
        {problems.length > 0 && (
          <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <p className="font-medium">
              Fix {problems.length === 1 ? "this problem" : `these ${problems.length} problems`} before saving:
            </p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {problems.map((p, i) => (
                <li key={i}>
                  {p.where}: {p.message}
                </li>
              ))}
            </ul>
          </div>
        )}
        {formError && (
          <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </p>
        )}

        {items.length === 0 && (
          <p className="py-6 text-center text-sm text-muted-foreground">
            This menu has 0 items, so visitors see no links here.
          </p>
        )}

        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={dragEnd(items, moveTop)}>
          <SortableContext items={items.map((i) => i.key)} strategy={verticalListSortingStrategy}>
            <ul className="space-y-3" aria-label={`${title} items`}>
              {items.map((item, index) => {
                const where = rowName(index);
                const childrenError = errors[`${item.key}.children`];
                const childrenFull = item.children.length >= WEB_LIMITS.navChildren;
                return (
                  <ItemRow
                    key={item.key}
                    item={item}
                    where={where}
                    index={index}
                    count={items.length}
                    canEdit={canEdit}
                    pages={pages}
                    errors={errors}
                    onPatch={(patch, field) => patchItem(item.key, patch, field)}
                    onMove={(to) => moveTop(index, to)}
                    onRemove={() =>
                      item.children.length > 0
                        ? setToRemove({ key: item.key, where, subItems: item.children.length })
                        : removeItem(item.key)
                    }
                  >
                    {nested && (item.children.length > 0 || canEdit) && (
                      <div className="space-y-2 border-t border-border px-3 py-3 sm:pl-12">
                        {item.children.length > 0 && (
                          <DndContext
                            sensors={sensors}
                            collisionDetection={closestCenter}
                            onDragEnd={dragEnd(item.children, (from, to) => moveChild(item.key, from, to))}
                          >
                            <SortableContext items={item.children.map((c) => c.key)} strategy={verticalListSortingStrategy}>
                              <ul className="space-y-2" aria-label={`${where} sub-items`}>
                                {item.children.map((child, childIndex) => (
                                  <ItemRow
                                    key={child.key}
                                    item={child}
                                    where={rowName(index, childIndex)}
                                    index={childIndex}
                                    count={item.children.length}
                                    isChild
                                    canEdit={canEdit}
                                    pages={pages}
                                    errors={errors}
                                    onPatch={(patch, field) => patchItem(child.key, patch, field)}
                                    onMove={(to) => moveChild(item.key, childIndex, to)}
                                    onRemove={() => removeItem(child.key)}
                                  />
                                ))}
                              </ul>
                            </SortableContext>
                          </DndContext>
                        )}
                        {childrenError && <p className="text-xs text-destructive">{childrenError}</p>}
                        {canEdit && (
                          <GhostButton
                            disabled={childrenFull}
                            title={childrenFull ? `An item can have up to ${WEB_LIMITS.navChildren} sub-items` : undefined}
                            onClick={() => addChild(item.key)}
                          >
                            <Plus className="size-3.5" aria-hidden="true" />
                            Add a sub-item to {where}
                          </GhostButton>
                        )}
                      </div>
                    )}
                  </ItemRow>
                );
              })}
            </ul>
          </SortableContext>
        </DndContext>

        {canEdit && (
          <GhostButton
            disabled={full}
            title={full ? `A menu can have up to ${WEB_LIMITS.navItems} items` : undefined}
            onClick={() => {
              setItems((prev) => [...prev, newDraft()]);
              setFormError(null);
            }}
          >
            <Plus className="size-3.5" aria-hidden="true" />
            Add an item to the {location}
          </GhostButton>
        )}
      </div>

      <ConfirmDialog
        open={toRemove !== null}
        title={`Remove ${toRemove?.where ?? "this item"}?`}
        message={`Its ${toRemove?.subItems === 1 ? "sub-item is" : `${toRemove?.subItems ?? 0} sub-items are`} removed with it. Nothing changes on the site until you save.`}
        confirmLabel="Remove"
        destructive
        onConfirm={() => {
          if (toRemove) removeItem(toRemove.key);
          setToRemove(null);
        }}
        onCancel={() => setToRemove(null)}
      />
      <ConfirmDialog
        open={confirmDiscard}
        title={`Discard changes to the ${location} menu?`}
        message="The menu goes back to how it was last saved."
        confirmLabel="Discard"
        destructive
        onConfirm={() => {
          load(server);
          setConfirmDiscard(false);
        }}
        onCancel={() => setConfirmDiscard(false)}
      />
    </section>
  );
}

function MenusInner() {
  const canEdit = useAppPermissions("website").canUpdate;
  const [dirty, setDirty] = useState<Record<NavLocation, boolean>>({ header: false, footer: false });
  const { dialog } = useUnsavedChanges(dirty.header || dirty.footer);

  const { data: nav, error } = useQuery({ queryKey: queryKeys.website.nav(), queryFn: fetchNav });
  const { data: pages, error: pagesError } = useQuery({
    queryKey: queryKeys.website.pages.options(),
    queryFn: fetchPageOptions,
  });

  const onDirty = useCallback(
    (location: NavLocation, value: boolean) =>
      setDirty((prev) => (prev[location] === value ? prev : { ...prev, [location]: value })),
    [],
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="Menus" crumbs={[{ label: "Website", href: "/website" }]} />
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-6">
        {(error || pagesError) && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {error
              ? formErrorFrom(error, "Couldn't load the menus.")
              : formErrorFrom(pagesError, "Couldn't load the list of pages.")}
          </div>
        )}
        {!canEdit && (
          <p className="rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
            You can view the menus but not change them.
          </p>
        )}
        {nav ? (
          (["header", "footer"] as const).map((location) => (
            <MenuEditor
              key={location}
              location={location}
              initial={nav[location]}
              pages={pages}
              canEdit={canEdit}
              onDirty={onDirty}
            />
          ))
        ) : (
          !error && <p className="text-sm text-muted-foreground">Loading menus…</p>
        )}
      </div>
      {dialog}
    </div>
  );
}

export function MenusEditor() {
  return <WebsiteGate>{() => <MenusInner />}</WebsiteGate>;
}
