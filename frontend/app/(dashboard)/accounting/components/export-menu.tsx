"use client";

import { useRef, useState, useEffect } from "react";
import { ChevronDown, FileSpreadsheet, Printer } from "lucide-react";

interface ExportMenuProps {
  onPrint: () => void;
  onExcel: () => void;
  disabled?: boolean;
}

export function ExportMenu({ onPrint, onExcel, disabled = false }: ExportMenuProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  return (
    <div ref={containerRef} style={{ position: "relative", display: "inline-block" }}>
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-9 items-center gap-1.5 rounded-md border border-border bg-card px-3 text-sm font-medium text-foreground transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Export
        <ChevronDown className="size-3.5 text-muted-foreground" />
      </button>

      {open && (
        <div className="absolute right-0 top-full z-50 mt-1.5 min-w-44 overflow-hidden rounded-md border border-border bg-card shadow-md">
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onPrint();
            }}
            className="flex w-full items-center gap-2.5 px-3 py-2 text-sm text-foreground hover:bg-muted/50"
          >
            <Printer className="size-4 shrink-0 text-muted-foreground" />
            Print / Save PDF
          </button>
          <div className="mx-2 border-t border-border" />
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onExcel();
            }}
            className="flex w-full items-center gap-2.5 px-3 py-2 text-sm text-foreground hover:bg-muted/50"
          >
            <FileSpreadsheet className="size-4 shrink-0 text-muted-foreground" />
            Export to Excel
          </button>
        </div>
      )}
    </div>
  );
}
