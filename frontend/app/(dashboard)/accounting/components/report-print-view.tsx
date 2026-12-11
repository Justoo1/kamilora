"use client";

import { useBrand } from "@/context/brand-context";

interface ReportPrintWrapperProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}

const cell: React.CSSProperties = {
  padding: "5px 8px",
  borderBottom: "1px solid #e5e7eb",
  fontSize: 10,
  textAlign: "left",
};

const cellRight: React.CSSProperties = { ...cell, textAlign: "right" };

const headerCell: React.CSSProperties = {
  ...cell,
  backgroundColor: "#f3f4f6",
  fontWeight: 700,
  fontSize: 10,
};

const headerCellRight: React.CSSProperties = { ...headerCell, textAlign: "right" };

const sectionRow: React.CSSProperties = {
  padding: "6px 8px",
  backgroundColor: "#f9fafb",
  fontWeight: 700,
  fontSize: 10,
  borderBottom: "1px solid #e5e7eb",
};

const subtotalRow: React.CSSProperties = {
  padding: "5px 8px",
  backgroundColor: "#f3f4f6",
  fontWeight: 700,
  fontSize: 10,
  borderBottom: "1px solid #d1d5db",
};

const subtotalCellRight: React.CSSProperties = {
  ...subtotalRow,
  textAlign: "right",
};

export { cell, cellRight, headerCell, headerCellRight, sectionRow, subtotalRow, subtotalCellRight };

const fmt = (n: number) =>
  n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function fmtAmt(n: number) {
  return fmt(Math.abs(n));
}

export function PrintMoney({ value }: { value: number }) {
  return <span>{value < 0 ? `(${fmt(Math.abs(value))})` : fmt(value)}</span>;
}

export function ReportPrintWrapper({ title, subtitle, children }: ReportPrintWrapperProps) {
  const { colors, logoUrl, companyName } = useBrand();
  const primaryColor = colors?.primary ?? "#374151";

  return (
    <div
      style={{
        fontFamily: "Arial, sans-serif",
        color: "#111827",
        backgroundColor: "#ffffff",
        padding: "10mm 12mm 15mm 12mm",
        boxSizing: "border-box",
        width: "100%",
      }}
    >
      {/* Color bar */}
      <div style={{ height: 5, backgroundColor: primaryColor, marginBottom: 14 }} />

      {/* Company header */}
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
        {logoUrl && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={logoUrl}
            alt=""
            style={{ height: 36, objectFit: "contain" }}
          />
        )}
        {companyName && (
          <span
            style={{
              fontSize: 13,
              fontWeight: 700,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              color: "#374151",
            }}
          >
            {companyName}
          </span>
        )}
      </div>

      {/* Report title */}
      <h1 style={{ fontSize: 18, fontWeight: 700, color: "#111827", margin: "0 0 3px" }}>{title}</h1>
      <p style={{ fontSize: 11, color: "#6b7280", margin: "0 0 10px" }}>{subtitle}</p>

      {/* Divider */}
      <div style={{ height: 1, backgroundColor: "#d1d5db", marginBottom: 14 }} />

      {/* Content */}
      {children}

      {/* Footer */}
      <div
        style={{
          marginTop: 16,
          borderTop: "1px solid #e5e7eb",
          paddingTop: 6,
          display: "flex",
          justifyContent: "space-between",
        }}
      >
        <span style={{ fontSize: 9, color: "#9ca3af" }}>{companyName ?? ""}</span>
        <span style={{ fontSize: 9, color: "#9ca3af" }}>Confidential</span>
      </div>
    </div>
  );
}
