"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Edit2, X, Save, FileDown } from "lucide-react";
import { cn } from "@/lib/utils";
import type { OrgChartLayoutMode } from "./layoutRules";

/**
 * Shared across every app that renders an org chart (HR, Consultant
 * Management, …) — each app owns its own page, data source, and cache
 * endpoint, but they all render through this one DHTMLX-backed diagram so the
 * integration isn't duplicated per app.
 */
export type SharedOrgChartVariant = "standard" | "with_images" | "redacted";

declare global {
  interface Window {
    dhx?: {
      Diagram: new (container: HTMLElement, config: object) => DiagramInstance;
      DiagramEditor: new (container: HTMLElement, config: object) => EditorInstance;
    };
  }
}

interface DiagramInstance {
  data: { parse: (records: unknown[]) => void };
  paint: () => void;
  destructor: () => void;
  config: { scale: number };
  // Exposed by dhtmlx internally — export.pdf() reads getRootView().node.el's
  // parentNode.innerHTML to build the exported document. Exposed here so we
  // can append a signature footer into that exact DOM subtree right before
  // exporting (see handleExportPDF), the same node the export itself reads.
  getRootView?: () => { node: { el: HTMLElement } };
}

interface EditorInstance {
  parse: (records: unknown[]) => void;
  import: (diagram: DiagramInstance) => void;
  serialize: () => unknown[];
}

/** The sign-off block appended to the bottom of the diagram only at PDF-export
 * time (mirrors the old system's "last updated by [signature] Name / Title /
 * Date" footer on exported org charts), centred under the chart — never shown
 * in the live on-screen view. */
export interface SignatureFooterData {
  name: string;
  title: string | null;
  date: string;
  image: string;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildSignatureFooterElement(sig: SignatureFooterData): HTMLDivElement {
  const el = document.createElement("div");
  el.setAttribute(
    "style",
    "display:flex;align-items:flex-end;justify-content:center;gap:6px;padding:24px 12px 8px;" +
      "font-family:Arial,Helvetica,sans-serif;font-size:11px;color:#111;white-space:nowrap;",
  );
  const line = (label: string) =>
    `<span style="border-bottom:1px solid #111;padding:0 4px 2px;">${label}</span>`;
  el.innerHTML =
    line("last updated by") +
    `<img src="${sig.image}" alt="Signature" style="height:32px;max-width:140px;object-fit:contain;margin:0 4px;" />` +
    line(`Name: ${escapeHtml(sig.name)}`) +
    (sig.title ? line(`Title: ${escapeHtml(sig.title)}`) : "") +
    line(`Date: ${escapeHtml(sig.date)}`);
  return el;
}

/** dhtmlx paints the diagram canvas `#f7f7f7`; on paper that prints as a grey
 * band behind the chart with white page above and below it. Exported in the
 * same HTML as the diagram so the PDF background is plain white. */
const EXPORT_WHITE_BACKGROUND_CSS =
  ".dhx_diagram,.dhx_free_diagram{background:#fff !important;}";

// Module-level loader — script is only appended once regardless of how many instances render
let scriptLoaded = false;
let cssLoaded = false;
const pendingCallbacks: Array<() => void> = [];

// DHTMLX's serialize() attaches internal circular references ($item, etc.) to each
// record. Strip every $-prefixed key so the result is plain JSON-serializable.
function cleanDhtmlxRecords(records: unknown[]): unknown[] {
  return JSON.parse(
    JSON.stringify(records, (key, value) => {
      if (key.startsWith("$") || typeof value === "function") return undefined;
      return value;
    }),
  );
}

function loadDhtmlx(onReady: () => void) {
  if (scriptLoaded && window.dhx) { onReady(); return; }
  pendingCallbacks.push(onReady);
  if (pendingCallbacks.length > 1) return;

  if (!cssLoaded) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "/lib/dhtmlx/diagramWithEditor.min.css";
    document.head.appendChild(link);
    cssLoaded = true;
  }
  const script = document.createElement("script");
  script.src = "/lib/dhtmlx/diagramWithEditor.min.js";
  script.onload = () => {
    scriptLoaded = true;
    pendingCallbacks.splice(0).forEach((fn) => fn());
  };
  document.head.appendChild(script);
}

