"use client";

/**
 * An application's documents: what each one is, download, remove, add.
 *
 * Every change answers with the whole application, which the page puts in the
 * cache (`onChanged`). Adding and removing stop once the application is
 * enrolled: the files have moved to the student by then.
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { ErpInput, ErpSelect, Field, GhostButton, ListTable, Td, Th, Tr } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  ADM_LIMITS,
  DOCUMENT_ACCEPT,
  deleteDocument,
  documentProblem,
  downloadDocument,
  fetchSettings,
  fileSize,
  uploadDocument,
  type Application,
  type ApplicationDocument,
} from "@/lib/admissions";

/** The choice in "What is it?" for a document the form does not ask for. */
const OTHER = "__other__";

/** Hand a blob to the browser as a downloaded file. */
function saveFile(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function DocumentsPanel({
  application,
  canChange,
  onChanged,
}: {
  application: Application;
  /** The person may add and remove (the `update` verb, application not enrolled). */
  canChange: boolean;
  onChanged: (application: Application) => void;
}) {
  const { formatDate } = useSettings();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<ApplicationDocument | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const documents = application.documents;
  const atLimit = documents.length >= ADM_LIMITS.documentsPerApplication;

  const remove = useMutation({
    mutationFn: (documentId: string) => deleteDocument(application.id, documentId),
    onSuccess: (next) => {
      setRemoving(null);
      toast("Document removed");
      onChanged(next);
    },
  });

  const download = async (doc: ApplicationDocument) => {
    setPanelError(null);
    setDownloading(doc.id);
    try {
      saveFile(await downloadDocument(application.id, doc.id), doc.file_name);
    } catch (err) {
      setPanelError(formErrorFrom(err, `${doc.file_name} couldn't be downloaded. Please try again.`));
    } finally {
      setDownloading(null);
    }
  };

  return (
    <section aria-labelledby="application-documents" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="application-documents" className="text-sm font-semibold text-foreground">
          Documents ({documents.length})
        </h2>
        {canChange && (
          <GhostButton
            onClick={() => setAdding(true)}
            disabled={atLimit}
            title={
              atLimit
                ? `An application can hold up to ${ADM_LIMITS.documentsPerApplication} documents. Remove one first.`
                : undefined
            }
          >
            Add a document
          </GhostButton>
        )}
      </div>

      {panelError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive"
        >
          <span>{panelError}</span>
          <button
            type="button"
            onClick={() => setPanelError(null)}
            className="shrink-0 text-xs underline-offset-2 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {documents.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
          No documents yet.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border">
          <ListTable
            head={
              <>
                <Th>What it is</Th>
                <Th>File</Th>
                <Th align="right">Size</Th>
                <Th>Added</Th>
                <Th align="right">{""}</Th>
              </>
            }
          >
            {documents.map((doc) => (
              <Tr key={doc.id}>
                <Td className="max-w-[14rem]">
                  <span className="block truncate font-medium text-foreground" title={doc.label}>
                    {doc.label}
                  </span>
                </Td>
                <Td className="max-w-[16rem]">
                  <span className="block truncate" title={doc.file_name}>
                    {doc.file_name}
                  </span>
                </Td>
                <Td align="right" className="whitespace-nowrap">
                  {fileSize(doc.size_bytes)}
                </Td>
                <Td className="whitespace-nowrap">{formatDate(doc.created_at)}</Td>
                <Td align="right" className="whitespace-nowrap">
                  <button
                    type="button"
                    disabled={downloading === doc.id}
                    onClick={() => download(doc)}
                    aria-label={`Download ${doc.file_name}`}
                    className="text-xs text-primary underline-offset-2 hover:underline disabled:opacity-50"
                  >
                    {downloading === doc.id ? "Downloading…" : "Download"}
                  </button>
                  {canChange && (
                    <button
                      type="button"
                      onClick={() => {
                        remove.reset();
                        setRemoving(doc);
                      }}
                      aria-label={`Remove ${doc.file_name}`}
                      className="ml-4 text-xs text-destructive underline-offset-2 hover:underline"
                    >
                      Remove
                    </button>
                  )}
                </Td>
              </Tr>
            ))}
          </ListTable>
        </div>
      )}

      {adding && (
        <AddDocumentDialog
          application={application}
          onClose={() => setAdding(false)}
          onAdded={(next) => {
            setAdding(false);
            toast("Document added");
            onChanged(next);
          }}
        />
      )}

      <ConfirmDialog
        open={removing !== null}
        title="Remove document"
        message={
          removing ? (
            <>
              Remove <strong>{removing.label}</strong> ({removing.file_name}) from this application? The file is
              deleted for good.
            </>
          ) : (
            ""
          )
        }
        confirmLabel="Remove"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onCancel={() => setRemoving(null)}
      />
    </section>
  );
}

