/**
 * Opening and saving the files Exams produces: report card and broadsheet
 * PDFs open in a new tab, spreadsheets download.
 */

/** Hand a blob to the browser as a downloaded file. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/**
 * Open a PDF in a new tab. The tab is opened before the request so the
 * browser counts it as the click's own window rather than a popup; it is
 * closed again if the request fails, and the error is rethrown.
 */
export async function openPdf(fetchPdf: () => Promise<Blob>): Promise<void> {
  const win = window.open("", "_blank");
  try {
    const blob = await fetchPdf();
    const url = URL.createObjectURL(blob);
    if (win) win.location.href = url;
    else window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (err) {
    win?.close();
    throw err;
  }
}

/** "primary-3a-mathematics": a name safe for a file. */
export function fileSlug(...parts: string[]): string {
  return (
    parts
      .join(" ")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "export"
  );
}
