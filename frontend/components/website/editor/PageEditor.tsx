"use client";

/**
 * The page editor: the list of blocks on the left, the page as visitors will
 * see it in the middle (drawn by the same components as the public site) and
 * the chosen block's form on the right.
 *
 * The draft saves itself a moment after the last change. Nothing reaches the
 * public site until Publish. A draft with a block that would be refused is not
 * sent: the block is marked and the form says what to fix.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, History as HistoryIcon, Monitor, Redo2, Settings2, Smartphone, Tablet, Undo2 } from "lucide-react";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SlideOver } from "@/components/shared/SlideOver";
import { ErpTextarea, Field, GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { BlockSection } from "@/components/website/blocks/Blocks";
import { SiteFooter, SiteFrame, SiteHeader } from "@/components/website/blocks/SiteChrome";
import { previewContext } from "@/components/website/blocks/context";
import "@/components/website/blocks/site.css";
import { BlockForm } from "@/components/website/editor/BlockForm";
import { BlockListPanel } from "@/components/website/editor/BlockListPanel";
import { PageSettingsPanel } from "@/components/website/editor/PageSettingsPanel";
import { VersionsPanel } from "@/components/website/editor/VersionsPanel";
import { pushHistory, redo, startHistory, undo, type History } from "@/components/website/editor/history";
import { blockProblems, type Problems } from "@/components/website/editor/problems";
import { pageStatus } from "@/components/website/pages/PageListContent";
import { API_BASE, ApiError } from "@/lib/api-client";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  BLOCK_LABELS,
  asBlocks,
  duplicateBlock,
  newBlock,
  parseVideoUrl,
  type Block,
  type BlockType,
  type MediaFile,
} from "@/lib/website-blocks";
import {
  PAGE_RES_MODEL,
  deletePage,
  discardPageDraft,
  fetchFormOptions,
  fetchPage,
  fetchPageOptions,
  fetchPreview,
  fetchSources,
  publishPage,
  savePageContent,
  unpublishPage,
  type WebPage,
} from "@/lib/website";

export const AUTOSAVE_MS = 1500;
const REASON_MAX = 500;

type Device = "desktop" | "tablet" | "phone";
const DEVICES: { key: Device; label: string; width: number | null; icon: typeof Monitor }[] = [
  { key: "desktop", label: "Desktop", width: null, icon: Monitor },
  { key: "tablet", label: "Tablet", width: 768, icon: Tablet },
  { key: "phone", label: "Phone", width: 390, icon: Smartphone },
];

type Panel = "blocks" | "preview" | "form";
type SaveState = "idle" | "saving" | "error" | "conflict";

/** What the server said about a save, in one line. */
function saveMessage(err: unknown): string {
  const fields = Object.values(fieldErrorsFrom(err));
  if (fields.length > 0) return fields[0];
  return formErrorFrom(err, "Couldn't save the draft.") ?? "Couldn't save the draft.";
}

/** The server works out a video's provider on save; the preview needs it now. */
function forPreview(block: Block): Block {
  if (block.type !== "video") return block;
  const found = parseVideoUrl(block.url ?? "");
  return { ...block, provider: found?.provider ?? null, video_id: found?.video_id ?? null };
}

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable;
}

function IconButton({
  label,
  onClick,
  disabled,
  active,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  active?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={active}
      disabled={disabled}
      onClick={onClick}
      className={`flex size-8 items-center justify-center rounded-md text-foreground hover:bg-muted disabled:opacity-40 ${active ? "bg-muted" : ""}`}
    >
      {children}
    </button>
  );
}

// ── The editor ────────────────────────────────────────────────────────────────

