"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, FileText, Plus, Trash2, Upload } from "lucide-react";

import { formatAttachmentSize, uploadAttachment } from "@/lib/attachments";
import { postMessage } from "@/lib/chatter";
import { getSpeciesPolicies, type TestSystem } from "@/lib/test-management";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AnimalHeaderForm } from "./AnimalHeaderForm";
import { NEW_ANIMAL_TABS, AnimalTabStrip, type NewAnimalTabId } from "./animal-tabs";
import { RecordsTab, createRecordOf, type Kind } from "./RecordsTab";
import { EmptyState, ErrorState, PageHeader } from "./shared";

type Line = Record<string, unknown>;
type Drafts = Partial<Record<Kind, Line[]>> & {
  comments?: string[];
  attachments?: File[];
};

/**
 * A new animal, entered on the same two-section page it will be read on:
 * the form above, the record tabs below — and everything saved together.
 *
 * Odoo's form let you add a weighing or a study record before the first
 * save and wrote them with the animal. The tabs here do the same: lines are
 * held on the page and posted the moment the animal exists. Odoo did it by
 * creating the animal first and filling it in, which is how its intake left
 * blank ID numbers behind; here nothing is written until Create is pressed.
 *
 * Study records and weighings only (2026-11-18): the animal's health
 * records, from body temperature to dental, are entered in Veterinary Care
 * once the animal exists.
 *
 * If the animal saves and a line then fails, the animal is kept (it is
 * real) and the failures are listed with a link to it, so nothing typed is
 * lost silently.
 */
export function TestSystemFormContent() {
  const router = useRouter();
  const [tab, setTab] = useState<NewAnimalTabId>("studies");
  const [drafts, setDrafts] = useState<Drafts>({});
  const [created, setCreated] = useState<TestSystem | null>(null);
  const [failures, setFailures] = useState<string[]>([]);

  const addLine = (kind: Kind) => (body: Line) =>
    setDrafts((d) => ({ ...d, [kind]: [...(d[kind] ?? []), body] }));
  // A held line can be fixed or dropped before the animal is created, as a
  // saved one can (QA, 2026-10-12).
  const updateLine = (kind: Kind) => (index: number, body: Line) =>
    setDrafts((d) => ({ ...d, [kind]: (d[kind] ?? []).map((row, i) => (i === index ? body : row)) }));
  const removeLine = (kind: Kind) => (index: number) =>
    setDrafts((d) => ({ ...d, [kind]: (d[kind] ?? []).filter((_, i) => i !== index) }));
  // The date of birth being typed above limits every date below it.
  const [birthDate, setBirthDate] = useState<string | undefined>(undefined);
  // Where the animal will be housed: its first movement starts there.
  const [locationName, setLocationName] = useState<string | undefined>(undefined);

  const linesHeld = Object.values(drafts).reduce((n, rows) => n + (rows?.length ?? 0), 0);

  async function saveLines(animal: TestSystem) {
    const jobs: { label: string; run: () => Promise<unknown> }[] = [];
    for (const t of NEW_ANIMAL_TABS) {
      if (t.id === "comments" || t.id === "attachments") continue;
      const kind = t.id;
      for (const body of drafts[kind] ?? []) {
        jobs.push({ label: t.label, run: () => createRecordOf(kind, animal.id, body) });
      }
    }
    for (const note of drafts.comments ?? []) {
      jobs.push({
        label: "Comments",
        run: () => postMessage("tms.test_system", animal.id, { body: note }),
      });
    }
    for (const file of drafts.attachments ?? []) {
      jobs.push({
        label: `Attachments (${file.name})`,
        run: () => uploadAttachment("tms.test_system", animal.id, file),
      });
    }

    const results = await Promise.allSettled(jobs.map((j) => j.run()));
    const failed = results.flatMap((r, i) =>
      r.status === "rejected"
        ? [`${jobs[i].label}: ${r.reason instanceof Error ? r.reason.message : "could not be saved"}`]
        : [],
    );
    if (failed.length === 0) {
      router.push(`/tests/test-systems/${animal.id}`);
      return;
    }
    setCreated(animal);
    setFailures(failed);
  }

  const draftFor = (kind: Kind) => ({
    rows: drafts[kind] ?? [],
    onAdd: addLine(kind),
    onUpdate: updateLine(kind),
    onRemove: removeLine(kind),
  });
  // The Create and Cancel buttons render in the page header, which stays
  // put while the form scrolls under it: header fields and tab lines are one
  // record, and the button that saves them is always in reach (Nii,
  // 2026-10-06).
  const [actionsSlot, setActionsSlot] = useState<HTMLDivElement | null>(null);
  // The species picked above decides how the tabs below behave before the
  // animal exists: a marmoset's first weighing is in grams, and only the
  // vaccines its species is given are offered. Without this, "420" typed
  // for a marmoset was saved as 420 kilograms (Nii, 2026-10-06).
  const [speciesId, setSpeciesId] = useState<string | undefined>(undefined);
  const { data: policies } = useQuery({
    queryKey: queryKeys.testManagement.policies(),
    queryFn: getSpeciesPolicies,
  });
  const weightUnit = policies?.find((p) => p.species_id === speciesId)?.weight_unit ?? "kilograms";

  return (
    <div className="p-6">
      <Link
        href="/tests/test-systems"
        className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" />
        Test Systems
      </Link>

      {/* The module pages scroll inside SidebarLayout's own container, under
          the app bar, so the header sticks to the top of THAT: an offset for
          the app bar left a band the form showed through. Above the page,
          under any modal. */}
      <div className="sticky top-0 z-10 -mx-6 mb-4 border-b border-border bg-background px-6 pt-2">
        <PageHeader
          title="New Test System"
          subtitle={
            linesHeld > 0
              ? `${linesHeld} line${linesHeld === 1 ? "" : "s"} below will be saved with the animal.`
              : "Leave the ID number blank to auto-generate the animal number."
          }
          actions={<div ref={setActionsSlot} />}
        />
      </div>

      {created ? (
        <div className="mb-6" role="alert">
          <ErrorState
            message={`${created.name} was created, but ${failures.length} line${
              failures.length === 1 ? " was" : "s were"
            } not saved: ${failures.join("; ")}.`}
          />
          <Link
            href={`/tests/test-systems/${created.id}`}
            className="mt-2 inline-block text-sm font-medium text-primary underline"
          >
            Open {created.name} and add them there
          </Link>
        </div>
      ) : (
        <AnimalHeaderForm
          onSaved={saveLines}
          onCancel={() => router.push("/tests/test-systems")}
          actionsIn={actionsSlot}
          onSpeciesChange={setSpeciesId}
          onBirthDateChange={setBirthDate}
          onLocationChange={setLocationName}
        />
      )}

      <AnimalTabStrip active={tab} onSelect={setTab} tabs={NEW_ANIMAL_TABS} />

      {tab === "comments" ? (
        <DraftComments
          notes={drafts.comments ?? []}
          onAdd={(note) => setDrafts((d) => ({ ...d, comments: [...(d.comments ?? []), note] }))}
          onRemove={(index) =>
            setDrafts((d) => ({ ...d, comments: (d.comments ?? []).filter((_, i) => i !== index) }))
          }
        />
      ) : tab === "attachments" ? (
        <DraftFiles
          files={drafts.attachments ?? []}
          onAdd={(picked) =>
            setDrafts((d) => ({ ...d, attachments: [...(d.attachments ?? []), ...picked] }))
          }
          onRemove={(index) =>
            setDrafts((d) => ({
              ...d,
              attachments: (d.attachments ?? []).filter((_, i) => i !== index),
            }))
          }
        />
      ) : (
        <RecordsTab
          testSystemId=""
          kind={tab}
          draft={draftFor(tab)}
          weightUnit={weightUnit}
          birthDate={birthDate}
          currentLocation={locationName}
        />
      )}

    </div>
  );
}

