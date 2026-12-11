"use client";

import { useDeferredValue, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, FolderInput, Loader2, Plus, Trash2, X } from "lucide-react";

import {
  ACCESS_LEVEL_HINTS,
  ACCESS_LEVEL_LABELS,
  FOLDER_NAME_MAX,
  LONG_TEXT_MAX,
  atLeast,
  deleteFolder,
  getFolder,
  getFolderAccess,
  getGroupOptions,
  setFolderAccess,
  updateFolder,
  type AccessLevel,
  type FolderAccess,
  type FolderDetail,
  type GroupOption,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";

import {
  CheckField,
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  GhostButton,
  ListTable,
  PageHeader,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
  type Crumb,
} from "@/components/erp";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Button } from "@/components/ui/button";

import { cn } from "@/lib/utils";

import { libraryCrumbs, useFolderTree } from "./library-ui";

const LEVELS: AccessLevel[] = ["read", "write", "manage"];

export function FolderSettingsContent({ id }: { id: string }) {
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.folders.detail(id),
    queryFn: () => getFolder(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (query.isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  if (isNotFound(query.error)) {
    return <RecordNotFound listHref="/document-library" listLabel="Document Library" what="folder" />;
  }
  if (!query.data) {
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(query.error, "Couldn't load this folder.")}
      </div>
    );
  }
  return <FolderSettings key={query.data.id} folder={query.data} />;
}

