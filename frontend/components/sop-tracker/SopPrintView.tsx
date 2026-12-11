import React from "react";

import { useBrand } from "@/context/brand-context";
import { richTextToPlain, sanitizeRichText } from "@/lib/rich-text";
import type {
  DocumentResponse,
  ProcedureNode,
  VersionListItem,
  VersionResponse,
} from "@/lib/sop-tracker";

// Shared print-preview building blocks for SOP documents — used by the
// document details page ("View Document" / "Preview PDF") and by My Readings
// (print icon). Kept in one place so both stay in sync.

// Safety is last because it's frequently blank ("N/A") — pushing it past the
// sections that actually carry content (materials/procedure/references/
// attachments) keeps the printed report from front-loading empty sections.
const PRINT_SECTIONS: { key: keyof VersionResponse; number: string; label: string }[] = [
  { key: "content",                 number: "1.0", label: "PURPOSE AND SCOPE" },
  { key: "definitions",             number: "2.0", label: "DEFINITIONS" },
  { key: "equipment_and_materials", number: "3.0", label: "EQUIPMENT & MATERIALS" },
  // 4.0 PROCEDURE rendered separately (procedures are separate records, not a VersionResponse field)
  { key: "references",              number: "5.0", label: "REFERENCES" },
  { key: "attachments_appendices",  number: "6.0", label: "ATTACHMENTS & APPENDICES" },
  { key: "safety",                  number: "7.0", label: "SAFETY" },
];

function renderProcedureNodes(nodes: ProcedureNode[], parentNum: string): React.ReactNode {
  return [...nodes]
    .sort((a, b) => a.sequence - b.sequence)
    .map((node, i) => {
      const num = `${parentNum}.${i + 1}`;
      return (
        <div key={node.id} style={{ marginLeft: `${node.depth * 20}px`, marginBottom: "10px" }}>
          {node.name && (
            <div style={{ fontWeight: 700, fontSize: "12px", marginBottom: "4px" }}>
              {num} {node.name}
            </div>
          )}
          {node.content && (
            <div
              className="sop-rich"
              dangerouslySetInnerHTML={{ __html: sanitizeRichText(node.content) }}
            />
          )}
          {node.children.length > 0 && renderProcedureNodes(node.children, num)}
        </div>
      );
    });
}

// MM/DD/YYYY, matching the legacy Odoo report's format ("MM/dd/y") exactly.
export function getSopPrintDates() {
  const formatMDY = (d: Date) =>
    `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}/${d.getFullYear()}`;
  const now = new Date();
  // Legacy rule (SOP_tracker/models/document_tracker.py print_document): a
  // printed copy is valid for a flat 2 days from the moment it was printed.
  const validUntil = new Date(now.getTime() + 2 * 24 * 60 * 60 * 1000);
  return { printDate: formatMDY(now), printValidUntil: formatMDY(validUntil) };
}

