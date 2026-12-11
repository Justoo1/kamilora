"use client";

/**
 * One template — Odoo's "Upload Word Template" form.
 *
 * The fields and their order are Odoo's: Name, Select a Model, Document
 * (with "Upload your file"), Is Deviation Report, Change Order Template,
 * Pharmacy Template, and Deviation Report Type once Is Deviation Report is
 * ticked. Change Order and Pharmacy grey each other out, as in Odoo.
 *
 * Flush left, like Odoo's. Things Odoo's form did not do: the ticks must
 * describe one document (Odoo accepted any combination and failed at
 * export), and the file's tags are read as soon as it is chosen, in a line
 * under Document. Odoo's Study Type field is left out: no export read it.
 *
 * Record and Variables (Nii, 2026-10-16): after the model, a Record field
 * picks an actual study or deviation; the template is then that record's own,
 * and without one it is the document's default for every other record
 * (2026-10-17). When the file's variables do not all
 * match the document's fields, the page splits and the Variables panel lists
 * every variable beside the field it prints, with the record's values; each
 * one that does not match is mapped there, and Save waits until all are.
 * Picking a deviation first fills in its report type.
 *
 * Save closes the form and goes back to the list (Nii, 2026-10-11).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Loader2, Trash2, Upload } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  checkTemplate,
  createTemplate,
  deleteTemplate,
  DEVIATION_REPORT_TYPES,
  EMPTY_TEMPLATE_FIELDS,
  fetchContract,
  fetchSampleValues,
  fetchTemplate,
  fetchTemplateFile,
  fieldsFromKind,
  kindFromFields,
  lookupDeviations,
  lookupStudies,
  MODEL_LABELS,
  openTags,
  saveBlob,
  updateTemplate,
  type TagCheck,
  type TemplateEntity,
  type TemplateFormFields,
} from "@/lib/document-management";
import { LookupPicker, type LookupOption } from "./LookupPicker";
import { VariablesPanel } from "./VariablesPanel";

const CRUMBS = [
  { label: "Documents", href: "/documents/templates" },
  { label: "Templates", href: "/documents/templates" },
];

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** The file's tags against the chosen document, under Document. */
function TagLine({
  total,
  open,
  unmapped,
  panelOpen,
  onShow,
}: {
  total: number;
  open: number;
  unmapped: number;
  panelOpen: boolean;
  onShow: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 text-[13px]" aria-live="polite">
      {open === 0 ? (
        <p className="text-muted-foreground">{`${total} variable${total === 1 ? "" : "s"}, all matched.`}</p>
      ) : (
        <p className={unmapped > 0 ? "text-amber-700" : "text-muted-foreground"}>
          {`${total} variable${total === 1 ? "" : "s"}, ${unmapped > 0 ? `${unmapped} to resolve.` : "all resolved."}`}
        </p>
      )}
      {!panelOpen && total > 0 && (
        <button type="button" onClick={onShow} className="text-primary hover:underline">
          Show variables
        </button>
      )}
    </div>
  );
}

interface Mapping {
  /** tag → field key, or "" for Print blank. */
  map: Record<string, string>;
  /** Tags whose answer is still the preselected suggestion. */
  suggested: Set<string>;
}

