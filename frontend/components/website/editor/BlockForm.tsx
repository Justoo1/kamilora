"use client";

/**
 * The form for one block: its own fields, then how it sits on the page
 * (background, width, spacing, anchor, hidden). Every block is edited through
 * fields like these; there is no raw view of a block.
 *
 * Each change is reported with a key ("<block id>:<field>") so the editor can
 * keep a run of typing in one field as a single undo step.
 */

import { useId, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Copy, Plus, Trash2 } from "lucide-react";

import { AiDraftButton } from "@/components/shared/AiDraftButton";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { CheckField, ErpInput, ErpSelect, ErpTextarea, Field, GhostButton } from "@/components/erp";
import { MediaField } from "@/components/website/MediaPicker";
import { plainTextToRichText, richTextToPlain } from "@/lib/rich-text";
import type { BlockSourceOption, FormOption, PageOption } from "@/lib/website";
import {
  BLOCK_LIMITS as L,
  type Block,
  type BlockLink,
  type BlockSection,
  type MediaFile,
} from "@/lib/website-blocks";

import type { Problems } from "./problems";

export interface BlockFormProps {
  block: Block;
  onChange: (next: Block, key: string) => void;
  problems: Problems;
  /** Files the page already points at, by id. */
  media: Record<string, MediaFile>;
  /** A file was chosen: remember it so the preview can draw it. */
  onMedia: (file: MediaFile) => void;
  pages: PageOption[];
  forms: FormOption[];
  sources: BlockSourceOption[];
  disabled: boolean;
}

// ── Field helpers ─────────────────────────────────────────────────────────────

function Err({ children }: { children?: string }) {
  return children ? <p className="text-[13px] text-destructive">{children}</p> : null;
}

function Txt({
  label,
  value,
  onChange,
  max,
  required,
  error,
  multiline,
  help,
  placeholder,
  disabled,
  draft,
}: {
  label: string;
  value: string | null;
  onChange: (value: string | null) => void;
  max: number;
  required?: boolean;
  error?: string;
  multiline?: boolean;
  help?: ReactNode;
  placeholder?: string;
  disabled?: boolean;
  /** Offer "Draft with AI" for this field. */
  draft?: boolean;
}) {
  const common = {
    value: value ?? "",
    maxLength: max,
    placeholder,
    disabled,
    "aria-invalid": error ? (true as const) : undefined,
  };
  return (
    <Field label={label} required={required} help={help}>
      {multiline ? (
        <ErpTextarea {...common} rows={3} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)} />
      ) : (
        <ErpInput {...common} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)} />
      )}
      {draft && !disabled && (
        <div>
          <AiDraftButton fieldLabel={label} currentText={value ?? ""} maxWords={Math.floor(max / 7)} onInsert={(text) => onChange(text.slice(0, max))} />
        </div>
      )}
      <Err>{error}</Err>
    </Field>
  );
}

function Rich({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (html: string) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] leading-tight text-foreground">{label}</span>
        {!disabled && (
          <AiDraftButton fieldLabel={label} currentText={richTextToPlain(value)} onInsert={(text) => onChange(plainTextToRichText(text))} />
        )}
      </div>
      <RichTextEditor value={value} onChange={onChange} disabled={disabled} ariaLabel={label} minHeightClass="min-h-[8rem]" maxHeightClass="max-h-80" />
    </div>
  );
}

function Pick<T extends string | number>({
  label,
  value,
  options,
  onChange,
  disabled,
  help,
  error,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  disabled?: boolean;
  help?: ReactNode;
  error?: string;
}) {
  return (
    <Field label={label} help={help}>
      <ErpSelect
        value={String(value)}
        disabled={disabled}
        onChange={(e) => {
          const picked = options.find((o) => String(o.value) === e.target.value);
          if (picked) onChange(picked.value);
        }}
      >
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>
            {o.label}
          </option>
        ))}
      </ErpSelect>
      <Err>{error}</Err>
    </Field>
  );
}

