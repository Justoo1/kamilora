"use client";

/**
 * The questions of a form, in the order visitors meet them. A question is
 * moved by dragging its handle (mouse, touch, or the keyboard: Space to pick
 * it up, the arrow keys to move, Space to put it down) or with its own up
 * and down buttons.
 */

import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, Copy, GripVertical, Plus, Trash2, X } from "lucide-react";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, GhostButton } from "@/components/erp";
import type { FieldErrors } from "@/lib/api-errors";
import { FIELD_TYPES, FIELD_TYPE_LABELS, WEB_LIMITS, type FieldType } from "@/lib/website";

import {
  duplicateQuestion,
  move,
  newOption,
  newQuestion,
  questionKey,
  takesPlaceholder,
  withType,
  type QuestionDraft,
} from "./form-model";

const TYPE_OPTIONS = FIELD_TYPES.map((value) => ({ value, label: FIELD_TYPE_LABELS[value] }));

const iconButton =
  "flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40 disabled:hover:bg-transparent";

function FieldError({ id, message }: { id?: string; message?: string }) {
  return message ? (
    <p id={id} className="mt-1 text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

function OptionsEditor({
  question,
  name,
  disabled,
  error,
  onChange,
}: {
  question: QuestionDraft;
  name: string;
  disabled: boolean;
  error?: string;
  onChange: (options: QuestionDraft["options"]) => void;
}) {
  const options = question.options;
  const full = options.length >= WEB_LIMITS.options;
  return (
    <fieldset className="sm:col-span-2">
      <legend className="mb-1.5 text-[13px] text-foreground">
        Options<span className="ml-0.5 text-destructive">*</span>
      </legend>
      <ul className="space-y-1.5">
        {options.map((option, i) => (
          <li key={option.uid} className="flex items-center gap-1">
            <ErpInput
              aria-label={`${name}: option ${i + 1}`}
              value={option.text}
              maxLength={WEB_LIMITS.option}
              disabled={disabled}
              aria-invalid={error ? true : undefined}
              onChange={(e) =>
                onChange(options.map((o) => (o.uid === option.uid ? { ...o, text: e.target.value } : o)))
              }
            />
            {!disabled && (
              <>
                <button
                  type="button"
                  className={iconButton}
                  aria-label={`${name}: move option ${i + 1} up`}
                  title={i === 0 ? "Already first" : "Move up"}
                  disabled={i === 0}
                  onClick={() => onChange(move(options, i, i - 1))}
                >
                  <ArrowUp className="size-3.5" />
                </button>
                <button
                  type="button"
                  className={iconButton}
                  aria-label={`${name}: move option ${i + 1} down`}
                  title={i === options.length - 1 ? "Already last" : "Move down"}
                  disabled={i === options.length - 1}
                  onClick={() => onChange(move(options, i, i + 1))}
                >
                  <ArrowDown className="size-3.5" />
                </button>
                <button
                  type="button"
                  className={iconButton}
                  aria-label={`${name}: remove option ${i + 1}`}
                  title="Remove option"
                  onClick={() => onChange(options.filter((o) => o.uid !== option.uid))}
                >
                  <X className="size-3.5" />
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      <FieldError message={error} />
      {!disabled && (
        <div className="mt-2">
          <GhostButton
            onClick={() => onChange([...options, newOption()])}
            disabled={full}
            title={full ? `A choice can have at most ${WEB_LIMITS.options} options` : undefined}
          >
            <Plus className="size-3.5" aria-hidden="true" />
            Add option
          </GhostButton>
        </div>
      )}
    </fieldset>
  );
}

function QuestionCard({
  question,
  index,
  count,
  disabled,
  canAdd,
  errors,
  onChange,
  onMove,
  onDuplicate,
  onRemove,
}: {
  question: QuestionDraft;
  index: number;
  count: number;
  disabled: boolean;
  canAdd: boolean;
  errors: FieldErrors;
  onChange: (next: QuestionDraft, cleared: string[]) => void;
  onMove: (to: number) => void;
  onDuplicate: () => void;
  onRemove: () => void;
}) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: question.uid,
    disabled,
  });
  const name = question.label.trim() || `Question ${index + 1}`;
  const id = `question-${question.uid}`;
  const labelError = errors[questionKey(question.uid, "label")];
  const isTick = question.type === "checkbox" || question.type === "consent";

  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={
        "rounded-lg border border-border bg-card p-3 " + (isDragging ? "relative z-10 shadow-lg" : "")
      }
      aria-label={name}
    >
      <div className="flex items-center gap-1">
        {!disabled && (
          <button
            type="button"
            ref={setActivatorNodeRef}
            {...attributes}
            {...listeners}
            className={`${iconButton} cursor-grab touch-none`}
            aria-label={`Drag to move ${name}`}
            title="Drag to move"
          >
            <GripVertical className="size-4" />
          </button>
        )}
        <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={name}>
          Question {index + 1} of {count}
        </span>
        {!disabled && (
          <>
            <button
              type="button"
              className={iconButton}
              aria-label={`Move ${name} up`}
              title={index === 0 ? "Already first" : "Move up"}
              disabled={index === 0}
              onClick={() => onMove(index - 1)}
            >
              <ArrowUp className="size-3.5" />
            </button>
            <button
              type="button"
              className={iconButton}
              aria-label={`Move ${name} down`}
              title={index === count - 1 ? "Already last" : "Move down"}
              disabled={index === count - 1}
              onClick={() => onMove(index + 1)}
            >
              <ArrowDown className="size-3.5" />
            </button>
            <button
              type="button"
              className={iconButton}
              aria-label={`Duplicate ${name}`}
              title={canAdd ? "Duplicate" : `A form can have at most ${WEB_LIMITS.formFields} questions`}
              disabled={!canAdd}
              onClick={onDuplicate}
            >
              <Copy className="size-3.5" />
            </button>
            <button
              type="button"
              className={`${iconButton} hover:text-destructive`}
              aria-label={`Remove ${name}`}
              title="Remove question"
              onClick={onRemove}
            >
              <Trash2 className="size-3.5" />
            </button>
          </>
        )}
      </div>

      <div className="mt-2 grid gap-x-4 gap-y-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-label`} className="mb-1.5 block text-[13px] text-foreground">
            {isTick ? "Text beside the box" : "Label"}
            <span className="ml-0.5 text-destructive">*</span>
          </label>
          <ErpInput
            id={`${id}-label`}
            value={question.label}
            maxLength={WEB_LIMITS.fieldLabel}
            disabled={disabled}
            aria-invalid={labelError ? true : undefined}
            aria-describedby={labelError ? `${id}-label-error` : undefined}
            placeholder={question.type === "consent" ? "I agree to be contacted" : "Your name"}
            onChange={(e) => onChange({ ...question, label: e.target.value }, [questionKey(question.uid, "label")])}
          />
          <FieldError id={`${id}-label-error`} message={labelError} />
        </div>
        <div>
          <label htmlFor={`${id}-type`} className="mb-1.5 block text-[13px] text-foreground">
            Kind of answer
          </label>
          <SearchableSelect
            id={`${id}-type`}
            floating
            value={question.type}
            disabled={disabled}
            options={TYPE_OPTIONS}
            searchPlaceholder="Search kinds…"
            onChange={(value) =>
              onChange(withType(question, value as FieldType), [questionKey(question.uid, "options")])
            }
          />
        </div>

        {question.type === "choice" && (
          <OptionsEditor
            question={question}
            name={name}
            disabled={disabled}
            error={errors[questionKey(question.uid, "options")]}
            onChange={(options) => onChange({ ...question, options }, [questionKey(question.uid, "options")])}
          />
        )}

        <div>
          <label htmlFor={`${id}-help`} className="mb-1.5 block text-[13px] text-foreground">
            Help text
          </label>
          <ErpInput
            id={`${id}-help`}
            value={question.help_text}
            maxLength={WEB_LIMITS.helpText}
            disabled={disabled}
            placeholder="Shown under the question"
            onChange={(e) =>
              onChange({ ...question, help_text: e.target.value }, [questionKey(question.uid, "help_text")])
            }
          />
          <FieldError message={errors[questionKey(question.uid, "help_text")]} />
        </div>
        {takesPlaceholder(question.type) && (
          <div>
            <label htmlFor={`${id}-placeholder`} className="mb-1.5 block text-[13px] text-foreground">
              {question.type === "choice" ? "Text before a choice is made" : "Example inside the box"}
            </label>
            <ErpInput
              id={`${id}-placeholder`}
              value={question.placeholder}
              maxLength={WEB_LIMITS.placeholder}
              disabled={disabled}
              onChange={(e) =>
                onChange({ ...question, placeholder: e.target.value }, [questionKey(question.uid, "placeholder")])
              }
            />
            <FieldError message={errors[questionKey(question.uid, "placeholder")]} />
          </div>
        )}

        <label
          className="flex items-center gap-2 text-[13px] text-foreground sm:col-span-2"
          title={question.type === "consent" ? "A consent box must always be ticked" : undefined}
        >
          <input
            type="checkbox"
            className="size-4 shrink-0 rounded-[3px]"
            checked={question.type === "consent" ? true : question.required}
            disabled={disabled || question.type === "consent"}
            onChange={(e) => onChange({ ...question, required: e.target.checked }, [])}
          />
          <span>
            {question.type === "checkbox" ? "Must be ticked" : "Must be answered"}
            {question.type === "consent" && (
              <span className="text-muted-foreground"> (always, for a consent box)</span>
            )}
          </span>
        </label>
      </div>
    </li>
  );
}

export function QuestionList({
  questions,
  disabled,
  errors,
  onChange,
}: {
  questions: QuestionDraft[];
  disabled: boolean;
  errors: FieldErrors;
  /** `cleared` names the error keys the change makes stale (CB-20). */
  onChange: (next: QuestionDraft[], cleared: string[]) => void;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const canAdd = questions.length < WEB_LIMITS.formFields;

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = questions.findIndex((q) => q.uid === active.id);
    const to = questions.findIndex((q) => q.uid === over.id);
    if (from === -1 || to === -1) return;
    onChange(move(questions, from, to), []);
  };

  return (
    <div>
      {questions.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-[13px] text-muted-foreground">
          No questions yet. Add the first thing you want to ask.
        </p>
      ) : (
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={questions.map((q) => q.uid)} strategy={verticalListSortingStrategy}>
            <ol className="space-y-3" aria-label="Questions">
              {questions.map((question, index) => (
                <QuestionCard
                  key={question.uid}
                  question={question}
                  index={index}
                  count={questions.length}
                  disabled={disabled}
                  canAdd={canAdd}
                  errors={errors}
                  onChange={(next, cleared) =>
                    onChange(
                      questions.map((q) => (q.uid === question.uid ? next : q)),
                      cleared,
                    )
                  }
                  onMove={(to) => onChange(move(questions, index, to), [])}
                  onDuplicate={() => {
                    const next = [...questions];
                    next.splice(index + 1, 0, duplicateQuestion(question));
                    onChange(next, ["fields"]);
                  }}
                  onRemove={() =>
                    onChange(
                      questions.filter((q) => q.uid !== question.uid),
                      ["fields"],
                    )
                  }
                />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
      )}
      <FieldError message={errors.fields} />
      {!disabled && (
        <div className="mt-3">
          <GhostButton
            onClick={() => onChange([...questions, newQuestion()], ["fields"])}
            disabled={!canAdd}
            title={canAdd ? undefined : `A form can have at most ${WEB_LIMITS.formFields} questions`}
          >
            <Plus className="size-3.5" aria-hidden="true" />
            Add question
          </GhostButton>
        </div>
      )}
    </div>
  );
}