export function TemplateFormContent({ templateId }: { templateId?: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("document_management");
  const canConfigure = perms.has("configure");
  const editing = Boolean(templateId);
  const readOnly = !canConfigure;
  const canDelete = perms.has("delete");

  const existing = useQuery({
    queryKey: ["document_management", "template", templateId],
    queryFn: () => fetchTemplate(templateId!),
    enabled: editing,
  });
  const contract = useQuery({
    queryKey: queryKeys.documentManagement.contract(),
    queryFn: fetchContract,
  });

  const [name, setName] = useState("");
  const [fields, setFields] = useState<TemplateFormFields>(EMPTY_TEMPLATE_FIELDS);
  const [record, setRecord] = useState<LookupOption | null>(null);
  const [preview, setPreview] = useState<LookupOption | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [check, setCheck] = useState<TagCheck | null>(null);
  const [mapping, setMapping] = useState<Mapping>({ map: {}, suggested: new Set() });
  const [panelOpen, setPanelOpen] = useState(false);
  const [triedSave, setTriedSave] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  // A picked deviation's report kind, so a change of report type can drop a
  // record that no longer fits and a pick can fill the type in.
  const recordKinds = useRef(new Map<string, string | null>());

  // Fill the form once the record arrives.
  const loaded = existing.data;
  useEffect(() => {
    if (!loaded) return;
    setName(loaded.name);
    setFields(fieldsFromKind(loaded.entity, loaded.discriminator));
    setRecord(loaded.sample_record);
    if (loaded.sample_record) recordKinds.current.set(loaded.sample_record.id, loaded.discriminator);
    setMapping({ map: loaded.tag_map ?? {}, suggested: new Set() });
    if (openTags(loaded.unknown_tags, loaded.invalid_tags).length > 0) setPanelOpen(true);
  }, [loaded]);

  const kind = useMemo(() => kindFromFields(fields), [fields]);
  const kindError = "error" in kind ? kind.error : null;
  const spec = useMemo(
    () =>
      "error" in kind
        ? null
        : contract.data?.discriminators.find((d) => d.code === kind.discriminator) ?? null,
    [kind, contract.data],
  );

  // An existing file is read again when its variables are to be mapped or the
  // document changes, so the panel knows its loops and suggestions too.
  const loadedOpen = loaded ? openTags(loaded.unknown_tags, loaded.invalid_tags) : [];
  const kindChanged = Boolean(loaded && !("error" in kind) && kind.discriminator !== loaded.discriminator);
  const readStored = Boolean(
    editing && canConfigure && loaded && !file && !("error" in kind) && (kindChanged || loadedOpen.length > 0),
  );
  const stored = useQuery({
    queryKey: ["document_management", "template-file", templateId],
    queryFn: async () => new File([await fetchTemplateFile(templateId!)], loaded!.file_name, { type: DOCX }),
    enabled: readStored,
    staleTime: Infinity,
  });
  const checkFile = file ?? (readStored ? stored.data ?? null : null);

  // Read the file's tags against the chosen document as soon as both are
  // known, before anything is saved. Answers already given are kept for the
  // tags still open; a close name is preselected for the rest.
  const checking = useMutation({
    mutationFn: checkTemplate,
    onSuccess: (result) => {
      setCheck(result);
      const open = openTags(result.unknown, result.invalid);
      setMapping((prev) => {
        const map: Record<string, string> = {};
        const suggested = new Set<string>();
        for (const tag of open) {
          if (tag in prev.map) {
            map[tag] = prev.map[tag];
            if (prev.suggested.has(tag)) suggested.add(tag);
          } else if (result.suggestions?.[tag]) {
            map[tag] = result.suggestions[tag];
            suggested.add(tag);
          }
        }
        return { map, suggested };
      });
      // Anything that does not match splits the page, mapped or not.
      if (open.length > 0) setPanelOpen(true);
    },
  });
  const checkKey =
    checkFile && !("error" in kind)
      ? `${file ? "new" : "stored"}:${checkFile.name}:${checkFile.size}:${kind.discriminator}`
      : null;
  const runCheck = checking.mutate;
  useEffect(() => {
    setCheck(null);
    if (!checkFile || "error" in kind) return;
    runCheck({ entity: kind.entity, discriminator: kind.discriminator, file: checkFile });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-run only when the file or the document changes
  }, [checkKey]);

  // What the panel shows: the latest check, else the saved file's tags.
  const view = check
    ? {
        tags: check.tags,
        open: openTags(check.unknown, check.invalid),
        invalid: check.invalid,
        loopSources: check.loop_sources ?? [],
      }
    : loaded && !file && !kindChanged
      ? { tags: loaded.tags, open: loadedOpen, invalid: loaded.invalid_tags, loopSources: [] as string[] }
      : null;
  const unmapped = view ? view.open.filter((t) => !(t in mapping.map)) : [];
  // Each matching variable's field, numbered ones included: from the latest
  // check, else as saved with the template (a reopened template whose
  // variables all match is not read again).
  const knownFields = check ? check.known_fields : loaded && !file && !kindChanged ? loaded.known_fields : undefined;
  // The variables a person sees: the open ones and those a field fills, not
  // the words a list fills for each of its items (as the panel lists them).
  const fieldKeys = new Set((spec?.fields ?? []).map((f) => f.key));
  const shownTotal = view
    ? knownFields
      ? view.open.length + Object.keys(knownFields).length
      : spec
        ? view.tags.filter((t) => view.open.includes(t) || fieldKeys.has(t.match(/^[A-Za-z_]\w*/)?.[0] ?? t)).length
        : view.tags.length
    : 0;

  // The Value column reads the template's Record, or — on a default, which
  // has none — the record picked under Preview with. The preview is never
  // saved: picking the Record itself would make the default that record's
  // own template, and every other record would lose it (2026-10-17).
  const shownRecord = record ?? preview;
  const sample = useQuery({
    queryKey: queryKeys.documentManagement.sample(spec?.code ?? "", shownRecord?.id ?? ""),
    queryFn: () => fetchSampleValues(spec!.code, shownRecord!.id),
    enabled: canConfigure && Boolean(spec && shownRecord && panelOpen),
    retry: false,
  });
  const valuesNote = canConfigure && shownRecord && sample.isError ? messageFor(sample.error) : null;

  const saving = useMutation({
    mutationFn: async () => {
      if ("error" in kind) throw new Error(kind.error);
      const open = view?.open ?? [];
      const tagMap = Object.fromEntries(
        open.filter((t) => t in mapping.map).map((t) => [t, mapping.map[t]]),
      );
      if (editing) {
        return updateTemplate(templateId!, {
          name,
          entity: kind.entity,
          discriminator: kind.discriminator,
          file,
          tagMap,
          sampleRecordId: record?.id ?? null,
        });
      }
      if (!file) throw new Error("Upload the Word file.");
      return createTemplate({
        entity: kind.entity,
        discriminator: kind.discriminator,
        name,
        file,
        tagMap,
        sampleRecordId: record?.id ?? null,
      });
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.documentManagement.all() });
      queryClient.setQueryData(["document_management", "template", saved.id], saved);
      router.push("/documents/templates");
    },
  });

  const removing = useMutation({
    mutationFn: () => deleteTemplate(templateId!),
    onSuccess: () => {
      const deleted = JSON.stringify(["document_management", "template", templateId]);
      router.push("/documents/templates");
      // Refresh the lists but not the deleted record, which this page still
      // watches: refetching it would 404 and flash "not found".
      queryClient.invalidateQueries({
        queryKey: queryKeys.documentManagement.all(),
        predicate: (q) => JSON.stringify(q.queryKey) !== deleted,
      });
    },
  });

  function recordKind(option: LookupOption): string | null {
    return recordKinds.current.get(option.id) ?? null;
  }

  function setField<K extends keyof TemplateFormFields>(key: K, value: TemplateFormFields[K]) {
    setFields((prev) => {
      const next = { ...prev, [key]: value };
      if (key === "isDeviation" && !value) next.deviationReportType = "";
      return next;
    });
    // A record belongs to its model, and a deviation to its report type.
    if (key === "model" && value !== fields.model) {
      setRecord(null);
      setPreview(null);
    }
    if (key === "deviationReportType" && record && value && recordKind(record) !== `deviation_${value}`) {
      setRecord(null);
    }
    if (key === "deviationReportType" && preview && value && recordKind(preview) !== `deviation_${value}`) {
      setPreview(null);
    }
  }

  // Stable between renders: the picker searches again whenever it changes.
  const model = fields.model;
  const reportType = fields.deviationReportType;
  const searchRecords = useCallback(
    async (q: string): Promise<LookupOption[]> => {
      if (model === "study") {
        const rows = await lookupStudies(q);
        return rows.map((s) => ({ id: s.id, label: s.study_number ?? "(no number)", detail: s.title }));
      }
      const wanted = reportType ? `deviation_${reportType}` : null;
      const rows = await lookupDeviations(q);
      return rows
        .filter((d) => !wanted || d.discriminator === wanted)
        .map((d) => {
          recordKinds.current.set(d.id, d.discriminator);
          return { id: d.id, label: d.deviation_number, detail: d.label ?? "unclassified" };
        });
    },
    [model, reportType],
  );

  function pickRecord(option: LookupOption | null) {
    setRecord(option);
    const picked = option ? recordKind(option) : null;
    if (fields.model === "deviation" && picked && !fields.deviationReportType) {
      setFields((prev) => ({
        ...prev,
        isDeviation: true,
        deviationReportType: picked.slice("deviation_".length),
      }));
    }
  }

  function mapTag(tag: string, key: string | null) {
    setMapping((prev) => {
      const map = { ...prev.map };
      if (key === null) delete map[tag];
      else map[tag] = key;
      const suggested = new Set(prev.suggested);
      suggested.delete(tag);
      return { map, suggested };
    });
  }

  const missingFile = !editing && !file;
  const pendingCheck =
    checking.isPending || (readStored && !check && !checking.isError && !stored.isError);
  const canSave =
    !readOnly && !kindError && !missingFile && unmapped.length === 0 && !saving.isPending && !pendingCheck;

  if (editing && existing.isLoading) {
    return <p className="p-6 text-[13px] text-muted-foreground">Loading the template…</p>;
  }
  if (editing && existing.isError) {
    return <p className="p-6 text-[13px] text-destructive">{messageFor(existing.error)}</p>;
  }

  const title = editing ? loaded?.name ?? "Template" : "New";
  // One template per document per record, plus a default (Nii, 2026-10-17).
  const recordHelp =
    fields.model === "deviation"
      ? "Pick a deviation for its own template, or leave empty for the default."
      : "Pick a study for its own template, or leave empty for the default.";

  return (
    <form
      className="flex h-full min-h-0 flex-col"
      onSubmit={(e) => {
        e.preventDefault();
        setTriedSave(true);
        if (unmapped.length > 0) setPanelOpen(true);
        if (canSave) saving.mutate();
      }}
    >
      <PageHeader
        crumbs={CRUMBS}
        title={title}
        actions={
          <>
            {editing && canDelete && (
              <GhostButton onClick={() => setConfirmDelete(true)} disabled={saving.isPending}>
                <Trash2 className="h-3.5 w-3.5" /> Delete
              </GhostButton>
            )}
            <GhostButton onClick={() => router.push("/documents/templates")} disabled={saving.isPending}>
              {readOnly ? "Back" : "Discard"}
            </GhostButton>
            {!readOnly && (
              <PrimaryButton type="submit" disabled={saving.isPending || (triedSave && !canSave)}>
                {saving.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Save
              </PrimaryButton>
            )}
          </>
        }
      />

      <div className="min-h-0 flex-1 overflow-auto bg-card">
        {saving.isError && (
          <p className="border-b border-destructive/30 bg-destructive/10 px-6 py-2 text-[13px] text-destructive" role="alert">
            {messageFor(saving.error)}
          </p>
        )}

        <FormSection
          heading="Upload Word Template"
          columns={2}
          gutter={false}
          // The Variables panel gets the larger share while it is open.
          grid={panelOpen && view ? "md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : undefined}
        >
          <div className="flex flex-col gap-5">
            <Field label="Name" help="Defaults to the document's name when left blank.">
              <ErpInput
                value={name}
                disabled={readOnly}
                placeholder={spec?.label ?? ""}
                onChange={(e) => setName(e.target.value)}
              />
            </Field>

            <Field label="Select a Model" required>
              <ErpSelect
                value={fields.model}
                disabled={readOnly}
                onChange={(e) => setField("model", e.target.value as TemplateEntity | "")}
              >
                <option value="" />
                <option value="study">{MODEL_LABELS.study}</option>
                <option value="deviation">{MODEL_LABELS.deviation}</option>
              </ErpSelect>
            </Field>

            <Field label="Record" htmlFor="dm-record" help={fields.model ? recordHelp : "Select a model first."}>
              {readOnly ? (
                <span className="text-sm" data-testid="record-name">
                  {record ? `${record.label}${record.detail ? ` · ${record.detail}` : ""}` : "—"}
                </span>
              ) : (
                <LookupPicker
                  value={record}
                  onChange={pickRecord}
                  search={searchRecords}
                  placeholder={fields.model === "deviation" ? "Search deviations…" : "Search studies…"}
                  inputId="dm-record"
                  disabled={!fields.model}
                  minChars={0}
                />
              )}
            </Field>

            <Field label="Document" required={!editing} htmlFor="dm-document">
              <div className="flex flex-wrap items-center gap-3">
                <span className="min-w-0 truncate text-sm" data-testid="document-name">
                  {file?.name ?? loaded?.file_name ?? <span className="text-muted-foreground">No file yet</span>}
                </span>
                {loaded && !file && (
                  <GhostButton
                    onClick={async () => saveBlob(await fetchTemplateFile(loaded.id), loaded.file_name)}
                    title={`Download ${loaded.file_name}`}
                  >
                    <Download className="h-3.5 w-3.5" /> Download
                  </GhostButton>
                )}
                {!readOnly && (
                  <>
                    <input
                      id="dm-document"
                      type="file"
                      accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                      className="sr-only"
                      onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                    />
                    <label
                      htmlFor="dm-document"
                      className="flex h-8 cursor-pointer items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70"
                    >
                      <Upload className="h-3.5 w-3.5" /> Upload your file
                    </label>
                  </>
                )}
              </div>
              {triedSave && missingFile && <p className="text-xs text-destructive">Upload the Word file.</p>}
              {checking.isPending && (
                <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading the file&apos;s tags…
                </p>
              )}
              {checking.isError && <p className="text-[13px] text-destructive">{messageFor(checking.error)}</p>}
              {view && (
                <TagLine
                  total={shownTotal}
                  open={view.open.length}
                  unmapped={unmapped.length}
                  panelOpen={panelOpen}
                  onShow={() => setPanelOpen(true)}
                />
              )}
              {triedSave && unmapped.length > 0 && (
                <p className="text-[13px] text-destructive" role="alert">
                  Resolve every variable before saving.
                </p>
              )}
            </Field>

            <div className="flex flex-col gap-3">
              <CheckField
                label="Is Deviation Report"
                checked={fields.isDeviation}
                disabled={readOnly}
                onChange={(v) => setField("isDeviation", v)}
              />
              <CheckField
                label="Change Order Template"
                checked={fields.isChangeOrder}
                disabled={readOnly || fields.isPharmacy}
                onChange={(v) => setField("isChangeOrder", v)}
              />
              <CheckField
                label="Pharmacy Template"
                checked={fields.isPharmacy}
                disabled={readOnly || fields.isChangeOrder}
                onChange={(v) => setField("isPharmacy", v)}
              />
            </div>

            {fields.isDeviation && (
              <Field label="Deviation Report Type" required>
                <ErpSelect
                  value={fields.deviationReportType}
                  disabled={readOnly}
                  onChange={(e) => setField("deviationReportType", e.target.value)}
                >
                  <option value="" />
                  {DEVIATION_REPORT_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </ErpSelect>
              </Field>
            )}

            {(triedSave || (fields.model !== "" && editing)) && kindError && (
              <p className="text-[13px] text-destructive" role="alert">
                {kindError}
              </p>
            )}
          </div>

          {panelOpen && view && (
            <VariablesPanel
              tags={view.tags}
              open={view.open}
              loopSources={view.loopSources}
              fields={spec?.fields ?? []}
              tagMap={mapping.map}
              suggested={mapping.suggested}
              snippets={check?.snippets ?? {}}
              knownFields={knownFields}
              onMap={mapTag}
              values={sample.data?.values ?? null}
              withValues={canConfigure && Boolean(shownRecord) && !sample.isError}
              valuesNote={valuesNote}
              readOnly={readOnly}
              onClose={() => setPanelOpen(false)}
              valuesFrom={
                canConfigure && !record && fields.model ? (
                  <div className="flex items-center gap-2">
                    <label htmlFor="dm-preview" className="shrink-0 text-[12px] text-muted-foreground">
                      Preview with
                    </label>
                    <div className="min-w-0 flex-1">
                      <LookupPicker
                        inputId="dm-preview"
                        value={preview}
                        onChange={setPreview}
                        search={searchRecords}
                        placeholder={fields.model === "deviation" ? "Search deviations…" : "Search studies…"}
                        minChars={0}
                      />
                    </div>
                  </div>
                ) : null
              }
            />
          )}
        </FormSection>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title="Delete this template?"
        message="The document that uses it cannot be exported until a new one is created."
        confirmLabel="Delete"
        pending={removing.isPending}
        error={removing.error ? messageFor(removing.error) : undefined}
        onConfirm={() => removing.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </form>
  );
}