function Num({
  label,
  value,
  onChange,
  min,
  max,
  error,
  disabled,
  help,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min: number;
  max: number;
  error?: string;
  disabled?: boolean;
  help?: ReactNode;
}) {
  return (
    <Field label={label} help={help}>
      <ErpInput
        type="number"
        step="any"
        min={min}
        max={max}
        disabled={disabled}
        value={Number.isFinite(value) ? value : ""}
        aria-invalid={error ? true : undefined}
        onChange={(e) => onChange(e.target.value === "" ? Number.NaN : Number(e.target.value))}
      />
      <Err>{error}</Err>
    </Field>
  );
}

/** A page of this site, a place on the page (#name) or a full address. */
function Href({
  label,
  value,
  onChange,
  pages,
  error,
  disabled,
  required,
}: {
  label: string;
  value: string | null;
  onChange: (value: string | null) => void;
  pages: PageOption[];
  error?: string;
  disabled?: boolean;
  required?: boolean;
}) {
  const listId = useId();
  return (
    <Field label={label} required={required} help="Pick a page, or type an address: /about, #fees, https://…, mailto: or tel:.">
      <ErpInput
        value={value ?? ""}
        list={listId}
        maxLength={L.href}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
      />
      <datalist id={listId}>
        {pages.map((p) => (
          <option key={p.id} value={p.path}>
            {p.is_public ? p.title : `${p.title} (not public yet)`}
          </option>
        ))}
        <option value="/news">News</option>
        <option value="/events">Events</option>
      </datalist>
      <Err>{error}</Err>
    </Field>
  );
}

function LinkEdit({
  title,
  value,
  onChange,
  pages,
  problems,
  path,
  disabled,
}: {
  title: string;
  value: BlockLink | null;
  onChange: (value: BlockLink | null) => void;
  pages: PageOption[];
  problems: Problems;
  path: string;
  disabled?: boolean;
}) {
  const set = (patch: Partial<BlockLink>) => {
    const next = { label: value?.label ?? "", href: value?.href ?? "", ...patch };
    // Both blank is "no button", not a broken one.
    onChange(next.label === "" && next.href === "" ? null : next);
  };
  return (
    <fieldset className="space-y-3 rounded-md border border-border p-3" disabled={disabled}>
      <legend className="px-1 text-xs font-medium text-muted-foreground">{title}</legend>
      <Field label="Words on the button">
        <ErpInput
          value={value?.label ?? ""}
          maxLength={L.linkLabel}
          aria-invalid={problems[`${path}.label`] ? true : undefined}
          onChange={(e) => set({ label: e.target.value })}
        />
        <Err>{problems[`${path}.label`]}</Err>
      </Field>
      <Href label="Where it goes" value={value?.href ?? null} onChange={(href) => set({ href: href ?? "" })} pages={pages} error={problems[`${path}.href`]} />
    </fieldset>
  );
}

function Pic({
  label,
  id,
  onChange,
  media,
  onMedia,
  kind = "image",
  error,
  disabled,
}: {
  label: string;
  id: string | null;
  /** The chosen file comes along, since `media` only has it after the next draw. */
  onChange: (id: string | null, file?: MediaFile) => void;
  media: Record<string, MediaFile>;
  onMedia: (file: MediaFile) => void;
  kind?: "image" | "document";
  error?: string;
  disabled?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[13px] leading-tight text-foreground">{label}</span>
      <MediaField
        file={id ? media[id] : null}
        kind={kind}
        disabled={disabled}
        onChange={(file) => {
          if (file) onMedia(file);
          onChange(file ? file.id : null, file ?? undefined);
        }}
      />
      {id && !media[id] && <p className="text-[13px] text-amber-700 dark:text-amber-400">This file is no longer in the media library. Choose another.</p>}
      <Err>{error}</Err>
    </div>
  );
}

/** A list of items inside a block: add, remove, duplicate, reorder, each
 *  folded to one line until opened. */