interface Props {
  records: unknown[];
  variant: SharedOrgChartVariant;
  height?: string;
  onSave?: (records: unknown[]) => void;
  canEdit?: boolean;
  /** When set (chart is currently signed), appended to the bottom of the
   * diagram only for the duration of the PDF export call — never rendered
   * on-screen. */
  signatureFooter?: SignatureFooterData | null;
  /** "rules": the chart is laid out from its layout rules, so there is no
   * hand-arranged layout to edit (see layoutRules.ts). */
  layoutMode?: OrgChartLayoutMode;
}

export function OrgChartDiagram({
  records,
  variant,
  height = "700px",
  onSave,
  canEdit = false,
  signatureFooter = null,
  layoutMode = "manual",
}: Props) {
  const viewContainerRef = useRef<HTMLDivElement>(null);
  const editContainerRef = useRef<HTMLDivElement>(null);
  const diagramRef = useRef<DiagramInstance | null>(null);
  const editorRef = useRef<EditorInstance | null>(null);
  const recordsRef = useRef(records);
  const [isEditMode, setIsEditMode] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    recordsRef.current = records;
  }, [records]);

  useEffect(() => {
    loadDhtmlx(() => setReady(true));
  }, []);

  // DHTMLX's "org" diagram type only ever recomputes node x/y from tree structure —
  // it has no built-in fit/zoom-to-viewport, so a tree wider than the panel renders
  // past its edges at whatever scale was last set. Shrink (or grow, up to 1) the
  // scale so the full width of the tree fits, deriving the natural unscaled width
  // from the currently-rendered scrollWidth rather than reimplementing DHTMLX's
  // layout math ourselves.
  const fitToViewport = useCallback(() => {
    const diagram = diagramRef.current;
    const container = viewContainerRef.current;
    if (!diagram || !container) return;
    requestAnimationFrame(() => {
      const visibleWidth = container.clientWidth;
      const currentScale = diagram.config.scale;
      if (!visibleWidth || !currentScale) return;
      const naturalWidth = container.scrollWidth / currentScale;
      if (!naturalWidth) return;
      const targetScale = Math.min(Math.max(visibleWidth / naturalWidth, 0.25), 1);
      if (Math.abs(targetScale - currentScale) > 0.01) {
        diagram.config.scale = targetScale;
        diagram.paint();
      }
    });
  }, []);

  // Initialize both instances once. Both stay alive — edit mode is toggled via
  // container visibility (DiagramEditor has no destructor method).
  useEffect(() => {
    if (!ready || !viewContainerRef.current || !editContainerRef.current) return;
    const dhx = window.dhx!;

    diagramRef.current?.destructor();
    diagramRef.current = new dhx.Diagram(viewContainerRef.current, {
      type: "org",
      select: true,
      scale: 0.65,
      defaultShapeType: variant === "with_images" ? "img-card" : undefined,
    });
    diagramRef.current.data.parse(recordsRef.current);
    fitToViewport();

    editorRef.current = new dhx.DiagramEditor(editContainerRef.current, {
      type: "org",
      defaultShapeType: variant === "with_images" ? "img-card" : undefined,
    });

    const resizeObserver = new ResizeObserver(() => fitToViewport());
    resizeObserver.observe(viewContainerRef.current);

    return () => {
      resizeObserver.disconnect();
      diagramRef.current?.destructor();
      diagramRef.current = null;
      editorRef.current = null;
    };
  }, [ready, variant, fitToViewport]);

  // Re-parse the view diagram when records prop changes (only in view mode).
  // Intentionally omits isEditMode from deps — exitEdit() already calls data.parse()
  // before setIsEditMode(false), so we must NOT re-parse here on that transition
  // (it would overwrite the new layout with stale pre-save records).
  useEffect(() => {
    if (!isEditMode && diagramRef.current) {
      diagramRef.current.data.parse(records);
      fitToViewport();
    }
  }, [records]); // eslint-disable-line react-hooks/exhaustive-deps

  // Call paint() after the view container becomes visible (isEditMode → false).
  // paint() must NOT be called while the container has display:none — DHTMLX
  // can throw or misbehave. This matches the Odoo pattern: show container first,
  // then paint. This is also what ensures the Save callback actually runs.
  useEffect(() => {
    if (!isEditMode && diagramRef.current) {
      diagramRef.current.paint();
      fitToViewport();
    }
  }, [isEditMode, fitToViewport]);

  function enterEdit() {
    if (!editorRef.current || !diagramRef.current) return;
    editorRef.current.import(diagramRef.current);
    setIsEditMode(true);
  }

  function exitEdit(save: boolean) {
    if (!editorRef.current || !diagramRef.current) return;
    if (save) {
      const newRecords = cleanDhtmlxRecords(editorRef.current.serialize());
      // onSave MUST be called before data.parse(): DHTMLX's parse() mutates the
      // records array in-place by attaching circular $item references. The API
      // client calls JSON.stringify synchronously, so it must run on the clean
      // records before parse() contaminates them.
      if (onSave) onSave(newRecords);
      diagramRef.current.data.parse(newRecords);
    }
    setIsEditMode(false);
  }

  function handleExportPDF() {
    const diagram = diagramRef.current as unknown as {
      export: { pdf: (c: object) => void };
    } & DiagramInstance;
    if (!diagram) return;

    // dhtmlx's export reads getRootView().node.el.parentNode.innerHTML
    // synchronously when .export.pdf() is called (it POSTs that HTML to its
    // conversion service). Append the white-background style and the signature
    // footer into that exact node right before the call, then remove them —
    // they never paint on screen and never affect the interactive view, only
    // the exported document.
    let styleEl: HTMLStyleElement | null = null;
    let footerEl: HTMLElement | null = null;
    if (diagram.getRootView) {
      try {
        const parent = diagram.getRootView().node.el.parentNode as HTMLElement | null;
        if (parent) {
          styleEl = document.createElement("style");
          styleEl.textContent = EXPORT_WHITE_BACKGROUND_CSS;
          parent.appendChild(styleEl);
          if (signatureFooter) {
            footerEl = buildSignatureFooterElement(signatureFooter);
            parent.appendChild(footerEl);
          }
        }
      } catch (err) {
        console.error("Failed to prepare org chart export:", err);
      }
    }

    try {
      diagram.export.pdf({
        name: "org_chart.pdf",
        exportStyles: false,
        pdf: {
          format: "A4",
          scale: 0.55,
          landscape: true,
          displayHeaderFooter: true,
          margin: { top: "15px", bottom: "15px" },
        },
      });
    } finally {
      styleEl?.remove();
      footerEl?.remove();
    }
  }

  const btnBase = "flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md transition-colors";

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2 px-1">
        {!isEditMode ? (
          <>
            {onSave && canEdit && layoutMode === "manual" && (
              <button
                onClick={enterEdit}
                className={cn(btnBase, "border border-border bg-card hover:bg-muted")}
              >
                <Edit2 className="size-3" />
                Edit Layout
              </button>
            )}
            <button
              onClick={handleExportPDF}
              className={cn(btnBase, "border border-border bg-card hover:bg-muted")}
            >
              <FileDown className="size-3" />
              Export PDF
            </button>
            {layoutMode === "rules" && (
              <span className="text-xs text-muted-foreground">
                Arranged automatically from the layout rules — cards can&apos;t be dragged.
              </span>
            )}
          </>
        ) : (
          <>
            <span className="text-xs text-muted-foreground mr-2">Edit mode — drag nodes to rearrange</span>
            <button
              onClick={() => exitEdit(true)}
              className={cn(btnBase, "bg-primary text-primary-foreground hover:bg-primary/90")}
            >
              <Save className="size-3" />
              Save Layout
            </button>
            <button
              onClick={() => exitEdit(false)}
              className={cn(btnBase, "border border-border bg-card hover:bg-muted")}
            >
              <X className="size-3" />
              Cancel
            </button>
          </>
        )}
      </div>

      {/* View container — Diagram, hidden in edit mode */}
      <div
        ref={viewContainerRef}
        style={{ height, width: "100%", display: isEditMode ? "none" : "block", overflow: "auto" }}
      />
      {/* Edit container — DiagramEditor, hidden in view mode */}
      <div
        ref={editContainerRef}
        style={{
          height: "calc(100vh - 200px)",
          width: "100%",
          display: isEditMode ? "block" : "none",
        }}
      />
    </div>
  );
}
