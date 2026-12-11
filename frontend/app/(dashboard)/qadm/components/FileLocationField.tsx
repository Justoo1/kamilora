"use client";

import { useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

import { ApiError } from "@/lib/api-client";
import { Modal } from "@/components/shared/Modal";
import { PRODUCT_NAME } from "@/lib/product";

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** Mirrors the legacy folder.browser.wizard's `_compute_final_folder_path`:
 * trim whitespace, then strip any wrapping quotes a "Copy as path" paste
 * tends to include. */
function cleanFilePath(raw: string): string {
  return raw.trim().replace(/^"+|"+$/g, "").replace(/^'+|'+$/g, "");
}

/**
 * "File Location" — a network-share path the user pastes in, not an
 * uploaded file. No browser ever exposes a picked/dropped file's real
 * folder (only its name), so there is no "browse and auto-fill" to build;
 * this instead reproduces the legacy folder.browser.wizard's own
 * copy-a-path instructional flow. Shared between Document Format and
 * Audit (both had this field in the legacy system).
 *
 * Kept alongside the Document Library's "Linked documents" (team decision
 * 2026-11-17): old records keep their path, and anyone who keeps a file on
 * the share themselves can still record where it is.
 */
export function FileLocationField({
  value,
  editable,
  onSave,
}: {
  value: string | null;
  editable: boolean;
  onSave: (value: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await onSave(cleanFilePath(draft));
      setOpen(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="text-xs text-muted-foreground">File Location</p>
      <div className="flex items-center gap-2">
        <p className="flex-1 font-mono text-foreground truncate">{value || "—"}</p>
        {editable && (
          <button
            type="button"
            onClick={() => {
              setDraft(value ?? "");
              setError(null);
              setOpen(true);
            }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors shrink-0"
          >
            Browse…
          </button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        A path on your network drive, not an uploaded file — every user&apos;s drives are mapped
        differently, so this is typed/pasted, not auto-detected. Or keep the file in {PRODUCT_NAME} itself:
        upload it under Linked documents above.
      </p>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Select File Location"
        maxWidth="max-w-xl"
      >
        <div className="flex flex-col gap-4">
          <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950/30 dark:text-blue-200">
            <h4 className="font-semibold mb-2">📄 Easy ways to get a file path</h4>

            <p className="font-medium mt-2">Method 1: Shift + Right-click (best for files)</p>
            <ol className="list-decimal list-inside mb-2 space-y-0.5">
              <li>Navigate to your file in File Explorer</li>
              <li>Hold Shift + right-click the file</li>
              <li>Select &quot;Copy as path&quot;</li>
              <li>Paste below (Ctrl+V)</li>
            </ol>

            <p className="font-medium mt-2">Method 2: From the address bar + filename</p>
            <ol className="list-decimal list-inside mb-2 space-y-0.5">
              <li>Open File Explorer and navigate to your file</li>
              <li>Click in the address bar — copy the folder path</li>
              <li>
                Add <code>\filename.ext</code> to the end
              </li>
              <li>Paste below</li>
            </ol>

            <p className="font-medium mt-2">Method 3: From Properties</p>
            <ol className="list-decimal list-inside space-y-0.5">
              <li>Right-click the file, select &quot;Properties&quot;</li>
              <li>
                Copy the &quot;Location:&quot; path and add <code>\filename.ext</code>
              </li>
              <li>Paste below</li>
            </ol>

            <hr className="my-3 border-blue-200 dark:border-blue-900" />
            <p className="text-xs italic">
              Examples: <code>C:\Users\Jay\Downloads\Report.pdf</code> or{" "}
              <code>\\server\share\document.docx</code>
            </p>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">File Path</label>
            <input
              type="text"
              autoFocus
              aria-label="File path"
              maxLength={1024}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={String.raw`Example: C:\Users\Jay\Downloads\QADM Overview Report (1).pdf`}
              className="rounded-lg border border-border bg-background px-3 py-2 font-mono text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>

          {cleanFilePath(draft) && (
            <>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  📍 Path to be saved
                </label>
                <p className="font-mono text-sm font-semibold text-primary break-all">
                  {cleanFilePath(draft)}
                </p>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300">
                ✅ Ready to save! Click &quot;Save&quot; to store this file path.
              </div>
            </>
          )}

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-3.5 shrink-0" />
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
