"use client";

import { useCallback, useEffect, useState } from "react";
import {
  GripVertical,
  Loader2,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";

import {
  DndContext,
  PointerSensor,
  useSensor,
  useSensors,
  closestCenter,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  useSortable,
  verticalListSortingStrategy,
  arrayMove,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";

import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { RichTextView } from "@/components/shared/RichTextView";
import { isRichTextEmpty } from "@/lib/rich-text";
import {
  createProcedure,
  deleteProcedure,
  getVersionProcedures,
  updateProcedure,
  type ProcedureNode,
} from "@/lib/sop-tracker";

const MAX_DEPTH = 5;

export function ProcedureManager({
  versionId,
  editable,
}: {
  versionId: string;
  editable: boolean;
}) {
  const [nodes, setNodes] = useState<ProcedureNode[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [addingParent, setAddingParent] = useState<string | "root" | null>(null);
  const [pendingDelete, setPendingDelete] = useState<
    { id: string; name: string; hasChildren: boolean } | null
  >(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
  );

  const reload = useCallback(async () => {
    const tree = await getVersionProcedures(versionId);
    setNodes(tree);
  }, [versionId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getVersionProcedures(versionId)
      .then((tree) => {
        if (!cancelled) setNodes(tree);
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : "Failed to load procedures");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [versionId]);

  async function runMutation(fn: () => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await reload();
      setEditingId(null);
      setAddingParent(null);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteConfirmed() {
    if (!pendingDelete) return;
    const ok = await runMutation(() => deleteProcedure(pendingDelete.id));
    if (ok) setPendingDelete(null);
  }

  // Called when top-level items are reordered via DnD
  function handleRootDragEnd(event: DragEndEvent, siblings: ProcedureNode[]) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const sorted = [...siblings].sort((a, b) => a.sequence - b.sequence);
    const oldIdx = sorted.findIndex((n) => n.id === active.id);
    const newIdx = sorted.findIndex((n) => n.id === over.id);
    if (oldIdx === -1 || newIdx === -1) return;
    const reordered = arrayMove(sorted, oldIdx, newIdx);
    // Optimistic local update
    setNodes(reordered);
    // Persist: assign new sequences based on new positions
    runMutation(() =>
      Promise.all(reordered.map((n: ProcedureNode, i: number) => updateProcedure(n.id, { sequence: i + 1 }))),
    );
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground py-8 justify-center">
        <Loader2 className="size-4 animate-spin" /> Loading procedures…
      </div>
    );
  }

  const empty = nodes.length === 0;

  if (!editable && empty) {
    return (
      <div className="rounded-xl border border-border bg-muted/30 p-8 text-center text-sm text-muted-foreground">
        No procedures defined for this version.
      </div>
    );
  }

  const sorted = [...nodes].sort((a, b) => a.sequence - b.sequence);

  return (
    <div className="space-y-3">
      {error && (
        <p className="text-xs text-destructive">{error}</p>
      )}

      {empty ? (
        <div className="rounded-xl border border-dashed border-border bg-muted/20 p-6 text-center text-sm text-muted-foreground">
          No steps yet. Add the first procedure step below.
        </div>
      ) : (
        <div className="rounded-xl border border-border bg-card divide-y divide-border">
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragEnd={(e) => editable && handleRootDragEnd(e, sorted)}
          >
            <SortableContext
              items={sorted.map((n) => n.id)}
              strategy={verticalListSortingStrategy}
            >
              {sorted.map((n, i) => (
                <ProcedureRow
                  key={n.id}
                  node={n}
                  versionId={versionId}
                  index={`${i + 1}`}
                  editable={editable}
                  busy={busy}
                  editingId={editingId}
                  addingParent={addingParent}
                  onEdit={(id) => {
                    setAddingParent(null);
                    setEditingId(id);
                  }}
                  onAddChild={(id) => {
                    setEditingId(null);
                    setAddingParent(id);
                  }}
                  onCancelForms={() => {
                    setEditingId(null);
                    setAddingParent(null);
                  }}
                  onSaveEdit={(id, name, content) =>
                    runMutation(() => updateProcedure(id, { name, content }))
                  }
                  onDelete={(id, name, hasChildren) =>
                    setPendingDelete({ id, name, hasChildren })
                  }
                  onCreateChild={(parentId, name, content) =>
                    runMutation(() => createProcedure(versionId, { name, content, parent_id: parentId }))
                  }
                  onChildrenReorder={(reordered) =>
                    runMutation(() =>
                      Promise.all(reordered.map((n: ProcedureNode, i: number) => updateProcedure(n.id, { sequence: i + 1 }))),
                    )
                  }
                />
              ))}
            </SortableContext>
          </DndContext>
        </div>
      )}

      {editable && (
        <div>
          {addingParent === "root" ? (
            <ProcedureForm
              busy={busy}
              onCancel={() => setAddingParent(null)}
              onSubmit={(name, content) =>
                runMutation(() => createProcedure(versionId, { name, content }))
              }
            />
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setEditingId(null);
                setAddingParent("root");
              }}
              disabled={busy}
            >
              <Plus className="size-3.5 mr-1.5" />
              Add step
            </Button>
          )}
        </div>
      )}

      <Modal
        open={!!pendingDelete}
        onClose={() => setPendingDelete(null)}
        title="Delete Step"
      >
        <p className="text-sm text-muted-foreground">
          Delete step &quot;{pendingDelete?.name}&quot;
          {pendingDelete?.hasChildren ? " and its sub-steps" : ""}?
        </p>
        {error && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {error}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setPendingDelete(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleDeleteConfirmed}
            disabled={busy}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {busy && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}

function ProcedureRow({
  node,
  versionId,
  index,
  editable,
  busy,
  editingId,
  addingParent,
  onEdit,
  onAddChild,
  onCancelForms,
  onSaveEdit,
  onDelete,
  onCreateChild,
  onChildrenReorder,
}: {
  node: ProcedureNode;
  versionId: string;
  index: string;
  editable: boolean;
  busy: boolean;
  editingId: string | null;
  addingParent: string | "root" | null;
  onEdit: (id: string) => void;
  onAddChild: (id: string) => void;
  onCancelForms: () => void;
  onSaveEdit: (id: string, name: string, content: string) => void;
  onDelete: (id: string, name: string, hasChildren: boolean) => void;
  onCreateChild: (parentId: string, name: string, content: string) => void;
  onChildrenReorder: (reordered: ProcedureNode[]) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } =
    useSortable({ id: node.id, disabled: !editable });

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.5 : 1,
  };

  const children = [...node.children].sort((a, b) => a.sequence - b.sequence);
  const isEditing = editingId === node.id;
  const isAddingHere = addingParent === node.id;
  const canNest = node.depth < MAX_DEPTH - 1;

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
  );

  function handleChildDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const oldIdx = children.findIndex((n) => n.id === active.id);
    const newIdx = children.findIndex((n) => n.id === over.id);
    if (oldIdx === -1 || newIdx === -1) return;
    const reordered = arrayMove(children, oldIdx, newIdx);
    onChildrenReorder(reordered);
  }

  return (
    <div ref={setNodeRef} style={style}>
      <div className="px-4 py-3 group" style={{ paddingLeft: `${1 + node.depth * 1.25}rem` }}>
        {isEditing ? (
          <ProcedureForm
            busy={busy}
            initialName={node.name}
            initialContent={node.content ?? ""}
            onCancel={onCancelForms}
            onSubmit={(name, content) => onSaveEdit(node.id, name, content)}
          />
        ) : (
          <div className="flex items-start gap-2">
            {editable && (
              <button
                type="button"
                aria-label="Drag to reorder"
                className="mt-0.5 shrink-0 cursor-grab active:cursor-grabbing text-muted-foreground opacity-40 group-hover:opacity-100 transition-opacity"
                {...attributes}
                {...listeners}
              >
                <GripVertical className="size-4" />
              </button>
            )}
            <span className="font-mono text-xs font-semibold text-primary shrink-0 mt-0.5">
              {index}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-foreground">{node.name}</p>
              {node.content && !isRichTextEmpty(node.content) && (
                <div className="mt-1.5 text-sm text-muted-foreground">
                  <RichTextView html={node.content} />
                </div>
              )}
            </div>
            {editable && (
              <div className="flex items-center gap-0.5 shrink-0 opacity-60 group-hover:opacity-100 transition-opacity">
                {canNest && (
                  <IconBtn label="Add sub-step" disabled={busy} onClick={() => onAddChild(node.id)}>
                    <Plus className="size-3.5" />
                  </IconBtn>
                )}
                <IconBtn label="Edit" disabled={busy} onClick={() => onEdit(node.id)}>
                  <Pencil className="size-3.5" />
                </IconBtn>
                <IconBtn
                  label="Delete"
                  disabled={busy}
                  danger
                  onClick={() => {
                    onDelete(node.id, node.name, children.length > 0);
                  }}
                >
                  <Trash2 className="size-3.5" />
                </IconBtn>
              </div>
            )}
          </div>
        )}

        {isAddingHere && (
          <div className="mt-3">
            <ProcedureForm
              busy={busy}
              placeholder="Sub-step name"
              onCancel={onCancelForms}
              onSubmit={(name, content) => onCreateChild(node.id, name, content)}
            />
          </div>
        )}
      </div>

      {children.length > 0 && (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragEnd={(e) => editable && handleChildDragEnd(e)}
        >
          <SortableContext
            items={children.map((c) => c.id)}
            strategy={verticalListSortingStrategy}
          >
            {children.map((c, i) => (
              <ProcedureRow
                key={c.id}
                node={c}
                versionId={versionId}
                index={`${index}.${i + 1}`}
                editable={editable}
                busy={busy}
                editingId={editingId}
                addingParent={addingParent}
                onEdit={onEdit}
                onAddChild={onAddChild}
                onCancelForms={onCancelForms}
                onSaveEdit={onSaveEdit}
                onDelete={onDelete}
                onCreateChild={onCreateChild}
                onChildrenReorder={onChildrenReorder}
              />
            ))}
          </SortableContext>
        </DndContext>
      )}
    </div>
  );
}

function IconBtn({
  label,
  onClick,
  disabled,
  danger,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "flex items-center justify-center size-7 rounded-md text-muted-foreground transition-colors disabled:opacity-30",
        danger
          ? "hover:bg-destructive/10 hover:text-destructive"
          : "hover:bg-muted hover:text-foreground",
      )}
    >
      {children}
    </button>
  );
}

