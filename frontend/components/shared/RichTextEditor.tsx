"use client";

import { useEffect, useState } from "react";
import { useEditor, EditorContent, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Table } from "@tiptap/extension-table";
import { TableRow } from "@tiptap/extension-table-row";
import { TableHeader } from "@tiptap/extension-table-header";
import { TableCell } from "@tiptap/extension-table-cell";
import {
  Bold, Italic, Strikethrough, Heading2, Heading3,
  List, ListOrdered, Quote, Table as TableIcon,
  Undo2, Redo2, RemoveFormatting, Columns3, Rows3, Trash2,
  ChevronDown, ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface Props {
  value: string;
  onChange: (html: string) => void;
  disabled?: boolean;
  /** Show content in a non-editable bordered box, identical to edit mode but without toolbar. */
  readOnly?: boolean;
  placeholder?: string;
  /** Accessible name for the editable area, when no <label> points at it. */
  ariaLabel?: string;
  /** Min height of the editable area, e.g. "min-h-[6rem]". */
  minHeightClass?: string;
  /** Max height before the editable area scrolls, e.g. "max-h-64". */
  maxHeightClass?: string;
  className?: string;
}

const toolbarBtnClass =
  "flex items-center justify-center size-7 rounded text-muted-foreground hover:bg-muted hover:text-foreground transition-colors disabled:opacity-40 disabled:pointer-events-none data-[state=open]:bg-muted data-[state=open]:text-foreground";

function clamp(n: number, min: number, max: number) {
  if (Number.isNaN(n)) return min;
  return Math.min(Math.max(n, min), max);
}

function Btn({
  onClick, active, disabled, title, children,
}: {
  onClick: () => void;
  active?: boolean;
  disabled?: boolean;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={title}
      className={cn(toolbarBtnClass, active && "bg-muted text-foreground")}
    >
      {children}
    </button>
  );
}

function InsertTableButton({ editor }: { editor: Editor }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(3);
  const [cols, setCols] = useState(3);
  const [withHeaderRow, setWithHeaderRow] = useState(true);

  function handleInsert(e: React.FormEvent) {
    e.preventDefault();
    editor
      .chain()
      .focus()
      .insertTable({ rows: clamp(rows, 1, 20), cols: clamp(cols, 1, 10), withHeaderRow })
      .run();
    setOpen(false);
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        type="button"
        onMouseDown={(e) => e.preventDefault()}
        title="Insert table"
        aria-label="Insert table"
        className={toolbarBtnClass}
      >
        <TableIcon className="size-3.5" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-56" onCloseAutoFocus={(e) => e.preventDefault()}>
        <form onSubmit={handleInsert} className="flex flex-col gap-3">
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Insert table
          </p>
          <div className="grid grid-cols-2 gap-2">
            <label className="flex flex-col gap-1">
              <span className="text-xs text-muted-foreground">Rows</span>
              <input
                type="number"
                min={1}
                max={20}
                value={rows}
                onChange={(e) => setRows(Number(e.target.value))}
                className="rounded-md border border-input bg-background px-2 py-1 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs text-muted-foreground">Columns</span>
              <input
                type="number"
                min={1}
                max={10}
                value={cols}
                onChange={(e) => setCols(Number(e.target.value))}
                className="rounded-md border border-input bg-background px-2 py-1 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </label>
          </div>
          <label className="flex items-center gap-2 text-xs text-foreground">
            <input
              type="checkbox"
              checked={withHeaderRow}
              onChange={(e) => setWithHeaderRow(e.target.checked)}
              className="size-3.5 rounded border-input accent-primary"
            />
            Header row
          </label>
          <button
            type="submit"
            className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Insert
          </button>
        </form>
      </PopoverContent>
    </Popover>
  );
}

function TableMenuButton({ editor }: { editor: Editor }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        type="button"
        onMouseDown={(e) => e.preventDefault()}
        title="Table options"
        aria-label="Table options"
        className={cn(toolbarBtnClass, "bg-muted text-foreground")}
      >
        <TableIcon className="size-3.5" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" onCloseAutoFocus={(e) => e.preventDefault()}>
        <DropdownMenuItem onSelect={() => editor.chain().focus().addRowBefore().run()}>
          <Rows3 /> Insert row above
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => editor.chain().focus().addRowAfter().run()}>
          <Rows3 /> Insert row below
        </DropdownMenuItem>
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => editor.chain().focus().deleteRow().run()}
        >
          <Trash2 /> Delete row
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => editor.chain().focus().addColumnBefore().run()}>
          <Columns3 /> Insert column left
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => editor.chain().focus().addColumnAfter().run()}>
          <Columns3 /> Insert column right
        </DropdownMenuItem>
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => editor.chain().focus().deleteColumn().run()}
        >
          <Trash2 /> Delete column
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => editor.chain().focus().deleteTable().run()}
        >
          <Trash2 /> Delete table
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Toolbar({
  editor,
  collapsed,
  onToggleCollapse,
}: {
  editor: Editor;
  collapsed: boolean;
  onToggleCollapse: () => void;
}) {
  const inTable = editor.isActive("table");
  return (
    <div className="flex flex-wrap items-center gap-0.5 border-b border-input bg-muted/30 px-1.5 py-1">
      <Btn
        title={collapsed ? "Expand editor" : "Minimize editor"}
        onClick={onToggleCollapse}
      >
        {collapsed ? <ChevronRight className="size-3.5" /> : <ChevronDown className="size-3.5" />}
      </Btn>
      {collapsed ? (
        <span className="px-1.5 text-xs text-muted-foreground">Minimized — click to expand</span>
      ) : (
      <>
      <span className="mx-1 h-4 w-px bg-border" />
      <Btn title="Bold" active={editor.isActive("bold")}
        onClick={() => editor.chain().focus().toggleBold().run()}>
        <Bold className="size-3.5" />
      </Btn>
      <Btn title="Italic" active={editor.isActive("italic")}
        onClick={() => editor.chain().focus().toggleItalic().run()}>
        <Italic className="size-3.5" />
      </Btn>
      <Btn title="Strikethrough" active={editor.isActive("strike")}
        onClick={() => editor.chain().focus().toggleStrike().run()}>
        <Strikethrough className="size-3.5" />
      </Btn>
      <span className="mx-1 h-4 w-px bg-border" />
      <Btn title="Heading" active={editor.isActive("heading", { level: 2 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}>
        <Heading2 className="size-3.5" />
      </Btn>
      <Btn title="Subheading" active={editor.isActive("heading", { level: 3 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}>
        <Heading3 className="size-3.5" />
      </Btn>
      <Btn title="Bullet list" active={editor.isActive("bulletList")}
        onClick={() => editor.chain().focus().toggleBulletList().run()}>
        <List className="size-3.5" />
      </Btn>
      <Btn title="Numbered list" active={editor.isActive("orderedList")}
        onClick={() => editor.chain().focus().toggleOrderedList().run()}>
        <ListOrdered className="size-3.5" />
      </Btn>
      <Btn title="Quote" active={editor.isActive("blockquote")}
        onClick={() => editor.chain().focus().toggleBlockquote().run()}>
        <Quote className="size-3.5" />
      </Btn>
      <span className="mx-1 h-4 w-px bg-border" />
      {inTable ? <TableMenuButton editor={editor} /> : <InsertTableButton editor={editor} />}
      <span className="mx-1 h-4 w-px bg-border" />
      <Btn title="Clear formatting"
        onClick={() => editor.chain().focus().unsetAllMarks().clearNodes().run()}>
        <RemoveFormatting className="size-3.5" />
      </Btn>
      <Btn title="Undo" disabled={!editor.can().undo()}
        onClick={() => editor.chain().focus().undo().run()}>
        <Undo2 className="size-3.5" />
      </Btn>
      <Btn title="Redo" disabled={!editor.can().redo()}
        onClick={() => editor.chain().focus().redo().run()}>
        <Redo2 className="size-3.5" />
      </Btn>
      </>
      )}
    </div>
  );
}

export function RichTextEditor({
  value,
  onChange,
  disabled,
  readOnly,
  placeholder,
  ariaLabel,
  minHeightClass = "min-h-[6rem]",
  maxHeightClass = "max-h-64",
  className,
}: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: true,
    editable: !disabled && !readOnly,
    extensions: [
      StarterKit,
      Table.configure({ resizable: true }),
      TableRow,
      TableHeader,
      TableCell,
    ],
    content: value || "",
    editorProps: {
      attributes: {
        class: cn("rich-text px-3 py-2 focus:outline-none", minHeightClass),
        "data-placeholder": placeholder ?? "",
        ...(ariaLabel ? { "aria-label": ariaLabel } : {}),
      },
    },
    onUpdate: ({ editor }) => onChange(editor.getHTML()),
  });

  // Keep editor in sync when the value is replaced externally
  // (e.g. opening edit mode with an existing note).
  useEffect(() => {
    if (!editor) return;
    if (value !== editor.getHTML()) {
      editor.commands.setContent(value || "", { emitUpdate: false });
    }
  }, [value, editor]);

  useEffect(() => {
    editor?.setEditable(!disabled && !readOnly);
  }, [disabled, readOnly, editor]);

  return (
    <div
      className={cn(
        "rich-text-editor rounded-md border border-input bg-background overflow-hidden",
        !readOnly && "focus-within:ring-2 focus-within:ring-ring",
        disabled && "opacity-50 pointer-events-none",
        className,
      )}
    >
      {editor && !readOnly && (
        <Toolbar
          editor={editor}
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((c) => !c)}
        />
      )}
      {/* Editor stays mounted while collapsed so content is never lost. */}
      <div className={cn("overflow-y-auto", maxHeightClass, collapsed && "hidden")}>
        <EditorContent editor={editor} />
      </div>
    </div>
  );
}
