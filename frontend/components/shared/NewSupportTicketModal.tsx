"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import { createTicket } from "@/lib/support";
import { queryKeys } from "@/lib/query-keys";

import { ImageAttachButton } from "@/components/shared/ImageAttachButton";
import { Modal } from "@/components/shared/Modal";

/**
 * Quick "report an issue" form — used both from the Topbar's ReportIssueButton
 * and from the ticket list page's own "New Ticket" action. A modal (not the
 * usual full-page form) since it's a 2-field quick-entry meant to be reachable
 * from anywhere, mirroring the notification bell's own dropdown-panel UX.
 */
export function NewSupportTicketModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const qc = useQueryClient();

  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const {
    mutate: submit,
    isPending: saving,
    error: saveError,
  } = useMutation({
    mutationFn: () => createTicket({ subject: subject.trim(), body: body.trim() }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.support.tickets.all() });
      setSubject("");
      setBody("");
      onClose();
      router.push(`/support/tickets/${created.id}`);
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!subject.trim() || !body.trim()) {
      setFormError("Subject and description are required.");
      return;
    }
    setFormError(null);
    submit();
  }

  function handleClose() {
    setFormError(null);
    onClose();
  }

  return (
    <Modal open={open} onClose={handleClose} title="Report an issue">
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">
            Subject<span className="text-destructive ml-0.5">*</span>
          </label>
          <input
            type="text"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="Briefly describe the issue"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>

        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">
            Description<span className="text-destructive ml-0.5">*</span>
          </label>
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={4}
            placeholder="What happened? What did you expect instead?"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary resize-none"
          />
          <div className="flex justify-end">
            <ImageAttachButton
              disabled={saving}
              onInsert={(markdown) => setBody((b) => b + markdown)}
            />
          </div>
        </div>

        {(formError ?? saveError) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError ?? (saveError as Error)?.message}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={handleClose}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Submit
          </button>
        </div>
      </form>
    </Modal>
  );
}