function FieldError({ message }: { message?: string }) {
  return message ? (
    <p role="alert" className="text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

function AddDocumentDialog({
  application,
  onAdded,
  onClose,
}: {
  application: Application;
  onAdded: (application: Application) => void;
  onClose: () => void;
}) {
  const [chosenKind, setChosenKind] = useState("");
  const [label, setLabel] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const settingsQuery = useQuery({ queryKey: queryKeys.admissions.settings(), queryFn: fetchSettings });
  const kinds = settingsQuery.data?.documents ?? [];
  const waiting = settingsQuery.isLoading;
  // With nothing to choose from, "Something else" is the only answer.
  const kind = !waiting && kinds.length === 0 ? OTHER : chosenKind;

  const mutation = useMutation({
    mutationFn: (chosen: File) =>
      uploadDocument(application.id, chosen, kind === OTHER ? { label: label.trim() } : { docKey: kind }),
    onSuccess: onAdded,
    onError: (err) => {
      const fromServer = fieldErrorsFrom(err);
      const next: FieldErrors = {};
      const stray: string[] = [];
      for (const [key, message] of Object.entries(fromServer)) {
        if (key === "file") next.file = message;
        else if (key === "label" && kind === OTHER) next.label = message;
        else if (key === "doc_key" || key === "label") next.kind = message;
        else stray.push(message);
      }
      setErrors(next);
      setFormError(stray.join(" ") || formErrorFrom(err, "The document couldn't be added. Please try again."));
    },
  });

  const submit = () => {
    if (mutation.isPending) return;
    const next: FieldErrors = {};
    if (!kind) next.kind = "Choose what this document is.";
    if (kind === OTHER && !label.trim()) next.label = "Say what this document is.";
    if (!file) next.file = "Choose a file.";
    else {
      const problem = documentProblem(file);
      if (problem) next.file = problem;
    }
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length > 0 || !file) return;
    mutation.mutate(file);
  };

  const close = () => {
    if (!mutation.isPending) onClose();
  };

  return (
    <Modal open onClose={close} title="Add a document" maxWidth="max-w-lg">
      <form
        noValidate
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Field label="Document" required>
          <ErpSelect
            value={kind}
            disabled={waiting}
            aria-invalid={errors.kind ? true : undefined}
            onChange={(e) => {
              setChosenKind(e.target.value);
              setErrors((prev) => clearField(clearField(prev, "kind"), "label"));
            }}
          >
            <option value="">{waiting ? "Loading…" : "Choose…"}</option>
            {kinds.map((k) => (
              <option key={k.key} value={k.key}>
                {k.label}
              </option>
            ))}
            <option value={OTHER}>Something else</option>
          </ErpSelect>
          <FieldError message={errors.kind} />
        </Field>

        {kind === OTHER && (
          <Field label="What is it?" required>
            <ErpInput
              value={label}
              maxLength={ADM_LIMITS.docLabel}
              aria-invalid={errors.label ? true : undefined}
              onChange={(e) => {
                setLabel(e.target.value);
                setErrors((prev) => clearField(prev, "label"));
              }}
            />
            <FieldError message={errors.label} />
          </Field>
        )}

        <Field label="File" required help="A JPEG or PNG picture, or a PDF, up to 5 MB.">
          <ErpInput
            type="file"
            accept={DOCUMENT_ACCEPT}
            className="h-auto py-1.5"
            aria-invalid={errors.file ? true : undefined}
            onChange={(e) => {
              const chosen = e.target.files?.[0] ?? null;
              setFile(chosen);
              const problem = chosen ? documentProblem(chosen) : null;
              setErrors((prev) => (problem ? { ...prev, file: problem } : clearField(prev, "file")));
            }}
          />
          <FieldError message={errors.file} />
        </Field>

        {formError && (
          <div
            role="alert"
            className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive"
          >
            {formError}
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={close} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Adding…" : "Add document"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