/**
 * Notes for an animal that does not exist yet. Posted to its chatter thread
 * once it does, which is where Comments live on the animal's page.
 */
function DraftComments({
  notes,
  onAdd,
  onRemove,
}: {
  notes: string[];
  onAdd: (note: string) => void;
  onRemove: (index: number) => void;
}) {
  const [text, setText] = useState("");
  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-medium text-foreground">Comments</h2>
      </div>
      <PermissionGate appId="test_management" action="create">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!text.trim()) return;
            onAdd(text.trim());
            setText("");
          }}
          className="mb-3 flex gap-2"
        >
          <input
            type="text"
            aria-label="Note"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Add a note"
            className="min-w-0 flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={!text.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-sm hover:bg-muted disabled:opacity-50"
          >
            <Plus className="size-4" />
            Add New Line
          </button>
        </form>
      </PermissionGate>
      {notes.length === 0 ? (
        <EmptyState title="No comments" detail="Notes added here are saved with the animal." />
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border text-sm">
          {notes.map((n, i) => (
            <li key={i} className="flex items-start justify-between gap-3 px-3 py-2">
              <span className="min-w-0 flex-1">{n}</span>
              <button
                type="button"
                onClick={() => onRemove(i)}
                aria-label="Delete note"
                title="Delete"
                className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              >
                <Trash2 className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Files for an animal that does not exist yet: held on the page and uploaded
 * the moment it does, as the lines in the other tabs are.
 */
function DraftFiles({
  files,
  onAdd,
  onRemove,
}: {
  files: File[];
  onAdd: (picked: File[]) => void;
  onRemove: (index: number) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-medium text-foreground">Attachments</h2>
        <PermissionGate appId="test_management" action="create">
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-sm hover:bg-muted"
          >
            <Upload className="size-4" />
            Attach
          </button>
          <input
            ref={inputRef}
            type="file"
            multiple
            aria-label="Files to attach"
            className="hidden"
            onChange={(e) => {
              onAdd(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
        </PermissionGate>
      </div>
      {files.length === 0 ? (
        <EmptyState title="No files" detail="Files added here are saved with the animal." />
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border text-sm">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="flex items-center gap-3 px-3 py-2">
              <FileText className="size-4 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate" title={f.name}>
                {f.name}
              </span>
              <span className="shrink-0 text-xs text-muted-foreground">
                {formatAttachmentSize(f.size)}
              </span>
              <button
                type="button"
                onClick={() => onRemove(i)}
                aria-label={`Remove ${f.name}`}
                title="Remove"
                className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              >
                <Trash2 className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
