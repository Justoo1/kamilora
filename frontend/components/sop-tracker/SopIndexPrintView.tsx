import React from "react";

// Formal print layout for the SOP index report (Live tab + Snapshots tab) —
// a cover page (logo, "<Company> SOP INDEX" heading, category list, note,
// print timestamp) followed by a flat NUMBER/TITLE table of every document
// with a small logo repeating at the top of every table page, matching the
// legacy Odoo report's PDF output. Driven through the same paged.js pipeline
// as individual SOP document printing (lib/pagedjs-print.ts) — real page
// breaks and a repeating running header aren't achievable with plain
// window.print() on an HTML page, only through that pagination + the
// browser's own print/"Save as PDF" flow.

interface PrintDoc {
  code: string | null;
  name: string;
}

interface PrintCategory {
  key: string;
  type_name: string;
  documents: PrintDoc[];
}

// MM/DD/YYYY HH:MM:SS, matching the legacy Odoo report's "Date Printed" format.
export function formatPrintDateTime(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

// Small top margin — the running header here is just a logo, not the full
// SOP document header table (contrast buildSopPrintCss's 58mm).
export function buildSopIndexPrintCss(): string {
  return `
    @page {
      size: A4;
      margin: 28mm 15mm 18mm 15mm;
      @top-left {
        content: element(sopIndexRunningHeader);
        margin: 0;
        padding: 0;
      }
    }
    .sop-index-running-header { position: running(sopIndexRunningHeader); padding-top: 6mm; }
    body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .pagedjs_page, .pagedjs_pagebox, .pagedjs_page_content { background: #fff !important; }
    .sop-index-doc { font-family: Arial, sans-serif; color: #000; }
    .sop-index-cover { min-height: 245mm; display: flex; flex-direction: column; page-break-after: always; break-after: page; }
    .sop-index-cover img, .sop-index-running-header img { max-height: 48px; max-width: 160px; display: block; }
    .sop-index-running-header img { max-height: 32px; max-width: 120px; }
    .sop-index-cover img { margin-bottom: 24px; }
    .sop-index-cover h1 { text-align: center; font-size: 16px; font-weight: 700; text-decoration: underline; margin: 0 0 32px; }
    .sop-index-categories { font-size: 13px; font-weight: 700; line-height: 1.8; }
    .sop-index-note { font-size: 13px; font-weight: 700; margin-top: 32px; }
    .sop-index-printed-at { margin-top: auto; font-size: 11px; font-weight: 600; }
    .sop-index-table { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 4mm; }
    .sop-index-table th { text-align: left; background: #e0e0e0; border: 1px solid #999; padding: 6px 8px; }
    .sop-index-table td { border: 1px solid #ccc; padding: 5px 8px; }
    .sop-index-table td.code { color: #c00; }
  `;
}

export const SopIndexPrintView = React.forwardRef<
  HTMLDivElement,
  {
    categories: PrintCategory[];
    companyName: string | null;
    logoUrl: string | null;
    printedAt: string;
  }
>(function SopIndexPrintView({ categories, companyName, logoUrl, printedAt }, ref) {
  const allDocs = categories.flatMap((c) => c.documents);
  const title = `${(companyName || "").toUpperCase()} SOP INDEX`;

  return (
    <div ref={ref} className="sop-index-doc">
      <div className="sop-index-cover">
        {logoUrl && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logoUrl} alt="Company logo" />
        )}
        <h1>{title}</h1>
        <div className="sop-index-categories">
          {categories.map((c) => (
            <div key={c.key}>Category : {c.type_name}</div>
          ))}
        </div>
        <p className="sop-index-note">
          For current version and effective dates please see specific SOP.
        </p>
        <div className="sop-index-printed-at">Date Printed : {printedAt}</div>
      </div>

      <div className="sop-index-running-header">
        {logoUrl && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logoUrl} alt="Company logo" />
        )}
      </div>
      <table className="sop-index-table">
        <thead>
          <tr>
            <th style={{ width: "25%" }}>NUMBER</th>
            <th>TITLE</th>
          </tr>
        </thead>
        <tbody>
          {allDocs.map((d, i) => (
            <tr key={i}>
              <td className="code">{d.code ?? "—"}</td>
              <td>{d.name}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
});