// Pagination CSS consumed by paged.js's `Previewer` (see lib/pagedjs-print.ts),
// passed in solely via printPagedDocument's `css` option — do NOT also embed
// this as a literal <style> tag anywhere inside SopPrintView's JSX. `source`
// gets cloned wholesale and handed to paged.js as pagination content, and a
// <style> tag activates its rules on the whole document regardless of where
// it sits in the tree — an embedded copy of this same @page rule double-runs
// the @bottom-left/@top-center margin boxes, printing "Date Printed: ..."
// twice in the real PDF (confirmed via Chromium's actual print pipeline; the
// on-screen paged.js preview looks fine either way, since print-media CSS
// only evaluates for real once actual printing/PDF generation happens).
//
// The header block below is a CSS "running element" (`.sop-running-header`)
// repeated into the `@top-center` page-margin box on every generated page —
// paged.js's own table-thead-repeat feature is unreliable across versions,
// so we don't rely on it. Native browser printing ignores margin-box content
// and counter(pages) entirely, which is why this must go through paged.js
// rather than a plain window.print().
export function buildSopPrintCss({
  printDate,
  printValidUntil,
}: {
  printDate: string;
  printValidUntil: string;
}) {
  // Top margin sized for the running header — measured rendered height,
  // worst case: a company logo (52px + 8px margin) plus a company name long
  // enough to wrap the header-company row onto 2 lines (e.g. "Kenya
  // Institute of Primate Research..."), which measures ~207px including the
  // 10mm padding-top, plus a buffer. A single-line, no-logo header only
  // needs ~132px, so this leaves comfortable slack for that common case —
  // it's the 2-line+logo case that has to fit without overflowing into the
  // body content below. Not a round guess: re-measure (see the paged.js
  // repro approach used when this was diagnosed) and adjust if the header's
  // font sizes, padding, or logo dimensions change — anything smaller lets
  // the header overflow its margin box and collide with the page body,
  // anything larger just wastes body content space on every page.
  return `
    @page {
      size: A4;
      margin: 58mm 15mm 18mm 15mm;
      @bottom-left {
        content: "Date Printed: ${printDate}, and this printed copy is valid until ${printValidUntil} only";
        font-family: Arial, sans-serif;
        font-size: 10pt;
        color: #444;
      }
      @top-center {
        content: element(sopRunningHeader);
        width: 100%;
        margin: 0;
        padding: 0;
      }
    }
    /* A margin box renders flush against the page's physical edge by
       default — top-align it there and the header would touch the paper
       edge with all the top-margin's slack ending up as invisible space
       below it instead. This padding pushes it down so the extra margin
       reads as actual breathing room above the header. */
    .sop-running-header { position: running(sopRunningHeader); padding-top: 10mm; }
    body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    /* Our print root only sets a white background over its own content
       height, not the full physical page — any page whose content is
       shorter than an A4 sheet (e.g. the first page here) leaves a blank
       tail below it. Without this, that tail shows the app's own ambient
       page background (globals.css --background) instead of white paper. */
    .pagedjs_page, .pagedjs_pagebox, .pagedjs_page_content { background: #fff !important; }
    .sop-keep-together { page-break-inside: avoid; break-inside: avoid; }
    .sop-header-table { width: 100%; border-collapse: collapse; margin-bottom: 24px; }
    .sop-header-table td { border: 1px solid #000; padding: 5px 8px; font-size: 13px; }
    .sop-header-company { font-weight: 700; font-size: 14px; text-align: center; }
    .sop-header-sub { font-size: 12px; }
    .sop-page-number { text-align: center; font-weight: 700; }
    .sop-section { margin-bottom: 20px; }
    .sop-section-heading { font-size: 16px; font-weight: 700; margin: 0 0 8px; text-transform: uppercase; }
    .sop-rich { font-size: 14px; line-height: 1.6; }
    .sop-rich table { border-collapse: collapse; width: 100%; margin: 8px 0; }
    .sop-rich td, .sop-rich th { border: 1px solid #999; padding: 5px 8px; font-size: 13px; vertical-align: top; }
    .sop-rich th { background: #f0f0f0; font-weight: 700; }
    .sop-rich p { margin: 0 0 6px; }
    .sop-rich ul { list-style: disc; padding-left: 20px; margin: 4px 0; }
    .sop-rich ol { list-style: decimal; padding-left: 20px; margin: 4px 0; }
    .sop-rich li { display: list-item; }
    .sop-rich h1, .sop-rich h2, .sop-rich h3 { font-size: 14px; font-weight: 700; margin: 8px 0 4px; }
    .history-table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 8px; }
    .history-table th { border: 1px solid #000; padding: 5px 8px; background: #e8e8e8; font-weight: 700; text-align: left; }
    .history-table td { border: 1px solid #000; padding: 5px 8px; vertical-align: top; }
    .sig-table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 8px; }
    .sig-table th { border: 1px solid #000; padding: 5px 8px; background: #e8e8e8; font-weight: 700; text-align: left; }
    .sig-table td { border: 1px solid #000; padding: 8px; vertical-align: middle; height: 56px; }
    .diff_next { display: none; }
    .diff_add { background: #d4edda; }
    .diff_sub { background: #f8d7da; }
    .diff_chg { background: #fff3cd; }
    .diff_header { color: #888; text-align: right; width: 32px; border-right: 1px solid #ddd; font-family: monospace; font-size: 11px; }
  `;
}