function FolderSettings({ folder }: { folder: FolderDetail }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const canManage = atLeast(folder.level, "manage");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [moving, setMoving] = useState(false);
  const [historyKey, setHistoryKey] = useState(0);

  const refresh = (updated?: FolderDetail) => {
    if (updated) qc.setQueryData(queryKeys.documentLibrary.folders.detail(folder.id), updated);
    void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.tree() });
    void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.folders.all() });
    setHistoryKey((k) => k + 1);
  };

  const removeMutation = useMutation({
    mutationFn: () => deleteFolder(folder.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.tree() });
      toast("Folder deleted");
      const parent = folder.path.length > 1 ? folder.path[folder.path.length - 2] : null;
      router.push(parent ? `/document-library?folder=${parent.id}` : "/document-library");
    },
  });

  const notEmpty = folder.subfolder_count > 0 || folder.document_count > 0;
  const deleteReason = folder.is_system
    ? "A system folder can't be deleted."
    : notEmpty
      ? "Only an empty folder can be deleted. Move or trash what is in it first."
      : undefined;

  const crumbs: Crumb[] = libraryCrumbs(folder.path);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={crumbs}
        title="Folder settings"
        status={folder.is_system ? <StatusPill tone="info">System folder</StatusPill> : undefined}
        actions={
          canManage && (
            <div className="flex flex-wrap items-center gap-2">
              <span title={folder.is_system ? "A system folder keeps its place." : undefined}>
                <GhostButton onClick={() => setMoving(true)} disabled={folder.is_system}>
                  <FolderInput className="size-3.5" /> Move folder
                </GhostButton>
              </span>
              <span title={deleteReason}>
                <GhostButton onClick={() => setConfirmDelete(true)} disabled={!!deleteReason}>
                  <Trash2 className="size-3.5" /> Delete folder
                </GhostButton>
              </span>
            </div>
          )
        }
      />
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-8 px-4 py-5 sm:px-6">
          <DetailsForm folder={folder} editable={canManage && !folder.is_system} onSaved={refresh} />
          <p className="text-[13px] text-muted-foreground">
            {folder.document_count} document{folder.document_count === 1 ? "" : "s"} and{" "}
            {folder.subfolder_count} sub-folder{folder.subfolder_count === 1 ? "" : "s"} · created{" "}
            {folder.created_at ? formatDateTime(folder.created_at) : "—"}
            {folder.created_by ? ` by ${folder.created_by.full_name ?? folder.created_by.email}` : ""}
          </p>
          {canManage ? (
            <AccessEditor folder={folder} onSaved={() => refresh()} />
          ) : (
            <p className="text-sm text-muted-foreground">Only this folder&apos;s managers can change its access.</p>
          )}
          <Chatter key={historyKey} resModel="dl_folder" resId={folder.id} />
        </div>
      </div>

      {moving && (
        <MoveFolderDialog
          folder={folder}
          onClose={() => setMoving(false)}
          onMoved={(updated) => {
            setMoving(false);
            refresh(updated);
            toast("Folder moved");
          }}
        />
      )}
      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${folder.name}?`}
        message="The empty folder is removed. Its parent's history records the deletion."
        confirmLabel="Delete"
        pending={removeMutation.isPending}
        error={removeMutation.error ? formErrorFrom(removeMutation.error) : null}
        onConfirm={() => removeMutation.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

// ── Move ─────────────────────────────────────────────────────────────────────

const TOP_LEVEL = "__top__";

/** Pick the folder's new parent: one the user manages, never the folder itself
 *  or anything below it. "Top level" is a Document Manager's, and only for a
 *  folder that already sets its own access (the API says the same). */
function MoveFolderDialog({
  folder,
  onClose,
  onMoved,
}: {
  folder: FolderDetail;
  onClose: () => void;
  onMoved: (updated: FolderDetail) => void;
}) {
  const tree = useFolderTree();
  const perms = useAppPermissions("document_library");
  const [target, setTarget] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const below = new Set<string>([folder.id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const f of tree.folders) {
      if (f.parent_id && below.has(f.parent_id) && !below.has(f.id)) {
        below.add(f.id);
        grew = true;
      }
    }
  }
  const options = [
    ...(perms.has("configure") && folder.parent_id !== null
      ? [{ value: TOP_LEVEL, label: "Top level" }]
      : []),
    ...tree.folders
      .filter((f) => atLeast(f.level, "manage") && !below.has(f.id) && f.id !== folder.parent_id)
      .map((f) => ({ value: f.id, label: tree.paths.get(f.id) ?? f.name }))
      .sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: "base" })),
  ];

  const mutation = useMutation({
    mutationFn: () => updateFolder(folder.id, { parent_id: target === TOP_LEVEL ? null : target }),
    onSuccess: onMoved,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  return (
    <Modal open onClose={onClose} title={`Move ${folder.name}`} maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!target) setErrors({ parent_id: "Choose where to move it." });
          else mutation.mutate();
        }}
      >
        <Field
          label="Move into"
          required
          help="Folders you manage. Its documents and sub-folders move with it; its access follows the new place unless it sets its own."
        >
          <SearchableSelect
            value={target}
            onChange={(v) => {
              setTarget(v);
              setErrors((prev) => clearField(prev, "parent_id"));
            }}
            options={options}
            placeholder="Choose a folder…"
            searchPlaceholder="Search folders…"
          />
          {errors.parent_id && <p className="text-[13px] text-destructive">{errors.parent_id}</p>}
          {errors.name && <p className="text-[13px] text-destructive">{errors.name}</p>}
        </Field>
        {formErrorFrom(mutation.error) && (
          <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Move
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── Name and description ─────────────────────────────────────────────────────

function DetailsForm({
  folder,
  editable,
  onSaved,
}: {
  folder: FolderDetail;
  editable: boolean;
  onSaved: (updated: FolderDetail) => void;
}) {
  const [name, setName] = useState(folder.name);
  const [description, setDescription] = useState(folder.description ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const dirty = name !== folder.name || description !== (folder.description ?? "");
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () => updateFolder(folder.id, { name: name.trim(), description: description.trim() || null }),
    onSuccess: (updated) => {
      setErrors({});
      setName(updated.name);
      setDescription(updated.description ?? "");
      onSaved(updated);
      toast("Saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!name.trim()) setErrors({ name: "Name is required." });
        else mutation.mutate();
      }}
    >
      <h2 className="text-sm font-semibold text-foreground">Details</h2>
      {folder.is_system && (
        <p className="text-[13px] text-muted-foreground">
          A system folder keeps its name and place; its access can still be changed.
        </p>
      )}
      <Field label="Name" required>
        <ErpInput
          value={name}
          disabled={!editable}
          maxLength={FOLDER_NAME_MAX}
          onChange={(e) => {
            setName(e.target.value);
            setErrors((prev) => clearField(prev, "name"));
          }}
        />
        {errors.name && <p className="text-[13px] text-destructive">{errors.name}</p>}
      </Field>
      <Field label="Description">
        <ErpTextarea
          rows={2}
          value={description}
          disabled={!editable}
          maxLength={LONG_TEXT_MAX}
          onChange={(e) => setDescription(e.target.value)}
        />
      </Field>
      {formErrorFrom(mutation.error) && (
        <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>
      )}
      {editable && (
        <div className="flex gap-2">
          <span title={dirty ? undefined : "Nothing has changed yet."}>
            <PrimaryButton type="submit" disabled={!dirty || mutation.isPending}>
              {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </PrimaryButton>
          </span>
          {dirty && (
            <GhostButton
              onClick={() =>
                guard(() => {
                  setName(folder.name);
                  setDescription(folder.description ?? "");
                  setErrors({});
                })
              }
            >
              Discard
            </GhostButton>
          )}
        </div>
      )}
      {dialog}
    </form>
  );
}

// ── Access ───────────────────────────────────────────────────────────────────

type Row = { group_id: string; group_name: string; app_name: string; level: AccessLevel };

function AccessEditor({ folder, onSaved }: { folder: FolderDetail; onSaved: () => void }) {
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.folders.access(folder.id),
    queryFn: () => getFolderAccess(folder.id),
  });
  if (query.isLoading) return <p className="text-sm text-muted-foreground">Loading access…</p>;
  if (!query.data) {
    return <p className="text-sm text-destructive">{formErrorFrom(query.error, "Couldn't load the access.")}</p>;
  }
  return <AccessForm key={JSON.stringify(query.data)} folder={folder} access={query.data} onSaved={onSaved} />;
}

function AccessForm({
  folder,
  access,
  onSaved,
}: {
  folder: FolderDetail;
  access: FolderAccess;
  onSaved: () => void;
}) {
  const qc = useQueryClient();
  const isTop = folder.parent_id === null;
  const initialRows: Row[] = access.inherit_access ? [] : access.entries;
  const [inherit, setInherit] = useState(access.inherit_access);
  const [rows, setRows] = useState<Row[]>(initialRows);
  const [errors, setErrors] = useState<FieldErrors>({});

  const signature = (inh: boolean, list: Row[]) =>
    `${inh}|${list.map((r) => `${r.group_id}:${r.level}`).sort().join(",")}`;
  const dirty = signature(inherit, rows) !== signature(access.inherit_access, initialRows);
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () =>
      setFolderAccess(folder.id, {
        inherit_access: inherit,
        entries: inherit ? [] : rows.map((r) => ({ group_id: r.group_id, level: r.level })),
      }),
    onSuccess: (saved) => {
      qc.setQueryData(queryKeys.documentLibrary.folders.access(folder.id), saved);
      setErrors({});
      onSaved();
      toast("Access saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const startOwn = () => {
    // Start from what applies today, so turning inheritance off changes nothing
    // until the manager edits a row.
    setRows(access.entries);
    setInherit(false);
  };

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h2 className="text-sm font-semibold text-foreground">Access</h2>
        <p className="text-[13px] text-muted-foreground">
          Security groups and what they may do here. Sub-folders follow this folder unless they set their own.
        </p>
      </div>

      {!isTop && (
        <CheckField
          label="Same access as the parent folder"
          help={
            inherit && access.inherited_from
              ? `Follows ${access.inherited_from.name}. Untick to set this folder's own access.`
              : "Ticking it drops this folder's own list and follows its parent again."
          }
          checked={inherit}
          onChange={(checked) => (checked ? setInherit(true) : startOwn())}
        />
      )}
      {errors.inherit_access && <p className="text-[13px] text-destructive">{errors.inherit_access}</p>}

      <div className="overflow-x-auto rounded-lg border border-border">
        <ListTable
          head={
            <>
              <Th>Group</Th>
              <Th>App</Th>
              <Th className="w-48">Level</Th>
              {!inherit && <Th className="w-10" />}
            </>
          }
        >
          {(inherit ? access.entries : rows).length === 0 ? (
            <Tr>
              <Td colSpan={inherit ? 3 : 4} className="text-muted-foreground">
                {inherit
                  ? "The parent folder grants no group access — only Document Managers see it."
                  : "No group has access yet — only Document Managers see this folder."}
              </Td>
            </Tr>
          ) : (
            (inherit ? access.entries : rows).map((row) => (
              <Tr key={row.group_id}>
                <Td className="max-w-[16rem]">
                  <span className="block truncate" title={row.group_name}>
                    {row.group_name}
                  </span>
                </Td>
                <Td className="text-muted-foreground">{row.app_name}</Td>
                <Td>
                  {inherit ? (
                    <span title={ACCESS_LEVEL_HINTS[row.level]}>{ACCESS_LEVEL_LABELS[row.level]}</span>
                  ) : (
                    <ErpSelect
                      aria-label={`Level for ${row.group_name}`}
                      value={row.level}
                      onChange={(e) =>
                        setRows((prev) =>
                          prev.map((r) =>
                            r.group_id === row.group_id ? { ...r, level: e.target.value as AccessLevel } : r,
                          ),
                        )
                      }
                    >
                      {LEVELS.map((level) => (
                        <option key={level} value={level}>
                          {ACCESS_LEVEL_LABELS[level]}
                        </option>
                      ))}
                    </ErpSelect>
                  )}
                </Td>
                {!inherit && (
                  <Td>
                    <button
                      type="button"
                      aria-label={`Remove ${row.group_name}`}
                      title={`Remove ${row.group_name}`}
                      onClick={() => setRows((prev) => prev.filter((r) => r.group_id !== row.group_id))}
                      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <X className="size-4" />
                    </button>
                  </Td>
                )}
              </Tr>
            ))
          )}
        </ListTable>
      </div>

      {!inherit && (
        <GroupAdder
          exclude={new Set(rows.map((r) => r.group_id))}
          onAdd={(group) =>
            setRows((prev) => [
              ...prev,
              { group_id: group.id, group_name: group.name, app_name: group.app_name, level: "read" },
            ])
          }
        />
      )}
      {errors.entries && <p className="text-[13px] text-destructive">{errors.entries}</p>}
      <ul className="space-y-0.5 text-[13px] text-muted-foreground">
        {LEVELS.map((level) => (
          <li key={level}>
            <span className="font-medium text-foreground">{ACCESS_LEVEL_LABELS[level]}</span> —{" "}
            {ACCESS_LEVEL_HINTS[level]}
          </li>
        ))}
      </ul>
      {formErrorFrom(mutation.error) && <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>}
      <div className="flex gap-2">
        <span title={dirty ? undefined : "Nothing has changed yet."}>
          <PrimaryButton onClick={() => mutation.mutate()} disabled={!dirty || mutation.isPending}>
            {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Save access
          </PrimaryButton>
        </span>
        {dirty && (
          <GhostButton
            onClick={() =>
              guard(() => {
                setInherit(access.inherit_access);
                setRows(initialRows);
                setErrors({});
              })
            }
          >
            Discard
          </GhostButton>
        )}
      </div>
      {dialog}
    </section>
  );
}

