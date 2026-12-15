/**
 * Writes a form's messages to an .xlsx file in the browser. Every cell is
 * written as text, so an answer that starts with "=" stays an answer and is
 * never worked out as a formula.
 */

import * as XLSX from "xlsx";

import { exportFileName, type ExportSheet } from "./form-model";

export function downloadExport(formName: string, sheet: ExportSheet): void {
  const ws = XLSX.utils.aoa_to_sheet([sheet.header, ...sheet.rows]);
  ws["!cols"] = sheet.header.map((label, i) => ({ wch: i === 0 ? 20 : Math.min(Math.max(label.length + 2, 14), 50) }));
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Messages");
  XLSX.writeFile(wb, exportFileName(formName));
}