export const SopPrintView = React.forwardRef<
  HTMLDivElement,
  {
    doc: DocumentResponse;
    version: VersionResponse;
    allVersions: VersionListItem[];
    ownerNames: Record<string, string>;
    procedures: ProcedureNode[];
  }
>(function SopPrintView({ doc, version, allVersions, ownerNames, procedures }, ref) {
  const { companyName: brandCompanyName, logoUrl } = useBrand();
  // Prepared by: the document's owner as of this version, not the submitter.
  const owner = ownerNames[version.document_owner_id ?? version.owner_id] ?? "—";
  const approver = version.approver_id ? (ownerNames[version.approver_id] ?? "—") : "—";
  const effectiveDate = version.date_effective
    ? new Date(version.date_effective).toLocaleDateString("en-US", { day: "2-digit", month: "long", year: "numeric" }).toUpperCase()
    : "—";
  const sopCode = `${version.code}`;
  const companyName = brandCompanyName ?? "";

  const sortedVersions = [...allVersions].sort((a, b) => a.rev_number - b.rev_number);

  return (
    <div ref={ref} style={{ fontFamily: "Arial, sans-serif", fontSize: "14px", color: "#000", background: "#fff" }}>
      <div className="sop-running-header">
        {logoUrl && (
          <div style={{ marginBottom: "8px" }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={logoUrl}
              alt="Company logo"
              style={{ maxHeight: "52px", maxWidth: "160px", objectFit: "contain", display: "block" }}
            />
          </div>
        )}
        <table className="sop-header-table">
          <tbody>
            <tr>
              <td colSpan={3} className="sop-header-company">
                {companyName ? `${companyName.toUpperCase()} ` : ""}STANDARD OPERATING PROCEDURE (SOP)
              </td>
            </tr>
            <tr>
              <td className="sop-header-sub" colSpan={3}>
                <strong>TITLE:</strong> {doc.name.toUpperCase()}
              </td>
            </tr>
            <tr>
              {/* No standalone REV cell — the revision is already the last
                  segment of SOP NO. (e.g. KC:001:00). */}
              <td className="sop-header-sub" style={{ width: "33.33%" }}>
                <strong>SOP NO.</strong>{" "}
                <span style={{ color: "#c00", fontWeight: 700 }}>{sopCode}</span>
              </td>
              <td className="sop-header-sub" style={{ width: "33.33%" }}>
                <strong>EFFECTIVE DATE:</strong> {effectiveDate}
              </td>
              <td className="sop-header-sub sop-page-number" style={{ width: "33.34%" }}>
                PAGE <span className="sop-page-number-value">1</span> OF{" "}
                <span className="sop-page-total-value">1</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="sop-body">

        {PRINT_SECTIONS.slice(0, 3).map((s) => {
          const html = version[s.key] as string | null;
          return (
            <div key={s.key} className="sop-section">
              <div className="sop-section-heading">
                {s.number} {s.label}
              </div>
              {html ? (
                <div
                  className="sop-rich"
                  dangerouslySetInnerHTML={{ __html: sanitizeRichText(html) }}
                />
              ) : (
                <p style={{ color: "#555", fontSize: "11px" }}>N/A</p>
              )}
            </div>
          );
        })}

        {/* 4.0 PROCEDURE — sourced from separate procedures records */}
        <div className="sop-section">
          <div className="sop-section-heading">4.0 PROCEDURE</div>
          {procedures.length === 0 ? (
            <p style={{ color: "#555", fontSize: "11px" }}>N/A</p>
          ) : (
            <div>{renderProcedureNodes(procedures, "4")}</div>
          )}
        </div>

        {PRINT_SECTIONS.slice(3).map((s) => {
          const html = version[s.key] as string | null;
          return (
            <div key={s.key} className="sop-section">
              <div className="sop-section-heading">
                {s.number} {s.label}
              </div>
              {html ? (
                <div
                  className="sop-rich"
                  dangerouslySetInnerHTML={{ __html: sanitizeRichText(html) }}
                />
              ) : (
                <p style={{ color: "#555", fontSize: "11px" }}>N/A</p>
              )}
            </div>
          );
        })}

        <div className="sop-keep-together">
          <div className="sop-section-heading" style={{ marginTop: "24px" }}>HISTORY</div>
          <table className="history-table">
            <thead>
              <tr>
                <th style={{ width: "22%" }}>Date</th>
                <th style={{ width: "15%" }}>Revision</th>
                <th>Reason for Change</th>
              </tr>
            </thead>
            <tbody>
              {/* Up to the version on screen: an earlier revision's print
                  never lists the revisions approved after it (2026-11-11). */}
              {sortedVersions
                .filter((v) => v.state === "approved" && v.rev_number <= version.rev_number)
                .map((v) => (
                  <tr key={v.id}>
                    <td>{v.datetime_approved ? formatDate(v.datetime_approved) : "—"}</td>
                    <td>{v.rev_number === 0 ? "Original" : `Rev ${v.rev_number}`}</td>
                    <td>{richTextToPlain(v.reason_for_change) || "—"}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>

        <div className="sop-keep-together">
          <div className="sop-section-heading" style={{ marginTop: "24px" }}>SIGNATURES</div>
          <table className="sig-table">
            <thead>
              <tr>
                <th style={{ width: "18%" }}> </th>
                <th style={{ width: "22%" }}>Signer Name</th>
                <th style={{ width: "28%" }}>Signer Signature</th>
                <th>Signing Reason and Signature Date</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>Prepared by:</strong></td>
                <td>{owner}</td>
                <td style={{ textAlign: "center", padding: "4px" }}>
                  {version.submitter_signature_image ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={version.submitter_signature_image}
                      alt="Submitter signature"
                      style={{ maxWidth: "140px", maxHeight: "52px", objectFit: "contain", display: "block", margin: "0 auto" }}
                    />
                  ) : (
                    <span style={{ color: "#aaa", fontStyle: "italic", fontSize: "10px" }}>—</span>
                  )}
                </td>
                <td>
                  <div>Reason: I am the author of this document</div>
                  {version.submitter_signed_at && (
                    <div style={{ marginTop: "4px", color: "#555" }}>
                      Date Signed: {formatDate(version.submitter_signed_at)}
                    </div>
                  )}
                </td>
              </tr>
              <tr>
                <td><strong>Approved by:</strong></td>
                <td>{approver}</td>
                <td style={{ textAlign: "center", padding: "4px" }}>
                  {version.approver_signature_image ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={version.approver_signature_image}
                      alt="Approver signature"
                      style={{ maxWidth: "140px", maxHeight: "52px", objectFit: "contain", display: "block", margin: "0 auto" }}
                    />
                  ) : (
                    <span style={{ color: "#aaa", fontStyle: "italic", fontSize: "10px" }}>—</span>
                  )}
                </td>
                <td>
                  <div>Reason: I approve this document</div>
                  {version.approver_signed_at && (
                    <div style={{ marginTop: "4px", color: "#555" }}>
                      Date Signed: {formatDate(version.approver_signed_at)}
                    </div>
                  )}
                </td>
              </tr>
            </tbody>
          </table>
        </div>

      </div>
    </div>
  );
});

// Used as the browser's suggested filename when saving the print view as PDF.
// Strips characters that are invalid in filenames on Windows (":" in particular
// shows up constantly since SOP codes look like "KC:001:00").
export function sopPrintFilename(name: string, code: string): string {
  const safe = (s: string) => s.replace(/[\\/:*?"<>|]/g, "-").trim();
  return `${safe(name)} - ${safe(code)}`;
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}