function ProcedureForm({
  busy,
  initialName = "",
  initialContent = "",
  placeholder = "Step name",
  onSubmit,
  onCancel,
}: {
  busy: boolean;
  initialName?: string;
  initialContent?: string;
  placeholder?: string;
  onSubmit: (name: string, content: string) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initialName);
  const [content, setContent] = useState(initialContent);
  const [localError, setLocalError] = useState<string | null>(null);

  function submit() {
    if (!name.trim()) {
      setLocalError("Step name is required.");
      return;
    }
    setLocalError(null);
    onSubmit(name.trim(), isRichTextEmpty(content) ? "" : content);
  }

  return (
    <div className="space-y-2 rounded-lg border border-border bg-muted/20 p-3">
      <Input
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder={placeholder}
        disabled={busy}
        autoFocus
      />
      <RichTextEditor
        value={content}
        onChange={setContent}
        disabled={busy}
        minHeightClass="min-h-[4rem]"
        placeholder="Optional detail…"
      />
      {localError && <p className="text-xs text-destructive">{localError}</p>}
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={busy}>
          <X className="size-3.5 mr-1.5" />
          Cancel
        </Button>
        <Button size="sm" onClick={submit} disabled={busy}>
          {busy && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
          Save
        </Button>
      </div>
    </div>
  );
}
