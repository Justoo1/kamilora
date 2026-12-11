"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Download, FileUp, Loader2 } from "lucide-react";

import {
  DESIGN_FILE_ACCEPT,
  DIFFERENCE_KIND_LABELS,
  PROTOCOL_KIND_LABELS,
  PROTOCOL_MAX_BYTES,
  PROTOCOL_STATUS_LABELS,
  applyProtocol,
  downloadProtocol,
  listProtocols,
  uploadProtocol,
  type ProtocolChoice,
  type ProtocolKind,
  type StudyPlan,
  type StudyProtocol,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ErpSelect } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { BUTTON_PRIMARY, BUTTON_SMALL, Card, Pill, SectionHeader, FileChooser } from "./parts";

// Protocols and amendments (phase 5, from Alf Botchway's Study Scheduler): the
// protocol is read with the same engine as the design and compared with the
// study model; for each difference the reviewer takes the protocol's version
// or keeps the design's. Taking changes saves a new model version, which then
// needs approving and applying again.

export function ProtocolPanel({ plan }: { plan: StudyPlan }) {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plan.protocols(plan.reservation_id),
    queryFn: () => listProtocols(plan.reservation_id),
  });
  return (
    <div className="flex flex-col gap-5">
      {error ? <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the protocols.")}</p> : null}
      <UploadCard
        plan={plan}
        onUploaded={(list) => qc.setQueryData(queryKeys.facility.plan.protocols(plan.reservation_id), list)}
      />
      {isLoading ? <div className="h-24 animate-pulse rounded-xl border border-border bg-card" /> : null}
      {data?.latest ? <ReviewCard key={`${data.latest.id}-${data.latest.model_version}`} plan={plan} protocol={data.latest} /> : null}
      {data && data.history.length > 1 ? <HistoryCard history={data.history} /> : null}
    </div>
  );
}

function UploadCard({ plan, onUploaded }: { plan: StudyPlan; onUploaded: (list: Awaited<ReturnType<typeof listProtocols>>) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<ProtocolKind>("protocol");
  const [fileError, setFileError] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const upload = useMutation({
    mutationFn: () => uploadProtocol(plan.reservation_id, file!, kind),
    onSuccess: (list) => {
      onUploaded(list);
      setFile(null);
      setInputKey((k) => k + 1);
      setFileError(null);
      toast(`${PROTOCOL_KIND_LABELS[kind]} read and compared.`);
    },
    onError: (e) => setFileError(fieldErrorsFrom(e).file ?? fieldErrorsFrom(e).kind ?? formErrorFrom(e, "Couldn't read the file.")),
  });
  function pick(f: File | null) {
    setFile(f);
    if (!f) return setFileError(null);
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!DESIGN_FILE_ACCEPT.split(",").includes(ext)) setFileError("Upload a Word (.docx), PDF, HTML or text file.");
    else if (f.size > PROTOCOL_MAX_BYTES) setFileError(`This file is larger than ${PROTOCOL_MAX_BYTES / (1024 * 1024)} MB.`);
    else if (f.size === 0) setFileError("This file is empty.");
    else setFileError(null);
  }
  const why = !plan.editable ? "The reservation is done or cancelled." : !file ? "Choose a file first." : fileError ?? undefined;
  return (
    <Card className="flex flex-col gap-3 p-4">
      <SectionHeader
        title="Upload a protocol or amendment"
        hint="It is read like the design and compared with the study model. An amendment only lists what it changes."
      />
      <PermissionGate appId="facility" action="plan" fallback={<p className="text-xs text-muted-foreground">A facility coordinator uploads protocols.</p>}>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Kind
            <ErpSelect aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as ProtocolKind)}>
              {(Object.keys(PROTOCOL_KIND_LABELS) as ProtocolKind[]).map((k) => (
                <option key={k} value={k}>
                  {PROTOCOL_KIND_LABELS[k]}
                </option>
              ))}
            </ErpSelect>
          </label>
          <FileChooser inputKey={inputKey} accept={DESIGN_FILE_ACCEPT} label="Protocol file" file={file} onPick={pick} disabled={!plan.editable} />
          <button type="button" className={BUTTON_PRIMARY} disabled={!!why || upload.isPending} title={why} onClick={() => upload.mutate()}>
            {upload.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <FileUp className="size-3.5" />}
            {upload.isPending ? "Reading…" : "Upload and compare"}
          </button>
        </div>
        {fileError ? <p className="text-xs text-destructive">{fileError}</p> : null}
        {why && !fileError ? <p className="text-xs text-muted-foreground">{why}</p> : null}
      </PermissionGate>
    </Card>
  );
}

