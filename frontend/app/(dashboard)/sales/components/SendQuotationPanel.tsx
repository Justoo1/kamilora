"use client";

import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { X, Loader2, Send } from "lucide-react";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { fetchSendQuotationPreview, fetchSaleOrderPdf, sendQuotation } from "@/lib/sales";
import { isRichTextEmpty } from "@/lib/rich-text";
import { fieldErrorsFrom, formErrorFrom, clearField, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { queryKeys } from "@/lib/query-keys";

/**
 * Send by Email, as a side panel rather than a one-click fire-and-forget: the
 * compose content (to / subject / message) is shown and editable, with the
 * exact PDF that will go out alongside it, before anything actually sends.
 */
export function SendQuotationPanel({
  orderId,
  orderName,
  open,
  onClose,
}: {
  orderId: string;
  orderName: string | null;
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);

  const { data: preview, isLoading: previewLoading } = useQuery({
    queryKey: queryKeys.sales.sendPreview(orderId),
    queryFn: () => fetchSendQuotationPreview(orderId),
    enabled: open,
  });

  // Fresh form state and errors every time the panel opens, seeded from the
  // server's defaults once they arrive.
  useEffect(() => {
    if (!open) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- resetting on open
    setFieldErrors({});
    setFormError(null);
  }, [open]);

  useEffect(() => {
    if (!open || !preview) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- seeding from the server's defaults
    setTo(preview.to ?? "");
    setSubject(preview.subject);
    setBody(preview.body);
  }, [open, preview]);

  // The attached PDF, loaded once per open and released on close.
  useEffect(() => {
    if (!open) return;
    let url: string | null = null;
    let cancelled = false;
    fetchSaleOrderPdf(orderId, true).then((blob) => {
      if (cancelled) return;
      url = URL.createObjectURL(blob);
      setPdfUrl(url);
    });
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
      setPdfUrl(null);
    };
  }, [open, orderId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !e.defaultPrevented && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const sendMutation = useMutation({
    mutationFn: () => sendQuotation(orderId, { to: to.trim(), subject: subject.trim(), body }),
    onSuccess: () => {
      toast(`${orderName ?? "Quotation"} sent`);
      qc.invalidateQueries({ queryKey: queryKeys.sales.order(orderId) });
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
      onClose();
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Could not send the email."));
    },
  });

  if (!open) return null;

  const missingTo = to.trim().length === 0;
  const missingSubject = subject.trim().length === 0;
  const canSend = !missingTo && !missingSubject && !isRichTextEmpty(body) && !sendMutation.isPending;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="relative flex h-full w-full max-w-5xl flex-col border-l border-border bg-card shadow-2xl">
        <div className="flex shrink-0 items-center justify-between border-b border-border px-5 py-4">
          <h2 className="truncate text-sm font-semibold text-foreground">
            Send {orderName ?? "Quotation"} by Email
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            title="Close"
            className="rounded-md p-1 text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          {/* Compose */}
          <div className="flex w-full flex-col gap-3 overflow-y-auto border-b border-border p-5 md:w-[26rem] md:shrink-0 md:border-b-0 md:border-r">
            {previewLoading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin" />
                Loading…
              </div>
            ) : (
              <>
                <div className="flex flex-col gap-1">
                  <label htmlFor="send-to" className="text-xs font-medium text-muted-foreground">
                    To <span className="text-destructive">*</span>
                  </label>
                  <input
                    id="send-to"
                    type="email"
                    value={to}
                    maxLength={255}
                    onChange={(e) => {
                      setTo(e.target.value);
                      setFieldErrors(clearField(fieldErrors, "to"));
                    }}
                    placeholder="customer@example.com"
                    className={`rounded-lg border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary ${
                      fieldErrors.to ? "border-destructive" : "border-border"
                    }`}
                  />
                  {fieldErrors.to && <p className="text-xs text-destructive">{fieldErrors.to}</p>}
                  {!fieldErrors.to && missingTo && (
                    <p className="text-xs text-muted-foreground">
                      This customer has no email on file — enter one to send.
                    </p>
                  )}
                </div>

                <div className="flex flex-col gap-1">
                  <label htmlFor="send-subject" className="text-xs font-medium text-muted-foreground">
                    Subject <span className="text-destructive">*</span>
                  </label>
                  <input
                    id="send-subject"
                    value={subject}
                    maxLength={255}
                    onChange={(e) => {
                      setSubject(e.target.value);
                      setFieldErrors(clearField(fieldErrors, "subject"));
                    }}
                    className={`rounded-lg border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary ${
                      fieldErrors.subject ? "border-destructive" : "border-border"
                    }`}
                  />
                  {fieldErrors.subject && <p className="text-xs text-destructive">{fieldErrors.subject}</p>}
                </div>

                <div className="flex min-h-0 flex-1 flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">Message</label>
                  <RichTextEditor
                    value={body}
                    onChange={(html) => {
                      setBody(html);
                      setFieldErrors(clearField(fieldErrors, "body"));
                    }}
                    minHeightClass="min-h-[14rem]"
                    maxHeightClass="max-h-[28rem]"
                  />
                  {fieldErrors.body && <p className="text-xs text-destructive">{fieldErrors.body}</p>}
                </div>
              </>
            )}
          </div>

          {/* The PDF going out with it */}
          <div className="flex-1 bg-muted/20 p-4">
            {pdfUrl ? (
              <iframe src={pdfUrl} title="Quotation PDF preview" className="h-full w-full rounded border border-border bg-white" />
            ) : (
              <div className="flex h-full items-center justify-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin" />
                Preparing PDF…
              </div>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-border px-5 py-3">
          {formError && <p className="mr-auto text-xs text-destructive">{formError}</p>}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => sendMutation.mutate()}
            disabled={!canSend}
            title={
              missingTo
                ? "An email address is required."
                : missingSubject
                  ? "A subject is required."
                  : isRichTextEmpty(body)
                    ? "A message is required."
                    : undefined
            }
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {sendMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}
            {sendMutation.isPending ? "Sending…" : "Send"}
          </button>
        </div>
      </div>
    </div>
  );
}