function Editor({
  initial,
  onReset,
  onReload,
}: {
  initial: WebPage;
  /** The draft was replaced on the server (discarded, restored): start again from it. */
  onReset: (page: WebPage) => void;
  /** Someone else saved: fetch their copy and start again from it. */
  onReload: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("website");
  const canEdit = perms.canUpdate;
  const canPublish = perms.has("publish");

  const [page, setPage] = useState(initial);
  const [history, setHistory] = useState<History<Block[]>>(() => startHistory(asBlocks(initial.draft_content)));
  const blocks = history.present;
  const [media, setMedia] = useState<Record<string, MediaFile>>(initial.media ?? {});
  const [selectedId, setSelectedId] = useState<string | null>(blocks[0]?.id ?? null);
  const [savedJson, setSavedJson] = useState(() => JSON.stringify(blocks));
  const [failedJson, setFailedJson] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  const baseUpdatedAt = useRef<string | null>(initial.updated_at);

  const [device, setDevice] = useState<Device>("desktop");
  const [panel, setPanel] = useState<Panel>("preview");
  const [open, setOpen] = useState<null | "settings" | "versions" | "history" | "unpublish" | "discard" | "delete">(null);
  const [busy, setBusy] = useState<null | "publish" | "unpublish" | "discard" | "delete">(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);

  const { data: preview, error: previewError } = useQuery({ queryKey: queryKeys.website.preview(), queryFn: fetchPreview });
  const { data: sources } = useQuery({ queryKey: queryKeys.website.sources(), queryFn: fetchSources });
  const { data: forms } = useQuery({ queryKey: queryKeys.website.forms.options(), queryFn: fetchFormOptions });
  const { data: pages } = useQuery({ queryKey: queryKeys.website.pages.options(), queryFn: fetchPageOptions });

  const json = useMemo(() => JSON.stringify(blocks), [blocks]);
  const dirty = json !== savedJson;
  const problems = useMemo(() => {
    const found: Record<string, Problems> = {};
    for (const block of blocks) {
      const p = blockProblems(block);
      if (Object.keys(p).length > 0) found[block.id] = p;
    }
    return found;
  }, [blocks]);
  const problemIds = useMemo(() => new Set(Object.keys(problems)), [problems]);
  const problemCount = problemIds.size;
  const selected = blocks.find((b) => b.id === selectedId) ?? null;

  const { dialog: leaveDialog } = useUnsavedChanges(dirty);

  /** Everything that follows a change to the page on the server. */
  const applyPage = useCallback(
    (next: WebPage) => {
      baseUpdatedAt.current = next.updated_at;
      setPage(next);
      setMedia((m) => ({ ...m, ...(next.media ?? {}) }));
      queryClient.setQueryData(queryKeys.website.pages.detail(next.id), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.pages.all(), refetchType: "inactive" });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      refreshChatter(PAGE_RES_MODEL, next.id);
    },
    [queryClient],
  );

  const save = useCallback(
    async (content: Block[], contentJson: string): Promise<WebPage | null> => {
      setSaveState("saving");
      setSaveError(null);
      try {
        const next = await savePageContent(page.id, content, baseUpdatedAt.current);
        setSavedJson(contentJson);
        setFailedJson(null);
        setSaveState("idle");
        applyPage(next);
        return next;
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          setSaveState("conflict");
          setSaveError(err.message);
        } else {
          setSaveState("error");
          setSaveError(saveMessage(err));
          setFailedJson(contentJson);
        }
        return null;
      }
    },
    [page.id, applyPage],
  );

  // Autosave: a moment after the last change, and never the same refused
  // content twice.
  useEffect(() => {
    if (!canEdit || !dirty || problemCount > 0) return;
    if (saveState === "saving" || saveState === "conflict" || busy !== null) return;
    if (json === failedJson) return;
    const timer = setTimeout(() => void save(blocks, json), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [canEdit, dirty, problemCount, saveState, busy, json, failedJson, blocks, save]);

  // ── Changing the blocks ─────────────────────────────────────────────────────

  const commit = useCallback((next: Block[], key: string | null = null) => {
    const now = Date.now();
    setHistory((h) => pushHistory(h, next, key, now));
  }, []);

  const doUndo = useCallback(() => setHistory((h) => undo(h)), []);
  const doRedo = useCallback(() => setHistory((h) => redo(h)), []);

  useEffect(() => {
    if (!canEdit) return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || isTyping(e.target)) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        e.preventDefault();
        doUndo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        e.preventDefault();
        doRedo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canEdit, doUndo, doRedo]);

  function select(id: string, show: Panel | null = null) {
    setSelectedId(id);
    if (show) setPanel(show);
    // After the list or the form chose it, bring it into view in the preview.
    requestAnimationFrame(() => document.getElementById(`ws-edit-${id}`)?.scrollIntoView?.({ block: "nearest" }));
  }

  function addBlock(type: BlockType) {
    const block = newBlock(type);
    const at = selected ? blocks.findIndex((b) => b.id === selected.id) + 1 : blocks.length;
    commit([...blocks.slice(0, at), block, ...blocks.slice(at)]);
    select(block.id, "form");
  }

  function duplicate(id: string) {
    const at = blocks.findIndex((b) => b.id === id);
    if (at < 0) return;
    const copy = duplicateBlock(blocks[at]);
    commit([...blocks.slice(0, at + 1), copy, ...blocks.slice(at + 1)]);
    select(copy.id);
  }

  function toggleHidden(id: string) {
    commit(blocks.map((b) => (b.id === id ? ({ ...b, section: { ...b.section, hidden: !b.section.hidden } } as Block) : b)));
  }

  function remove(id: string) {
    const at = blocks.findIndex((b) => b.id === id);
    if (at < 0) return;
    const next = blocks.filter((b) => b.id !== id);
    commit(next);
    if (selectedId === id) setSelectedId(next[Math.min(at, next.length - 1)]?.id ?? null);
  }

  // ── Page actions ────────────────────────────────────────────────────────────

  const visibleCount = blocks.filter((b) => !b.section.hidden).length;
  const isPublic = page.status === "published";
  const working = busy !== null || saveState === "saving";

  let publishWhy: string | undefined;
  if (!canPublish) publishWhy = "Only a Website Manager can publish a page.";
  else if (saveState === "conflict") publishWhy = "Reload the page first: someone else has changed it.";
  else if (problemCount > 0) publishWhy = `Fix the ${problemCount === 1 ? "block" : `${problemCount} blocks`} marked with a problem first.`;
  else if (visibleCount === 0) publishWhy = "Add at least one block that visitors can see.";
  else if (isPublic && !page.has_unpublished_changes && !dirty) publishWhy = "Nothing new to publish.";

  async function publish() {
    setBusy("publish");
    setActionError(null);
    try {
      if (dirty) {
        const saved = await save(blocks, json);
        if (!saved) return;
      }
      applyPage(await publishPage(page.id));
      toast(isPublic ? "Changes published" : "Page published");
    } catch (err) {
      setActionError(err);
    } finally {
      setBusy(null);
    }
  }

  async function unpublish() {
    if (!reason.trim()) {
      setReasonError("Reason is required.");
      return;
    }
    setBusy("unpublish");
    setActionError(null);
    try {
      applyPage(await unpublishPage(page.id, reason.trim()));
      setOpen(null);
      toast("Page taken down");
    } catch (err) {
      const field = fieldErrorsFrom(err).reason;
      if (field) setReasonError(field);
      else setActionError(err);
    } finally {
      setBusy(null);
    }
  }

  async function discard() {
    setBusy("discard");
    setActionError(null);
    try {
      const next = await discardPageDraft(page.id);
      toast("Changes discarded");
      refreshChatter(PAGE_RES_MODEL, page.id);
      onReset(next);
    } catch (err) {
      setActionError(err);
      setBusy(null);
    }
  }

  async function removePage() {
    setBusy("delete");
    setActionError(null);
    try {
      await deletePage(page.id);
      queryClient.removeQueries({ queryKey: queryKeys.website.pages.detail(page.id) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.website.pages.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      toast("Page deleted");
      router.push("/website/pages");
    } catch (err) {
      setActionError(err);
      setBusy(null);
    }
  }

  function show(what: typeof open) {
    setActionError(null);
    setReason("");
    setReasonError(null);
    setOpen(what);
  }

  // ── Drawing ─────────────────────────────────────────────────────────────────

  const ctx = useMemo(
    () => (preview ? previewContext(blocks, preview, media, API_BASE, page.path) : null),
    [preview, blocks, media, page.path],
  );
  const firstShown = blocks.findIndex((b) => !b.section.hidden);
  const width = DEVICES.find((d) => d.key === device)?.width ?? null;
  const status = pageStatus(page);

  let saveText = "All changes saved";
  if (!canEdit) saveText = "You can view this page but not change it";
  else if (saveState === "saving") saveText = "Saving…";
  else if (saveState === "conflict") saveText = "Not saved";
  else if (saveState === "error") saveText = "Not saved";
  else if (dirty && problemCount > 0) saveText = "Not saved: fix the marked blocks";
  else if (dirty) saveText = "Unsaved changes";

  const column = (name: Panel) => `${panel === name ? "block" : "hidden"} lg:block`;

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      {/* Header */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-3">
        <Link href="/website/pages" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" aria-hidden="true" />
          Pages
        </Link>
        <h1 className="min-w-0 max-w-full flex-1 truncate text-base font-semibold" title={page.title}>
          {page.title}
        </h1>
        <StatusPill tone={status.tone}>{status.label}</StatusPill>
        <span className="text-xs text-muted-foreground" role="status" aria-live="polite" data-testid="save-status">
          {saveText}
        </span>
        <div className="flex flex-wrap items-center gap-1">
          {canEdit && (
            <>
              <IconButton label="Undo (Ctrl+Z)" disabled={history.past.length === 0} onClick={doUndo}>
                <Undo2 className="size-4" aria-hidden="true" />
              </IconButton>
              <IconButton label="Redo (Ctrl+Shift+Z)" disabled={history.future.length === 0} onClick={doRedo}>
                <Redo2 className="size-4" aria-hidden="true" />
              </IconButton>
            </>
          )}
          <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden="true" />
          {DEVICES.map((d) => (
            <IconButton key={d.key} label={`Preview at ${d.label.toLowerCase()} width`} active={device === d.key} onClick={() => setDevice(d.key)}>
              <d.icon className="size-4" aria-hidden="true" />
            </IconButton>
          ))}
          <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden="true" />
          <IconButton label="Page settings" onClick={() => show("settings")}>
            <Settings2 className="size-4" aria-hidden="true" />
          </IconButton>
          <IconButton label="History" onClick={() => show("history")}>
            <HistoryIcon className="size-4" aria-hidden="true" />
          </IconButton>
          {isPublic && page.public_url && (
            <a
              href={page.public_url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="View on the site (opens in a new tab)"
              title="View on the site"
              className="flex size-8 items-center justify-center rounded-md text-foreground hover:bg-muted"
            >
              <ExternalLink className="size-4" aria-hidden="true" />
            </a>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <GhostButton onClick={() => show("versions")}>Versions ({page.version_count})</GhostButton>
          {canEdit && isPublic && (
            <GhostButton
              disabled={working || (!page.has_unpublished_changes && !dirty)}
              title={!page.has_unpublished_changes && !dirty ? "The draft is the same as the published page." : undefined}
              onClick={() => show("discard")}
            >
              Discard changes
            </GhostButton>
          )}
          {canPublish && isPublic && (
            <GhostButton disabled={working} onClick={() => show("unpublish")}>
              Take down
            </GhostButton>
          )}
          {perms.canDelete && (
            <GhostButton disabled={working} onClick={() => show("delete")}>
              Delete
            </GhostButton>
          )}
          <PrimaryButton disabled={working || publishWhy !== undefined} title={publishWhy} onClick={publish}>
            {busy === "publish" ? "Publishing…" : isPublic ? "Publish changes" : "Publish"}
          </PrimaryButton>
        </div>
      </div>

      {saveState === "conflict" && (
        <div role="alert" className="flex flex-wrap items-center gap-3 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2 text-sm">
          <span className="min-w-0 flex-1">{saveError}</span>
          <GhostButton onClick={onReload}>Reload the page</GhostButton>
        </div>
      )}
      {saveState === "error" && saveError && (
        <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-4 py-2 text-sm text-destructive">
          The draft was not saved. {saveError}
        </div>
      )}
      {actionError != null && open === null && (
        <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-4 py-2 text-sm text-destructive">
          {formErrorFrom(actionError, "That didn't work. Please try again.") ?? Object.values(fieldErrorsFrom(actionError))[0]}
        </div>
      )}

      {/* Small screens show one panel at a time. */}
      <div className="flex border-b border-border lg:hidden" role="tablist" aria-label="Editor panels">
        {(["blocks", "preview", "form"] as Panel[]).map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={panel === name}
            onClick={() => setPanel(name)}
            className={`flex-1 border-b-2 px-3 py-2 text-sm ${panel === name ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground"}`}
          >
            {name === "blocks" ? "Blocks" : name === "preview" ? "Preview" : "Edit block"}
          </button>
        ))}
      </div>

      <div className="grid min-h-0 flex-1 lg:grid-cols-[17rem_minmax(0,1fr)_22rem]">
        <aside className={`${column("blocks")} border-border p-3 lg:sticky lg:top-0 lg:max-h-[calc(100dvh-4rem)] lg:overflow-y-auto lg:border-r`}>
          <BlockListPanel
            blocks={blocks}
            selectedId={selectedId}
            problemIds={problemIds}
            disabled={!canEdit}
            hasSources={(sources ?? []).length > 0}
            onSelect={(id) => select(id, "form")}
            onReorder={(next) => commit(next)}
            onAdd={addBlock}
            onDuplicate={duplicate}
            onToggleHidden={toggleHidden}
            onRemove={remove}
          />
        </aside>

        <div className={`${column("preview")} min-w-0 bg-muted/40 p-3`}>
          {previewError ? (
            <p role="alert" className="p-6 text-sm text-destructive">
              {formErrorFrom(previewError, "Couldn't load the preview.")}
            </p>
          ) : !ctx || !preview ? (
            <p className="p-6 text-sm text-muted-foreground">Loading the preview…</p>
          ) : (
            <div
              className="mx-auto overflow-hidden rounded-md border border-border shadow-sm"
              style={{ maxWidth: width ?? undefined }}
              data-testid="page-preview"
              // Links and menus in the preview go nowhere: a click chooses the block.
              onClickCapture={(e) => {
                if ((e.target as HTMLElement).closest("a")) e.preventDefault();
              }}
            >
              <SiteFrame site={preview.site}>
                <SiteHeader site={preview.site} assetBase={API_BASE} />
                <main>
                  {blocks.length === 0 && (
                    <p className="ws-muted" style={{ padding: "4rem 1.5rem", textAlign: "center" }}>
                      This page is empty. Add a block to start.
                    </p>
                  )}
                  {blocks.map((block, i) => (
                    // A mouse shortcut; the block list is the keyboard way to choose a block.
                    <div
                      key={block.id}
                      id={`ws-edit-${block.id}`}
                      data-selected={block.id === selectedId ? "true" : undefined}
                      onClick={() => {
                        setSelectedId(block.id);
                      }}
                      style={{
                        position: "relative",
                        cursor: "pointer",
                        outline: block.id === selectedId ? "2px solid #2563eb" : problemIds.has(block.id) ? "2px dashed #dc2626" : undefined,
                        outlineOffset: "-2px",
                      }}
                    >
                      <BlockSection block={forPreview(block)} ctx={ctx} first={i === firstShown} />
                    </div>
                  ))}
                </main>
                <SiteFooter site={preview.site} />
              </SiteFrame>
            </div>
          )}
        </div>

        <aside className={`${column("form")} border-border p-4 lg:sticky lg:top-0 lg:max-h-[calc(100dvh-4rem)] lg:overflow-y-auto lg:border-l`}>
          {selected ? (
            <>
              <h2 className="mb-1 text-sm font-semibold">{BLOCK_LABELS[selected.type]}</h2>
              {problems[selected.id] && (
                <p role="alert" className="mb-3 text-[13px] text-destructive">
                  This block has something to fix before the page can be saved.
                </p>
              )}
              <div className="mt-3">
                <BlockForm
                  key={selected.id}
                  block={selected}
                  onChange={(next, key) => commit(blocks.map((b) => (b.id === next.id ? next : b)), key || null)}
                  problems={problems[selected.id] ?? {}}
                  media={media}
                  onMedia={(file) => setMedia((m) => ({ ...m, [file.id]: file }))}
                  pages={pages ?? []}
                  forms={forms ?? []}
                  sources={sources ?? []}
                  disabled={!canEdit}
                />
              </div>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">
              {blocks.length === 0 ? "Add a block to start the page." : "Choose a block to change it."}
            </p>
          )}
        </aside>
      </div>

      {/* Panels and dialogs */}
      <PageSettingsPanel
        key={open === "settings" ? "open" : "closed"}
        open={open === "settings"}
        page={page}
        canEdit={canEdit}
        canPublish={canPublish}
        onSaved={applyPage}
        onClose={() => setOpen(null)}
      />
      <VersionsPanel
        open={open === "versions"}
        page={page}
        preview={preview ?? null}
        canRestore={canEdit && !working}
        dirty={dirty}
        onRestored={onReset}
        onClose={() => setOpen(null)}
      />
      <SlideOver open={open === "history"} onClose={() => setOpen(null)} title="History" width="w-full sm:w-[520px]">
        {open === "history" && <Chatter resModel={PAGE_RES_MODEL} resId={page.id} title="History" startFolded={false} />}
      </SlideOver>

      <Modal open={open === "unpublish"} onClose={() => (busy ? undefined : setOpen(null))} title="Take this page down?">
        <form
          className="space-y-4 px-6 pb-6"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void unpublish();
          }}
        >
          <p className="text-sm text-muted-foreground">
            Visitors will no longer see “{page.title}”. Its content stays here as a draft and it can be published again.
          </p>
          <Field label="Reason" required>
            <ErpTextarea
              rows={3}
              value={reason}
              maxLength={REASON_MAX}
              aria-invalid={reasonError ? true : undefined}
              onChange={(e) => {
                setReason(e.target.value);
                setReasonError(null);
              }}
            />
            {reasonError && <p className="text-[13px] text-destructive">{reasonError}</p>}
          </Field>
          {actionError != null && (
            <p role="alert" className="text-sm text-destructive">
              {formErrorFrom(actionError, "Couldn't take the page down.")}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <GhostButton disabled={busy !== null} onClick={() => setOpen(null)}>
              Cancel
            </GhostButton>
            <PrimaryButton type="submit" disabled={busy !== null}>
              {busy === "unpublish" ? "Working…" : "Take down"}
            </PrimaryButton>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={open === "discard"}
        title="Discard changes?"
        message="The draft goes back to the page as it is published now. Changes made since then are lost."
        confirmLabel="Discard changes"
        destructive
        pending={busy === "discard"}
        error={actionError}
        onConfirm={discard}
        onCancel={() => setOpen(null)}
      />
      <ConfirmDialog
        open={open === "delete"}
        title="Delete this page?"
        message={`“${page.title}” and its earlier versions will be deleted. This can't be undone.`}
        confirmLabel="Delete"
        destructive
        pending={busy === "delete"}
        error={actionError}
        onConfirm={removePage}
        onCancel={() => setOpen(null)}
      />
      {leaveDialog}
    </div>
  );
}

// ── Loading ───────────────────────────────────────────────────────────────────

function Loader({ id }: { id: string }) {
  const queryClient = useQueryClient();
  // Bumped to start the editor again from the server's copy.
  const [epoch, setEpoch] = useState(0);
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: queryKeys.website.pages.detail(id),
    queryFn: () => fetchPage(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
    // The editor holds its own copy; a refetch behind it would change nothing.
    refetchOnWindowFocus: false,
  });
  const [reloading, setReloading] = useState(false);

  if (error && isNotFound(error)) return <RecordNotFound listHref="/website/pages" listLabel="Pages" what="page" />;
  if (error && !data) {
    return (
      <div role="alert" className="m-6 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the page.")}
      </div>
    );
  }
  if (!data || (reloading && isFetching)) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;

  return (
    <Editor
      key={`${data.id}:${epoch}`}
      initial={data}
      onReset={(page) => {
        queryClient.setQueryData(queryKeys.website.pages.detail(page.id), page);
        queryClient.invalidateQueries({ queryKey: queryKeys.website.pages.all(), refetchType: "inactive" });
        queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
        setEpoch((n) => n + 1);
      }}
      onReload={async () => {
        setReloading(true);
        await refetch();
        setReloading(false);
        setEpoch((n) => n + 1);
      }}
    />
  );
}

export function PageEditor() {
  const { id } = useParams<{ id: string }>();
  return <WebsiteGate>{() => <Loader id={id} />}</WebsiteGate>;
}