function ReviewCard({ plan, protocol }: { plan: StudyPlan; protocol: StudyProtocol }) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const diffs = (protocol.differences ?? []).filter((d) => d.kind !== "info");
  const infos = (protocol.differences ?? []).filter((d) => d.kind === "info");
  const [choices, setChoices] = useState<Record<string, ProtocolChoice>>(() =>
    Object.fromEntries(diffs.map((d) => [d.id, d.choice ?? d.default ?? "protocol"])),
  );
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const take = Object.values(choices).filter((c) => c === "protocol").length;
  const save = useMutation({
    mutationFn: () => applyProtocol(plan.reservation_id, protocol.id, { choices, version: protocol.model_version }),
    onSuccess: (r) => {
      setConfirm(false);
      qc.setQueryData(queryKeys.facility.plan.protocols(plan.reservation_id), r.protocols);
      qc.setQueryData(queryKeys.facility.plan.detail(plan.reservation_id), r.plan);
      void qc.invalidateQueries({ queryKey: queryKeys.facility.plan.history(plan.reservation_id) });
      toast(take ? `Took ${take} change(s): study model version ${r.plan.analysis?.version}.` : "Saved");
    },
    onError: (e) => {
      setConfirm(false);
      setErr(formErrorFrom(e, "Couldn't save the choices."));
    },
  });
  async function download() {
    try {
      const blob = await downloadProtocol(plan.reservation_id, protocol.id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = protocol.filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setErr(formErrorFrom(e, "Couldn't download the file."));
    }
  }
  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <h3 className="text-sm font-semibold">
          {protocol.kind_label} {protocol.number}
        </h3>
        <Pill tone={protocol.status === "compared" ? "amber" : "emerald"}>{PROTOCOL_STATUS_LABELS[protocol.status] ?? protocol.status}</Pill>
        <span className="truncate text-xs text-muted-foreground max-w-[260px]" title={protocol.filename}>
          {protocol.filename}
        </span>
        <span className="text-xs text-muted-foreground">
          {protocol.uploaded_by}, {formatDateTime(protocol.uploaded_at)}
        </span>
        <button type="button" className={BUTTON_SMALL} onClick={download} aria-label="Download the protocol file" title="Download the protocol file">
          <Download className="inline size-3.5" />
        </button>
      </div>
      {diffs.length === 0 ? (
        <p className="text-sm text-emerald-700 dark:text-emerald-400">No difference from the study model.</p>
      ) : (
        <div className="rounded-xl border border-border overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {["Difference", "Design says", "Protocol says", "Use"].map((h) => (
                    <th key={h} className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {diffs.map((d) => (
                  <tr key={d.id} className="border-b border-border last:border-0 align-top">
                    <td className="px-3 py-2">
                      <div className="font-medium">{d.title}</div>
                      <div className="text-xs text-muted-foreground">{DIFFERENCE_KIND_LABELS[d.kind] ?? d.kind}</div>
                    </td>
                    <td className="px-3 py-2 text-xs break-words max-w-[240px]">{d.design || "Not stated"}</td>
                    <td className="px-3 py-2 text-xs break-words max-w-[240px]">{d.protocol || "Not stated"}</td>
                    <td className="px-3 py-2">
                      <div className="flex flex-col gap-1 text-xs" role="radiogroup" aria-label={`Which version of ${d.title}`}>
                        {(["protocol", "design"] as ProtocolChoice[]).map((c) => (
                          <label key={c} className="inline-flex items-center gap-1">
                            <input
                              type="radio"
                              name={`choice-${d.id}`}
                              checked={choices[d.id] === c}
                              disabled={!plan.editable}
                              onChange={() => setChoices({ ...choices, [d.id]: c })}
                            />
                            {c === "protocol" ? "Use protocol" : "Keep design"}
                          </label>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {infos.length || protocol.notes.length ? (
        <details className="text-sm">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground">For information ({infos.length + protocol.notes.length})</summary>
          <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
            {infos.map((d) => (
              <li key={d.id}>
                {d.title}: {d.protocol}
              </li>
            ))}
            {protocol.notes.map((n, i) => (
              <li key={`note-${i}`}>{n}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {err ? (
        <p className="flex items-center gap-2 text-sm text-destructive">
          <AlertCircle className="size-4" /> {err}
        </p>
      ) : null}
      {diffs.length ? (
        <PermissionGate appId="facility" action="plan">
          <div>
            <button
              type="button"
              className={BUTTON_PRIMARY}
              disabled={!plan.editable || save.isPending}
              title={!plan.editable ? "The reservation is done or cancelled." : undefined}
              onClick={() => (take ? setConfirm(true) : save.mutate())}
            >
              {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
              {take ? `Take ${take} change${take === 1 ? "" : "s"} into the study model` : "Keep the design (record the review)"}
            </button>
          </div>
        </PermissionGate>
      ) : null}
      <ConfirmDialog
        open={confirm}
        title="Take the protocol's changes?"
        message={`${take} change${take === 1 ? "" : "s"} go into a new version of the study model. It goes back to review: it needs approving again, and the plan applying again, before the schedule follows it.`}
        confirmLabel="Take the changes"
        pending={save.isPending}
        error={save.error}
        onConfirm={() => save.mutate()}
        onCancel={() => {
          setConfirm(false);
          save.reset();
        }}
      />
    </Card>
  );
}

function HistoryCard({ history }: { history: StudyProtocol[] }) {
  const { formatDateTime } = useSettings();
  return (
    <Card className="p-4">
      <SectionHeader title="Earlier uploads" />
      <ul className="mt-2 flex flex-col gap-1 text-sm">
        {history.slice(1).map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2">
            <span className="font-medium">
              {p.kind_label} {p.number}
            </span>
            <span className="truncate max-w-[240px] text-xs text-muted-foreground" title={p.filename}>
              {p.filename}
            </span>
            <Pill tone="slate">{PROTOCOL_STATUS_LABELS[p.status] ?? p.status}</Pill>
            <span className="text-xs text-muted-foreground">{formatDateTime(p.uploaded_at)}</span>
            {p.applied_version ? <span className="text-xs text-muted-foreground">took changes into version {p.applied_version}</span> : null}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted-foreground">Only the latest upload is compared with the study model.</p>
    </Card>
  );
}