function Items<T>({
  label,
  items,
  onChange,
  max,
  make,
  titleOf,
  addLabel,
  render,
  problems,
  disabled,
}: {
  label: string;
  items: T[];
  onChange: (items: T[], key: string) => void;
  max: number;
  make: () => T;
  titleOf: (item: T, index: number) => string;
  addLabel: string;
  render: (item: T, set: (patch: Partial<T>, field: string) => void, index: number) => ReactNode;
  problems: Problems;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const move = (from: number, to: number) => {
    const next = [...items];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    onChange(next, "");
    setOpen(open === from ? to : open);
  };
  const full = items.length >= max;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-[13px] font-medium text-foreground">
          {label} <span className="font-normal text-muted-foreground">({items.length} of up to {max})</span>
        </span>
      </div>
      {items.length === 0 && <p className="text-[13px] text-muted-foreground">Nothing here yet.</p>}
      <ul className="space-y-2">
        {items.map((item, i) => {
          const bad = Object.keys(problems).some((k) => k.startsWith(`items.${i}.`));
          const isOpen = open === i;
          return (
            <li key={i} className={`rounded-md border ${bad ? "border-destructive/50" : "border-border"}`}>
              <div className="flex items-center gap-1 px-2 py-1.5">
                <button
                  type="button"
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-[13px]"
                  aria-expanded={isOpen}
                  onClick={() => setOpen(isOpen ? null : i)}
                >
                  {isOpen ? <ChevronDown className="size-3.5 shrink-0" aria-hidden="true" /> : <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />}
                  <span className="truncate" title={titleOf(item, i)}>
                    {titleOf(item, i)}
                  </span>
                  {bad && <span className="shrink-0 text-xs text-destructive">needs attention</span>}
                </button>
                {!disabled && (
                  <>
                    <IconBtn label="Move up" disabled={i === 0} onClick={() => move(i, i - 1)}>
                      <ArrowUp className="size-3.5" />
                    </IconBtn>
                    <IconBtn label="Move down" disabled={i === items.length - 1} onClick={() => move(i, i + 1)}>
                      <ArrowDown className="size-3.5" />
                    </IconBtn>
                    <IconBtn
                      label="Duplicate"
                      disabled={full}
                      onClick={() => onChange([...items.slice(0, i + 1), structuredClone(item), ...items.slice(i + 1)], "")}
                    >
                      <Copy className="size-3.5" />
                    </IconBtn>
                    <IconBtn
                      label="Remove"
                      onClick={() => {
                        onChange(items.filter((_, j) => j !== i), "");
                        setOpen(null);
                      }}
                    >
                      <Trash2 className="size-3.5" />
                    </IconBtn>
                  </>
                )}
              </div>
              {isOpen && (
                <div className="space-y-3 border-t border-border p-3">
                  {render(
                    item,
                    (patch, field) => onChange(items.map((it, j) => (j === i ? { ...it, ...patch } : it)), `items.${i}.${field}`),
                    i,
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {!disabled && (
        <GhostButton
          disabled={full}
          title={full ? `A block can hold up to ${max}.` : undefined}
          onClick={() => {
            onChange([...items, make()], "");
            setOpen(items.length);
          }}
        >
          <Plus className="size-3.5" aria-hidden="true" />
          {addLabel}
        </GhostButton>
      )}
    </div>
  );
}

function IconBtn({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="flex size-6 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
    >
      {children}
    </button>
  );
}

const COLUMN_OPTIONS = [2, 3, 4].map((n) => ({ value: n, label: `${n} across` }));
const COUNT_OPTIONS = Array.from({ length: 12 }, (_, i) => ({ value: i + 1, label: String(i + 1) }));
const ZOOM_OPTIONS = Array.from({ length: 16 }, (_, i) => ({
  value: i + 3,
  label: i + 3 <= 6 ? `${i + 3} (country)` : i + 3 <= 11 ? `${i + 3} (city)` : i + 3 <= 15 ? `${i + 3} (streets)` : `${i + 3} (buildings)`,
}));

// ── The form ──────────────────────────────────────────────────────────────────

export function BlockForm(props: BlockFormProps) {
  const { block, onChange, problems, media, onMedia, pages, forms, sources, disabled } = props;
  // `patch` is typed loosely on purpose: each case below only sets fields of
  // the block kind it has just narrowed to.
  const set = (patch: Record<string, unknown>, field: string) => onChange({ ...block, ...patch } as Block, `${block.id}:${field}`);
  const setItems = <T,>(items: T[], key: string) => onChange({ ...block, items } as unknown as Block, key ? `${block.id}:${key}` : "");
  const pic = { media, onMedia, disabled };

  return (
    <div className="space-y-5">
      <div className="space-y-4">{fields()}</div>
      {block.type !== "spacer" && <SectionForm section={block.section} onChange={(section, field) => set({ section }, `section.${field}`)} problems={problems} {...pic} />}
      {block.type === "spacer" && (
        <CheckField
          label="Hide from visitors"
          help="Kept in the page, but not shown on the site."
          checked={block.section.hidden}
          disabled={disabled}
          onChange={(hidden) => set({ section: { ...block.section, hidden } }, "section.hidden")}
        />
      )}
    </div>
  );

  function fields(): ReactNode {
    switch (block.type) {
      case "hero":
        return (
          <>
            <Txt label="Small line above" value={block.eyebrow} max={L.eyebrow} disabled={disabled} onChange={(eyebrow) => set({ eyebrow }, "eyebrow")} />
            <Txt label="Heading" required value={block.heading} max={L.heading} error={problems.heading} disabled={disabled} onChange={(heading) => set({ heading: heading ?? "" }, "heading")} />
            <Txt label="Text" multiline draft value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <Pick
              label="Layout"
              value={block.layout}
              disabled={disabled}
              options={[
                { value: "centre", label: "Centred, over the picture" },
                { value: "left", label: "Left, over the picture" },
                { value: "split", label: "Text beside the picture" },
              ]}
              onChange={(layout) => set({ layout }, "layout")}
            />
            <Pic label="Picture" id={block.media_id} onChange={(media_id) => set({ media_id }, "media_id")} {...pic} />
            <LinkEdit title="First button" value={block.primary} path="primary" pages={pages} problems={problems} disabled={disabled} onChange={(primary) => set({ primary }, "primary")} />
            <LinkEdit title="Second button" value={block.secondary} path="secondary" pages={pages} problems={problems} disabled={disabled} onChange={(secondary) => set({ secondary }, "secondary")} />
          </>
        );

      case "rich_text":
        return <Rich label="Text" value={block.html} disabled={disabled} onChange={(html) => set({ html }, "html")} />;

      case "image":
        return (
          <>
            <Pic label="Picture" id={block.media_id} onChange={(media_id) => set({ media_id }, "media_id")} {...pic} />
            <Txt label="Caption" value={block.caption} max={L.caption} disabled={disabled} onChange={(caption) => set({ caption }, "caption")} />
            <Pick
              label="Size"
              value={block.size}
              disabled={disabled}
              options={[
                { value: "medium", label: "Medium" },
                { value: "large", label: "Large" },
                { value: "full", label: "Full width" },
              ]}
              onChange={(size) => set({ size }, "size")}
            />
            <Href label="Link (optional)" value={block.href} pages={pages} error={problems.href} disabled={disabled} onChange={(href) => set({ href }, "href")} />
          </>
        );

      case "image_text":
        return (
          <>
            <Pic label="Picture" id={block.media_id} onChange={(media_id) => set({ media_id }, "media_id")} {...pic} />
            <Pick
              label="Picture on the"
              value={block.image_side}
              disabled={disabled}
              options={[
                { value: "left", label: "Left" },
                { value: "right", label: "Right" },
              ]}
              onChange={(image_side) => set({ image_side }, "image_side")}
            />
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Rich label="Text" value={block.html} disabled={disabled} onChange={(html) => set({ html }, "html")} />
            <LinkEdit title="Button" value={block.button} path="button" pages={pages} problems={problems} disabled={disabled} onChange={(button) => set({ button }, "button")} />
          </>
        );

      case "gallery":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Pick label="Photographs per row" value={block.columns} options={COLUMN_OPTIONS} disabled={disabled} onChange={(columns) => set({ columns }, "columns")} />
            <Items
              label="Photographs"
              items={block.items}
              max={L.galleryItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a photograph"
              make={() => ({ media_id: "", caption: null })}
              titleOf={(item, i) => item.caption ?? media[item.media_id]?.file_name ?? `Photograph ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Pic label="Picture" id={item.media_id || null} error={problems[`items.${i}.media_id`]} onChange={(id) => setItem({ media_id: id ?? "" }, "media_id")} {...pic} />
                  <Txt label="Caption" value={item.caption} max={L.galleryCaption} disabled={disabled} onChange={(caption) => setItem({ caption }, "caption")} />
                </>
              )}
            />
          </>
        );

      case "facts":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Items
              label="Facts"
              items={block.items}
              max={L.factItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a fact"
              make={() => ({ value: "", label: "" })}
              titleOf={(item, i) => (item.value || item.label ? `${item.value} ${item.label}`.trim() : `Fact ${i + 1}`)}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Txt label="Value" required value={item.value} max={L.factValue} placeholder="1,200" error={problems[`items.${i}.value`]} disabled={disabled} onChange={(value) => setItem({ value: value ?? "" }, "value")} />
                  <Txt label="What it counts" required value={item.label} max={L.factLabel} placeholder="Students" error={problems[`items.${i}.label`]} disabled={disabled} onChange={(label) => setItem({ label: label ?? "" }, "label")} />
                </>
              )}
            />
          </>
        );

      case "cards":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <Pick label="Cards per row" value={block.columns} options={COLUMN_OPTIONS} disabled={disabled} onChange={(columns) => set({ columns }, "columns")} />
            <Items
              label="Cards"
              items={block.items}
              max={L.cardItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a card"
              make={() => ({ title: "", text: null, media_id: null, href: null })}
              titleOf={(item, i) => item.title || `Card ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Txt label="Title" required value={item.title} max={L.cardTitle} error={problems[`items.${i}.title`]} disabled={disabled} onChange={(title) => setItem({ title: title ?? "" }, "title")} />
                  <Txt label="Text" multiline draft value={item.text} max={L.cardText} disabled={disabled} onChange={(text) => setItem({ text }, "text")} />
                  <Pic label="Picture" id={item.media_id} onChange={(media_id) => setItem({ media_id }, "media_id")} {...pic} />
                  <Href label="Link (optional)" value={item.href} pages={pages} error={problems[`items.${i}.href`]} disabled={disabled} onChange={(href) => setItem({ href }, "href")} />
                </>
              )}
            />
          </>
        );

      case "staff":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <Items
              label="People"
              items={block.items}
              max={L.staffItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a person"
              make={() => ({ name: "", role: null, bio: null, media_id: null })}
              titleOf={(item, i) => item.name || `Person ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Txt label="Name" required value={item.name} max={L.personName} error={problems[`items.${i}.name`]} disabled={disabled} onChange={(name) => setItem({ name: name ?? "" }, "name")} />
                  <Txt label="Role" value={item.role} max={L.personName} disabled={disabled} onChange={(role) => setItem({ role }, "role")} />
                  <Txt label="About them" multiline value={item.bio} max={L.bio} disabled={disabled} onChange={(bio) => setItem({ bio }, "bio")} />
                  <Pic label="Photo" id={item.media_id} onChange={(media_id) => setItem({ media_id }, "media_id")} {...pic} />
                </>
              )}
            />
          </>
        );

      case "testimonials":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Items
              label="Testimonials"
              items={block.items}
              max={L.testimonialItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a testimonial"
              make={() => ({ quote: "", name: "", role: null, media_id: null })}
              titleOf={(item, i) => item.name || `Testimonial ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Txt label="What they said" required multiline value={item.quote} max={L.quote} error={problems[`items.${i}.quote`]} disabled={disabled} onChange={(quote) => setItem({ quote: quote ?? "" }, "quote")} />
                  <Txt label="Name" required value={item.name} max={L.personName} error={problems[`items.${i}.name`]} disabled={disabled} onChange={(name) => setItem({ name: name ?? "" }, "name")} />
                  <Txt label="Who they are" value={item.role} max={L.personName} placeholder="Parent of a Year 5 pupil" disabled={disabled} onChange={(role) => setItem({ role }, "role")} />
                  <Pic label="Photo" id={item.media_id} onChange={(media_id) => setItem({ media_id }, "media_id")} {...pic} />
                </>
              )}
            />
          </>
        );

      case "faq":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Items
              label="Questions"
              items={block.items}
              max={L.faqItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a question"
              make={() => ({ question: "", answer_html: "" })}
              titleOf={(item, i) => item.question || `Question ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Txt label="Question" required value={item.question} max={L.question} error={problems[`items.${i}.question`]} disabled={disabled} onChange={(question) => setItem({ question: question ?? "" }, "question")} />
                  <Rich label="Answer" value={item.answer_html} disabled={disabled} onChange={(answer_html) => setItem({ answer_html }, "answer_html")} />
                </>
              )}
            />
          </>
        );

      case "cta":
        return (
          <>
            <Txt label="Heading" required value={block.heading} max={L.heading} error={problems.heading} disabled={disabled} onChange={(heading) => set({ heading: heading ?? "" }, "heading")} />
            <Txt label="Text" multiline draft value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <LinkEdit title="First button" value={block.primary} path="primary" pages={pages} problems={problems} disabled={disabled} onChange={(primary) => set({ primary }, "primary")} />
            <LinkEdit title="Second button" value={block.secondary} path="secondary" pages={pages} problems={problems} disabled={disabled} onChange={(secondary) => set({ secondary }, "secondary")} />
          </>
        );

      case "contact":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <p className="text-[13px] text-muted-foreground">The details themselves are typed once, in Website, Site settings, and every page that shows them stays in step.</p>
            <CheckField label="Address" checked={block.show_address} disabled={disabled} onChange={(show_address) => set({ show_address }, "show_address")} />
            <CheckField label="Phone" checked={block.show_phone} disabled={disabled} onChange={(show_phone) => set({ show_phone }, "show_phone")} />
            <CheckField label="Email" checked={block.show_email} disabled={disabled} onChange={(show_email) => set({ show_email }, "show_email")} />
            <CheckField label="Opening hours" checked={block.show_hours} disabled={disabled} onChange={(show_hours) => set({ show_hours }, "show_hours")} />
            <CheckField label="Social links" checked={block.show_social} disabled={disabled} onChange={(show_social) => set({ show_social }, "show_social")} />
          </>
        );

      case "map":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Name of the place" value={block.label} max={L.mapLabel} help="Shown under the map and read out by screen readers." disabled={disabled} onChange={(label) => set({ label }, "label")} />
            <Num label="Latitude" value={block.latitude} min={-90} max={90} error={problems.latitude} disabled={disabled} help="North is positive. Find it by right-clicking the place on a map site." onChange={(latitude) => set({ latitude }, "latitude")} />
            <Num label="Longitude" value={block.longitude} min={-180} max={180} error={problems.longitude} disabled={disabled} help="East is positive." onChange={(longitude) => set({ longitude }, "longitude")} />
            <Pick label="How close" value={block.zoom} options={ZOOM_OPTIONS} error={problems.zoom} disabled={disabled} onChange={(zoom) => set({ zoom }, "zoom")} />
          </>
        );

      case "video":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt
              label="Video address"
              required
              value={block.url}
              max={L.href}
              placeholder="https://www.youtube.com/watch?v=…"
              help="A YouTube or Vimeo link. Other sites can't be shown."
              error={problems.url}
              disabled={disabled}
              onChange={(url) => set({ url: url ?? "" }, "url")}
            />
            <Txt label="Caption" value={block.caption} max={L.caption} disabled={disabled} onChange={(caption) => set({ caption }, "caption")} />
          </>
        );

      case "downloads":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <Items
              label="Documents"
              items={block.items}
              max={L.downloadItems}
              problems={problems}
              disabled={disabled}
              addLabel="Add a document"
              make={() => ({ media_id: "", title: "", text: null })}
              titleOf={(item, i) => item.title || `Document ${i + 1}`}
              onChange={setItems}
              render={(item, setItem, i) => (
                <>
                  <Pic
                    label="File"
                    kind="document"
                    id={item.media_id || null}
                    error={problems[`items.${i}.media_id`]}
                    onChange={(id, file) => {
                      // A new document's name is a fair first title.
                      const title = item.title || (file ? file.file_name.replace(/\.[a-z0-9]+$/i, "").slice(0, L.downloadTitle) : "");
                      setItem({ media_id: id ?? "", title }, "media_id");
                    }}
                    {...pic}
                  />
                  <Txt label="Title" required value={item.title} max={L.downloadTitle} error={problems[`items.${i}.title`]} disabled={disabled} onChange={(title) => setItem({ title: title ?? "" }, "title")} />
                  <Txt label="Note" value={item.text} max={L.downloadText} disabled={disabled} onChange={(text) => setItem({ text }, "text")} />
                </>
              )}
            />
          </>
        );

      case "form":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
            <Field label="Form" help="Forms are made in Website, Forms. A form that is switched off is not shown.">
              <SearchableSelect
                value={block.form_id ?? ""}
                disabled={disabled}
                onChange={(form_id) => set({ form_id: form_id || null }, "form_id")}
                options={[{ value: "", label: "—" }, ...forms.map((f) => ({ value: f.id, label: f.is_active ? f.name : `${f.name} (switched off)` }))]}
                placeholder="Choose a form"
                searchPlaceholder="Search forms…"
              />
            </Field>
          </>
        );

      case "news":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Pick
              label="Show"
              value={block.kind}
              disabled={disabled}
              options={[
                { value: "all", label: "News and announcements" },
                { value: "news", label: "News only" },
                { value: "announcement", label: "Announcements only" },
              ]}
              onChange={(kind) => set({ kind }, "kind")}
            />
            <Pick label="How many" value={block.count} options={COUNT_OPTIONS} error={problems.count} disabled={disabled} onChange={(count) => set({ count }, "count")} />
            <CheckField label="Link to all news" checked={block.show_all_link} disabled={disabled} onChange={(show_all_link) => set({ show_all_link }, "show_all_link")} />
            <p className="text-[13px] text-muted-foreground">Always the most recent published posts. With none published, visitors don&apos;t see this block.</p>
          </>
        );

      case "events":
        return (
          <>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Pick label="How many" value={block.count} options={COUNT_OPTIONS} error={problems.count} disabled={disabled} onChange={(count) => set({ count }, "count")} />
            <CheckField label="Link to all events" checked={block.show_all_link} disabled={disabled} onChange={(show_all_link) => set({ show_all_link }, "show_all_link")} />
            <p className="text-[13px] text-muted-foreground">Always the next events still to come. With none, visitors don&apos;t see this block.</p>
          </>
        );

      case "source": {
        const known = sources.some((s) => s.key === block.source);
        const chosen = sources.find((s) => s.key === block.source);
        return (
          <>
            <Field label="What to show" required help={chosen?.description ?? "Content another app keeps up to date, so it is never typed twice."}>
              <SearchableSelect
                value={block.source}
                disabled={disabled}
                onChange={(source) => set({ source }, "source")}
                options={[
                  ...sources.map((s) => ({ value: s.key, label: s.label })),
                  ...(block.source && !known ? [{ value: block.source, label: "No longer available" }] : []),
                ]}
                placeholder="Choose"
                searchPlaceholder="Search…"
              />
              <Err>{problems.source}</Err>
              {sources.length === 0 && <p className="text-[13px] text-muted-foreground">None of your apps offers content for the website yet.</p>}
            </Field>
            <Txt label="Heading" value={block.heading} max={L.heading} disabled={disabled} onChange={(heading) => set({ heading }, "heading")} />
            <Txt label="Text" multiline value={block.text} max={L.text} disabled={disabled} onChange={(text) => set({ text }, "text")} />
          </>
        );
      }

      case "spacer":
        return (
          <>
            <Pick
              label="Height"
              value={block.size}
              disabled={disabled}
              options={[
                { value: "small", label: "Small" },
                { value: "medium", label: "Medium" },
                { value: "large", label: "Large" },
              ]}
              onChange={(size) => set({ size }, "size")}
            />
            <CheckField label="Draw a line across" checked={block.line} disabled={disabled} onChange={(line) => set({ line }, "line")} />
          </>
        );
    }
  }
}

// ── How the block sits on the page ────────────────────────────────────────────

function SectionForm({
  section,
  onChange,
  problems,
  media,
  onMedia,
  disabled,
}: {
  section: BlockSection;
  onChange: (section: BlockSection, field: string) => void;
  problems: Problems;
  media: Record<string, MediaFile>;
  onMedia: (file: MediaFile) => void;
  disabled: boolean;
}) {
  const set = (patch: Partial<BlockSection>, field: string) => onChange({ ...section, ...patch }, field);
  return (
    <fieldset className="space-y-4 border-t border-border pt-4">
      <legend className="sr-only">How this block sits on the page</legend>
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">On the page</p>
      <Pick
        label="Background"
        value={section.background}
        disabled={disabled}
        options={[
          { value: "none", label: "The page's own" },
          { value: "tint", label: "A light wash of your colour" },
          { value: "brand", label: "Your main colour" },
          { value: "dark", label: "Dark" },
          { value: "image", label: "A picture" },
        ]}
        onChange={(background) => set({ background, background_media_id: background === "image" ? section.background_media_id : null }, "background")}
      />
      {section.background === "image" && (
        <Pic
          label="Background picture"
          id={section.background_media_id}
          error={problems["section.background_media_id"]}
          onChange={(background_media_id) => set({ background_media_id }, "background_media_id")}
          media={media}
          onMedia={onMedia}
          disabled={disabled}
        />
      )}
      <div className="grid grid-cols-2 gap-3">
        <Pick
          label="Width"
          value={section.width}
          disabled={disabled}
          options={[
            { value: "narrow", label: "Narrow" },
            { value: "normal", label: "Normal" },
            { value: "wide", label: "Wide" },
          ]}
          onChange={(width) => set({ width }, "width")}
        />
        <Pick
          label="Room above and below"
          value={section.spacing}
          disabled={disabled}
          options={[
            { value: "small", label: "Small" },
            { value: "normal", label: "Normal" },
            { value: "large", label: "Large" },
          ]}
          onChange={(spacing) => set({ spacing }, "spacing")}
        />
      </div>
      <Txt
        label="Anchor"
        value={section.anchor}
        max={L.anchor}
        placeholder="fees"
        help={section.anchor ? `A link to #${section.anchor} jumps here.` : "A name a link can jump to, such as fees for #fees."}
        error={problems["section.anchor"]}
        disabled={disabled}
        onChange={(anchor) => set({ anchor: anchor ? anchor.toLowerCase() : null }, "anchor")}
      />
      <CheckField
        label="Hide from visitors"
        help="Kept in the page, but not shown on the site."
        checked={section.hidden}
        disabled={disabled}
        onChange={(hidden) => set({ hidden }, "hidden")}
      />
    </fieldset>
  );
}
