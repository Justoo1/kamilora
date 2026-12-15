"use client";

/**
 * The page's blocks as a list: pick one to edit, drag (or use the arrow
 * buttons, or the keyboard) to reorder, duplicate, hide, remove, and add a
 * new one from the menu of block kinds.
 */

import { useState } from "react";
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, Copy, Eye, EyeOff, GripVertical, Plus, Trash2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { GhostButton } from "@/components/erp";
import {
  BLOCK_HINTS,
  BLOCK_LABELS,
  BLOCK_LIMITS,
  BLOCK_TYPES,
  blockSummary,
  type Block,
  type BlockType,
} from "@/lib/website-blocks";

export function moveBlock(blocks: Block[], from: number, to: number): Block[] {
  if (from === to || from < 0 || to < 0 || from >= blocks.length || to >= blocks.length) return blocks;
  const next = [...blocks];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

function Row({
  block,
  index,
  count,
  selected,
  problem,
  disabled,
  onSelect,
  onMove,
  onDuplicate,
  onToggleHidden,
  onRemove,
  full,
}: {
  block: Block;
  index: number;
  count: number;
  selected: boolean;
  problem: boolean;
  disabled: boolean;
  full: boolean;
  onSelect: () => void;
  onMove: (to: number) => void;
  onDuplicate: () => void;
  onToggleHidden: () => void;
  onRemove: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: block.id, disabled });
  const summary = blockSummary(block);
  const label = BLOCK_LABELS[block.type];
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`rounded-md border ${selected ? "border-primary bg-primary/5" : problem ? "border-destructive/50" : "border-border"} ${isDragging ? "z-10 opacity-70 shadow-lg" : ""}`}
    >
      <div className="flex items-center gap-1 px-1.5 py-1.5">
        {!disabled && (
          <button
            type="button"
            className="flex size-6 shrink-0 cursor-grab items-center justify-center rounded text-muted-foreground hover:bg-muted"
            aria-label={`Move ${label}. Press space, then the arrow keys.`}
            title="Drag to move"
            {...attributes}
            {...listeners}
          >
            <GripVertical className="size-3.5" />
          </button>
        )}
        <button type="button" onClick={onSelect} aria-pressed={selected} className="min-w-0 flex-1 text-left">
          <span className={`block truncate text-[13px] font-medium ${block.section.hidden ? "text-muted-foreground line-through" : ""}`}>{label}</span>
          {(summary || problem || block.section.hidden) && (
            <span className="block truncate text-xs text-muted-foreground" title={summary}>
              {problem ? <span className="text-destructive">Needs attention</span> : block.section.hidden ? "Hidden from visitors" : summary}
            </span>
          )}
        </button>
      </div>
      {selected && !disabled && (
        <div className="flex items-center gap-0.5 border-t border-border px-1.5 py-1">
          <Tool label="Move up" disabled={index === 0} onClick={() => onMove(index - 1)}>
            <ArrowUp className="size-3.5" />
          </Tool>
          <Tool label="Move down" disabled={index === count - 1} onClick={() => onMove(index + 1)}>
            <ArrowDown className="size-3.5" />
          </Tool>
          <Tool label={full ? `A page can hold up to ${BLOCK_LIMITS.blocks} blocks` : "Duplicate"} disabled={full} onClick={onDuplicate}>
            <Copy className="size-3.5" />
          </Tool>
          <Tool label={block.section.hidden ? "Show to visitors" : "Hide from visitors"} onClick={onToggleHidden}>
            {block.section.hidden ? <Eye className="size-3.5" /> : <EyeOff className="size-3.5" />}
          </Tool>
          <span className="flex-1" />
          <Tool label="Remove" onClick={onRemove}>
            <Trash2 className="size-3.5" />
          </Tool>
        </div>
      )}
    </li>
  );
}

function Tool({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="flex size-7 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
    >
      {children}
    </button>
  );
}

export function BlockListPanel({
  blocks,
  selectedId,
  problemIds,
  disabled,
  hasSources,
  onSelect,
  onReorder,
  onAdd,
  onDuplicate,
  onToggleHidden,
  onRemove,
}: {
  blocks: Block[];
  selectedId: string | null;
  problemIds: Set<string>;
  disabled: boolean;
  /** Whether any app offers content for a "Live content" block. */
  hasSources: boolean;
  onSelect: (id: string) => void;
  onReorder: (next: Block[]) => void;
  onAdd: (type: BlockType) => void;
  onDuplicate: (id: string) => void;
  onToggleHidden: (id: string) => void;
  onRemove: (id: string) => void;
}) {
  const [adding, setAdding] = useState(false);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const full = blocks.length >= BLOCK_LIMITS.blocks;

  function onDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const from = blocks.findIndex((b) => b.id === active.id);
    const to = blocks.findIndex((b) => b.id === over.id);
    onReorder(moveBlock(blocks, from, to));
  }

  const kinds = BLOCK_TYPES.filter((t) => t !== "source" || hasSources);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2">
        <h2 className="text-[13px] font-semibold">
          Blocks <span className="font-normal text-muted-foreground">({blocks.length})</span>
        </h2>
        {!disabled && (
          <GhostButton disabled={full} title={full ? `A page can hold up to ${BLOCK_LIMITS.blocks} blocks.` : undefined} onClick={() => setAdding(true)}>
            <Plus className="size-3.5" aria-hidden="true" />
            Add
          </GhostButton>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {blocks.length === 0 ? (
          <p className="py-8 text-center text-[13px] text-muted-foreground">
            This page is empty.{!disabled && " Add a block to start."}
          </p>
        ) : (
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={blocks.map((b) => b.id)} strategy={verticalListSortingStrategy}>
              <ul className="space-y-1.5">
                {blocks.map((block, i) => (
                  <Row
                    key={block.id}
                    block={block}
                    index={i}
                    count={blocks.length}
                    selected={block.id === selectedId}
                    problem={problemIds.has(block.id)}
                    disabled={disabled}
                    full={full}
                    onSelect={() => onSelect(block.id)}
                    onMove={(to) => onReorder(moveBlock(blocks, i, to))}
                    onDuplicate={() => onDuplicate(block.id)}
                    onToggleHidden={() => onToggleHidden(block.id)}
                    onRemove={() => onRemove(block.id)}
                  />
                ))}
              </ul>
            </SortableContext>
          </DndContext>
        )}
      </div>

      <Modal open={adding} onClose={() => setAdding(false)} title="Add a block" maxWidth="max-w-2xl">
        <p className="mb-3 text-sm text-muted-foreground">
          {selectedId ? "The new block goes under the one you have selected." : "The new block goes at the end of the page."}
        </p>
        <ul className="grid gap-2 sm:grid-cols-2">
          {kinds.map((type) => (
            <li key={type}>
              <button
                type="button"
                className="h-full w-full rounded-md border border-border p-3 text-left hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => {
                  onAdd(type);
                  setAdding(false);
                }}
              >
                <span className="block text-sm font-medium">{BLOCK_LABELS[type]}</span>
                <span className="block text-[13px] text-muted-foreground">{BLOCK_HINTS[type]}</span>
              </button>
            </li>
          ))}
        </ul>
      </Modal>
    </div>
  );
}
