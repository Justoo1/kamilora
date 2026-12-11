// ── paged.js-driven print/PDF rendering ────────────────────────────────────
//
// Browsers don't implement CSS Paged Media margin boxes or counter(pages)
// when printing, so `window.print()` alone can't repeat a real "Page X of Y"
// value across pages. paged.js polyfills that layout in the DOM first, then
// we walk its output to fill in the actual page numbers before printing.
//
// paged.js's dist bundle isn't safe to `import("pagedjs")` through Next.js's
// bundler (Turbopack) — bundling/transforming it corrupts one of its bundled
// legacy polyfills at runtime ("contains.call is not a function"). It's
// vendored as a plain script instead (same pattern as public/lib/dhtmlx —
// see OrgChartDiagram.tsx), which runs it exactly as paged.js's own docs
// demonstrate (a raw <script> tag setting `window.Paged`), sidestepping the
// bundler entirely. Re-copy public/lib/pagedjs/paged.js from
// node_modules/pagedjs/dist/paged.js whenever the `pagedjs` npm version bumps.

declare global {
  interface Window {
    Paged?: {
      Previewer: new () => PagedPreviewer;
    };
  }
}

interface PagedPage {
  removeListeners?: () => void;
}

interface PagedPreviewer {
  preview(
    content: HTMLElement,
    stylesheets: string[],
    renderTo: HTMLElement,
  ): Promise<{ total: number; pages?: PagedPage[] }>;
}

let pagedScriptPromise: Promise<void> | null = null;

function loadPagedScript(): Promise<void> {
  if (window.Paged) return Promise.resolve();
  if (!pagedScriptPromise) {
    pagedScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/lib/pagedjs/paged.js";
      script.onload = () => resolve();
      script.onerror = () => reject(new Error("Failed to load paged.js"));
      document.head.appendChild(script);
    });
  }
  return pagedScriptPromise;
}

export interface PagedPrintOptions {
  source: HTMLElement;
  css: string;
  title?: string;
}

export async function printPagedDocument({ source, css, title }: PagedPrintOptions): Promise<void> {
  await loadPagedScript();
  const Paged = window.Paged;
  if (!Paged) throw new Error("paged.js failed to load");

  const root = document.createElement("div");
  root.id = "pagedjs-print-root";
  // Laid out for real (so paged.js's own measurements are correct — opacity,
  // unlike display:none, doesn't affect layout) but invisible and out of
  // normal flow while pagination runs, so the user never sees an unstyled
  // flash of the paginated preview on top of the app. Restored to normal
  // right before window.print() below, since print rendering shouldn't be
  // trusted to respect position:fixed the same way screen rendering does.
  root.style.position = "fixed";
  root.style.top = "0";
  root.style.left = "0";
  root.style.opacity = "0";
  root.style.pointerEvents = "none";
  document.body.appendChild(root);

  const previousTitle = document.title;
  if (title) document.title = title;

  // paged.js's stylesheet loader expects a URL it can fetch, not an inline
  // { name: css } object (passing one crashes inside its internals trying to
  // treat it like a DOM node) — a blob: URL satisfies that unconditionally.
  const cssUrl = URL.createObjectURL(new Blob([css], { type: "text/css" }));

  const cleanup = () => {
    root.remove();
    URL.revokeObjectURL(cssUrl);
    document.title = previousTitle;
    window.removeEventListener("afterprint", cleanup);
  };
  window.addEventListener("afterprint", cleanup);

  try {
    const previewer = new Paged.Previewer();
    // Clone rather than hand over the live node: `source` is a React-managed
    // ref, and paged.js may reparent whatever it's given into `renderTo` —
    // doing that to a node React still owns risks a reconciliation conflict
    // on the next render/unmount.
    const contentClone = source.cloneNode(true) as HTMLElement;
    const flow = await previewer.preview(contentClone, [cssUrl], root);

    const pages = Array.from(root.querySelectorAll<HTMLElement>(".pagedjs_page"));
    const total = flow.total ?? pages.length;
    pages.forEach((page, index) => {
      const valueEl = page.querySelector<HTMLElement>(".sop-page-number-value");
      const totalEl = page.querySelector<HTMLElement>(".sop-page-total-value");
      if (valueEl) valueEl.textContent = String(index + 1);
      if (totalEl) totalEl.textContent = String(total);
    });

    // We're done reading the layout — disconnect paged.js's own ResizeObservers
    // (one per page) rather than leave them watching. Print-media activation
    // reflows the whole document (our globals.css rule hides everything else),
    // and that reflow can otherwise reach one of these listeners mid-print and
    // crash inside paged.js's internals trying to read a since-detached node.
    flow.pages?.forEach((p) => {
      try {
        p.removeListeners?.();
      } catch {
        // best-effort — a console error here would be harmless noise anyway
      }
    });

    root.style.position = "static";
    root.style.opacity = "1";
    root.style.pointerEvents = "auto";
    window.print();
  } catch (err) {
    cleanup();
    throw err;
  }
}
