"use client";

/**
 * Invite the guardians of the whole school, some grade levels or some
 * classes at once. The first press only counts (a dry run on the server);
 * nobody is emailed until the count has been seen and confirmed.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { CheckField } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { bulkInvite, type BulkInviteResult } from "@/lib/portal";
import { toast } from "@/lib/toast";

import { AudiencePicker, audiencePayload, audienceProblems, plural, type AudienceValue } from "./shared";

const START: AudienceValue = { audience: "school", grade_level_ids: [], class_ids: [] };

export function BulkInviteDialog({ onDone, onClose }: { onDone: () => void; onClose: () => void }) {
  const [audience, setAudience] = useState<AudienceValue>(START);
  const [primaryOnly, setPrimaryOnly] = useState(true);
  const [errors, setErrors] = useState<{ grade_level_ids?: string; class_ids?: string }>({});
  const [preview, setPreview] = useState<BulkInviteResult | null>(null);
  const [sent, setSent] = useState<BulkInviteResult | null>(null);

  const body = (dryRun: boolean) => ({ ...audiencePayload(audience), primary_only: primaryOnly, dry_run: dryRun });

  const count = useMutation({
    mutationFn: () => bulkInvite(body(true)),
    onSuccess: (result) => setPreview(result),
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const send = useMutation({
    mutationFn: () => bulkInvite(body(false)),
    onSuccess: (result) => {
      setSent(result);
      if (result.invited > 0) toast(`${plural(result.invited, "invitation")} sent`);
      onDone();
    },
  });

  /** Any change to who is chosen makes the count stale. */
  const change = (next: AudienceValue) => {
    setAudience(next);
    setErrors({});
    setPreview(null);
    count.reset();
    send.reset();
  };

  const check = () => {
    const problems = audienceProblems(audience);
    setErrors(problems);
    if (Object.keys(problems).length === 0) count.mutate();
  };

  if (sent) {
    return (
      <Modal open onClose={onClose} title="Invitations sent" maxWidth="max-w-lg">
        <div className="space-y-4 text-sm">
          <Summary result={sent} done />
          <div className="flex justify-end">
            <Button type="button" onClick={onClose}>
              Done
            </Button>
          </div>
        </div>
      </Modal>
    );
  }

  const busy = count.isPending || send.isPending;
  const error = count.error ?? send.error;
  const formError =
    error && Object.keys(fieldErrorsFrom(error)).length === 0
      ? formErrorFrom(error, "That didn't work. Please try again.")
      : null;

  return (
    <Modal open onClose={busy ? () => {} : onClose} title="Invite guardians" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Each guardian with an email address and no account yet gets an email with a link to choose a password. The
          link works for 7 days.
        </p>
        <AudiencePicker value={audience} onChange={change} disabled={busy} errors={errors} />
        <CheckField
          label="Primary guardians only"
          help="Untick to invite every guardian linked to the students. Only the primary guardian sees fees."
          checked={primaryOnly}
          disabled={busy}
          onChange={(v) => {
            setPrimaryOnly(v);
            setPreview(null);
          }}
        />

        {preview && <Summary result={preview} />}

        {formError && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {formError}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          {preview ? (
            <Button
              type="button"
              onClick={() => send.mutate()}
              disabled={busy || preview.invited === 0}
              title={preview.invited === 0 ? "Nobody here can be invited" : undefined}
            >
              {send.isPending ? "Sending…" : `Send ${plural(preview.invited, "invitation")}`}
            </Button>
          ) : (
            <Button type="button" onClick={check} disabled={busy}>
              {count.isPending ? "Counting…" : "Count guardians"}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}

function Summary({ result, done = false }: { result: BulkInviteResult; done?: boolean }) {
  return (
    <div role="status" className="space-y-2 rounded-md border border-border bg-muted/30 p-3 text-[13px]">
      <p className="font-medium text-foreground">
        {done
          ? `${plural(result.invited, "guardian")} invited.`
          : result.invited === 0
            ? "Nobody to invite."
            : `${plural(result.invited, "guardian")} will be invited.`}
      </p>
      <ul className="space-y-0.5 text-muted-foreground">
        {result.already > 0 && (
          <li>
            {plural(result.already, "guardian")} already {result.already === 1 ? "has" : "have"} an account or{" "}
            {result.already === 1 ? "signs" : "sign"} in as staff.
          </li>
        )}
        {result.no_email > 0 && (
          <li>
            {plural(result.no_email, "guardian")} {result.no_email === 1 ? "has" : "have"} no email address on their
            contact.
          </li>
        )}
      </ul>
      {result.problems.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4 text-amber-700 dark:text-amber-400">
          {result.problems.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