/** Search security groups on the server as you type — the full list is long
 *  and grows with every app and every custom group. */
function GroupAdder({ exclude, onAdd }: { exclude: Set<string>; onAdd: (group: GroupOption) => void }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const q = useDeferredValue(text.trim());
  const box = useRef<HTMLDivElement>(null);
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.groups(q),
    queryFn: () => getGroupOptions(q),
    enabled: open,
    staleTime: 60_000,
  });
  const options = (query.data ?? []).filter((g) => !exclude.has(g.id));

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  return (
    <div ref={box} className="relative w-full sm:w-96">
      <div className="relative">
        <Plus className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <ErpInput
          aria-label="Add a group"
          placeholder="Add a group — type to search…"
          value={text}
          maxLength={100}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setText(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && open) {
              e.preventDefault();
              setOpen(false);
            }
          }}
          className="pl-8"
        />
      </div>
      {open && (
        <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-md border border-border bg-popover py-1 text-sm shadow-md">
          {query.isLoading ? (
            <li className="px-3 py-2 text-muted-foreground">Searching…</li>
          ) : options.length === 0 ? (
            <li className="px-3 py-2 text-muted-foreground">No matching groups.</li>
          ) : (
            options.map((group) => (
              <li key={group.id}>
                <button
                  type="button"
                  onClick={() => {
                    onAdd(group);
                    setText("");
                    setOpen(false);
                  }}
                  className={cn("flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left hover:bg-muted")}
                >
                  <span className="truncate">{group.name}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{group.app_name}</span>
                </button>
              </li>
            ))
          )}
          {(query.data?.length ?? 0) >= 100 && (
            <li className="px-3 py-1.5 text-xs text-muted-foreground">Showing the first 100 — type to narrow.</li>
          )}
        </ul>
      )}
    </div>
  );
}
